"""Main logic: import data, work out prices, queue and send label updates.

Every way data comes in (CSV upload, JSON API, and later the SAP connector)
calls upsert_products() and add_prices(). That is the "one door".
"""
import csv
import io
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config
from .gateway import APGateway
from .models import AccessPoint, Label, LabelUpdate, Price, Product, Store, utcnow
from .renderer import LabelContent, render_png
from .tag_models import TAG_MODELS


class ImportError_(ValueError):
    pass


# ---------- time ----------

def to_utc(value: str | datetime | None) -> datetime:
    """Read a time. No time zone given means config.TIMEZONE. Returns naive UTC."""
    if value is None or value == "":
        return utcnow()
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError as e:
            raise ImportError_(f"Bad date/time '{value}'. Use 2026-12-03T06:00 or 2026-12-03 06:00") from e
    if value.tzinfo is None:
        value = value.replace(tzinfo=ZoneInfo(config.TIMEZONE))
    return value.astimezone(timezone.utc).replace(tzinfo=None)


# ---------- stores, products, prices (the one door) ----------

def ensure_store(s: Session, code: str, name: str = "") -> Store:
    store = s.get(Store, code)
    if store is None:
        store = Store(code=code, name=name or code)
        s.add(store)
        s.flush()
    elif name:
        store.name = name
    return store


def upsert_products(s: Session, rows: list[dict]) -> dict:
    """rows: [{sku, ean?, name, unit?}]. Changed products refresh their labels."""
    created = updated = 0
    changed_skus = []
    for i, r in enumerate(rows, 1):
        sku = str(r.get("sku") or "").strip()
        if not sku:
            raise ImportError_(f"Row {i}: sku is missing")
        new = {"ean": str(r.get("ean") or "").strip(), "name": str(r.get("name") or "").strip(), "unit": str(r.get("unit") or "").strip()}
        p = s.get(Product, sku)
        if p is None:
            s.add(Product(sku=sku, **new))
            created += 1
        elif any(getattr(p, k) != v for k, v in new.items()):
            for k, v in new.items():
                setattr(p, k, v)
            updated += 1
            changed_skus.append(sku)
    s.flush()
    for sku in changed_skus:
        for label in s.scalars(select(Label).where(Label.sku == sku)):
            queue_update(s, label.id, reason="product changed")
    s.commit()
    return {"created": created, "updated": updated}


def add_prices(s: Session, rows: list[dict]) -> dict:
    """rows: [{store, sku, price, promo_price?, valid_from?}].

    A price with no valid_from starts now. Future prices wait until their time.
    """
    added = changed = unchanged = 0
    for i, r in enumerate(rows, 1):
        store = str(r.get("store") or r.get("store_code") or "").strip()
        sku = str(r.get("sku") or "").strip()
        if not store or not sku:
            raise ImportError_(f"Row {i}: store and sku are required")
        if s.get(Product, sku) is None:
            raise ImportError_(f"Row {i}: unknown sku '{sku}'. Import the product first")
        try:
            price = float(r["price"])
            promo_raw = r.get("promo_price")
            promo = float(promo_raw) if promo_raw not in (None, "") else None
        except (KeyError, TypeError, ValueError) as e:
            raise ImportError_(f"Row {i}: price must be a number") from e
        if price < 0 or (promo is not None and promo < 0):
            raise ImportError_(f"Row {i}: price cannot be negative")
        ensure_store(s, store)
        if not r.get("valid_from"):
            live = current_price(s, store, sku)
            if live is not None and live.price == price and live.promo_price == promo:
                unchanged += 1
                continue
        start = to_utc(r.get("valid_from"))
        existing = s.scalar(select(Price).where(Price.store_code == store, Price.sku == sku, Price.valid_from == start))
        if existing is None:
            s.add(Price(store_code=store, sku=sku, price=price, promo_price=promo, valid_from=start))
            added += 1
        elif existing.price != price or existing.promo_price != promo:
            existing.price, existing.promo_price, existing.applied = price, promo, False
            changed += 1
    s.commit()
    return {"added": added, "changed": changed, "unchanged": unchanged}


def current_price(s: Session, store: str, sku: str, now: datetime | None = None) -> Price | None:
    now = now or utcnow()
    return s.scalar(
        select(Price)
        .where(Price.store_code == store, Price.sku == sku, Price.valid_from <= now)
        .order_by(Price.valid_from.desc())
        .limit(1)
    )


# ---------- CSV ----------

def read_csv(data: bytes) -> list[dict]:
    text = data.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ImportError_("The CSV file is empty")
    reader.fieldnames = [f.strip().lower() for f in reader.fieldnames]
    return [{k: (v or "").strip() for k, v in row.items() if k} for row in reader]


# ---------- Excel / CSV import (any of the 3 kinds, or all in one sheet) ----------

def _kind(cols: set[str]) -> str | None:
    if "label_id" in cols:
        return "labels"
    if "price" in cols and "sku" in cols:
        return "prices"
    if "name" in cols and "sku" in cols:
        return "products"
    return None


def _need(r: dict, fields: list[str], where: str):
    missing = [f for f in fields if not r.get(f)]
    if missing:
        raise ImportError_(f"{where}: missing {', '.join(missing)}")


def import_sheets(s: Session, sheets: list[tuple[str, list[dict]]]) -> dict:
    """Import products, prices and labels from one or more sheets.

    A sheet with a label_id column is a label sheet. If it also has name and price,
    one row holds everything for one label (the template format).
    """
    products: dict[str, dict] = {}
    prices: list[dict] = []
    labels: list[dict] = []
    used = []
    for name, rows in sheets:
        if not rows:
            continue
        kind = _kind(set().union(*(r.keys() for r in rows)))
        if kind is None:
            continue
        used.append(name)
        for i, r in enumerate(rows, 2):  # row 1 is the header
            where = f"Sheet '{name}', row {i}"
            if kind == "products" or (kind == "labels" and r.get("name")):
                _need(r, ["sku", "name"], where)
                products[r["sku"]] = r
            if kind == "prices" or (kind == "labels" and r.get("price")):
                _need(r, ["store", "sku", "price"], where)
                try:
                    float(r["price"]); float(r["promo_price"]) if r.get("promo_price") else None  # noqa: E702
                except ValueError as e:
                    raise ImportError_(f"{where}: price must be a number") from e
                if r.get("valid_from"):
                    to_utc(r["valid_from"])  # check the date early
                prices.append(r)
            if kind == "labels":
                _need(r, ["label_id", "store", "size", "sku"], where)
                if clean_size(r["size"]) not in TAG_MODELS:
                    raise ImportError_(f"{where}: size '{r['size']}' is not known. Use {', '.join(TAG_MODELS)}")
                labels.append({**r, "_where": where})
    if not used:
        raise ImportError_("No usable sheet found. Use the template: it needs columns like label_id, store, size, sku, name, price")

    p = upsert_products(s, list(products.values())) if products else {"created": 0, "updated": 0}
    pr = add_prices(s, prices) if prices else {"added": 0, "changed": 0, "unchanged": 0}
    linked = same = 0
    for r in labels:
        if s.get(Product, r["sku"]) is None:
            raise ImportError_(f"{r['_where']}: unknown sku '{r['sku']}' (give a name so it can be created)")
        lab = s.get(Label, r["label_id"])
        size, ap = clean_size(r["size"]), r.get("ap_id") or None
        if lab and lab.store_code == r["store"] and lab.model == size and lab.sku == r["sku"] and (ap is None or lab.ap_id == ap):
            same += 1
            continue
        bind_label(s, label_id=r["label_id"], store=r["store"], model=size, sku=r["sku"], ap_id=ap, commit=False)
        linked += 1
    s.commit()
    return {
        "products_new": p["created"], "products_changed": p["updated"],
        "prices_new": pr["added"] + pr["changed"], "prices_same": pr["unchanged"],
        "labels_linked": linked, "labels_same": same,
    }


# ---------- labels ----------

def clean_size(value) -> str:
    v = str(value or "").strip().lower().replace('"', "").replace("inch", "").replace("in", "").strip()
    if v in TAG_MODELS:
        return v
    try:
        f = float(v)
    except ValueError:
        return v
    for m in TAG_MODELS:
        if float(m) == f:
            return m
    return v


def bind_label(s: Session, *, label_id: str, store: str, model: str, sku: str | None, ap_id: str | None = None,
               template: str = "standard", commit: bool = True) -> Label:
    """Link a label to a product (what staff do with the scan app)."""
    model = clean_size(model)
    if model not in TAG_MODELS:
        raise ImportError_(f"Unknown tag model '{model}'. Known: {', '.join(TAG_MODELS)}")
    if sku and s.get(Product, sku) is None:
        raise ImportError_(f"Unknown sku '{sku}'")
    ensure_store(s, store)
    if ap_id and s.get(AccessPoint, ap_id) is None:
        s.add(AccessPoint(id=ap_id, store_code=store, name=ap_id))
    label = s.get(Label, label_id)
    if label is None:
        label = Label(id=label_id, store_code=store, model=model)
        s.add(label)
    label.store_code, label.model, label.sku, label.template = store, model, sku, template
    if ap_id:
        label.ap_id = ap_id
    s.flush()
    queue_update(s, label_id, reason="bound", force=True)
    if commit:
        s.commit()
    return label


def label_content(s: Session, label: Label, now: datetime | None = None) -> LabelContent | None:
    if not label.sku:
        return None
    product = s.get(Product, label.sku)
    price = current_price(s, label.store_code, label.sku, now)
    if product is None or price is None:
        return None
    return LabelContent(
        name=product.name, price=price.price, promo_price=price.promo_price, unit=product.unit,
        sku=product.sku, ean=product.ean, model=label.model, template=label.template,
    )


def queue_update(s: Session, label_id: str, reason: str, force: bool = False) -> None:
    """Add a job for this label, unless one is already waiting."""
    waiting = s.scalar(select(LabelUpdate).where(
        LabelUpdate.label_id == label_id,
        (LabelUpdate.status == "pending") | ((LabelUpdate.status == "sent") & LabelUpdate.delivered_at.is_(None)),
    ))
    if waiting:
        waiting.force = waiting.force or force
        return
    s.add(LabelUpdate(label_id=label_id, reason=reason, force=force))
    label = s.get(Label, label_id)
    if label:
        label.status = "pending"


# ---------- worker ----------

def apply_due_prices(s: Session, now: datetime | None = None) -> int:
    """Prices whose start time has come: queue their labels. Returns how many prices."""
    now = now or utcnow()
    due = s.scalars(select(Price).where(Price.applied.is_(False), Price.valid_from <= now)).all()
    for p in due:
        labels = s.scalars(select(Label).where(Label.store_code == p.store_code, Label.sku == p.sku)).all()
        for label in labels:
            queue_update(s, label.id, reason="price change")
        p.applied = True
    s.commit()
    return len(due)


def process_queue(s: Session, gateway: APGateway, now: datetime | None = None, limit: int = 500) -> dict:
    """Send waiting jobs to the APs."""
    now = now or utcnow()
    result = {"ok": 0, "sent": 0, "skipped": 0, "retry": 0, "failed": 0}
    jobs = s.scalars(select(LabelUpdate).where(LabelUpdate.status == "pending").order_by(LabelUpdate.id).limit(limit)).all()
    for job in jobs:
        label = s.get(Label, job.label_id)
        content = label_content(s, label, now) if label else None
        if content is None:
            job.status, job.error, job.done_at = "skipped", "no product or no current price", now
            if label:
                label.status = "new" if not label.sku else "no_price"
            result["skipped"] += 1
            continue
        h = content.content_hash()
        if not job.force and h == label.last_content_hash:
            job.status, job.done_at = "skipped", now
            label.status = "ok"
            result["skipped"] += 1
            continue
        if gateway.collects:
            # Ready for the AP. It collects the picture on its next call (ap_poll).
            job.status, job.content_hash, job.delivered_at = "sent", h, None
            label.status = "sent"
            result["sent"] += 1
            continue
        if label.ap_id and not gateway.ap_online(label.ap_id):
            continue  # stays pending; try again next round, no try counted
        job.tries += 1
        try:
            r = gateway.send_image(store_code=label.store_code, ap_id=label.ap_id, label_id=label.id, model=label.model, png=render_png(content))
        except Exception as e:  # a broken AP must not stop the worker
            r = None
            err = f"{type(e).__name__}: {e}"
        else:
            err = r.error
        if r is not None and r.ok:
            job.status, job.done_at, job.error = "ok", now, ""
            label.last_content_hash, label.last_update_at, label.status = h, now, "ok"
            if r.battery is not None:
                label.battery = r.battery
            result["ok"] += 1
        elif job.tries >= config.MAX_TRIES:
            job.status, job.done_at, job.error = "failed", now, err
            label.status = "failed"
            result["failed"] += 1
        else:
            job.error = err
            result["retry"] += 1
    s.commit()
    return result


def worker_tick(s: Session, gateway: APGateway, now: datetime | None = None) -> dict:
    due = apply_due_prices(s, now)
    timed_out = expire_unconfirmed(s, now)
    sent = process_queue(s, gateway, now)
    return {"prices_started": due, "timed_out": timed_out, **sent}


# ---------- APs that collect their work (emulator now, real AP later) ----------

def _ap_for(s: Session, ap_id: str, store: str, info: str, now: datetime) -> AccessPoint:
    ap = s.get(AccessPoint, ap_id)
    if ap is None:
        ensure_store(s, store)
        ap = AccessPoint(id=ap_id, store_code=store, name=ap_id)
        s.add(ap)
    if store and ap.store_code != store:
        ensure_store(s, store)
        ap.store_code = store
    ap.last_seen, ap.online = now, True
    if info:
        ap.info = info[:200]
    return ap


def ap_poll(s: Session, ap_id: str, store: str = "", info: str = "", now: datetime | None = None, limit: int = 50) -> list[dict]:
    """The AP calls in: give it the pictures for its labels.

    An AP gets the labels linked to it, plus labels in its store that have no AP yet
    (those are then linked to it).
    """
    import base64

    now = now or utcnow()
    ap = _ap_for(s, ap_id, store, info, now)
    q = (select(LabelUpdate, Label).join(Label, Label.id == LabelUpdate.label_id)
         .where(LabelUpdate.status == "sent", LabelUpdate.delivered_at.is_(None),
                (Label.ap_id == ap.id) | (Label.ap_id.is_(None) & (Label.store_code == ap.store_code)))
         .order_by(LabelUpdate.id).limit(limit))
    out = []
    for job, label in s.execute(q).all():
        content = label_content(s, label, now)
        if content is None:
            job.status, job.error, job.done_at = "skipped", "no product or no current price", now
            label.status = "no_price"
            continue
        label.ap_id = ap.id
        job.tries += 1
        job.content_hash, job.delivered_at = content.content_hash(), now
        out.append({
            "job_id": job.id, "label_id": label.id, "model": label.model,
            "png_base64": base64.b64encode(render_png(content)).decode(),
            "name": content.name, "price": content.price, "promo_price": content.promo_price,
        })
    s.commit()
    return out


def ap_results(s: Session, ap_id: str, results: list[dict], now: datetime | None = None) -> dict:
    """The AP reports back: which labels showed the new picture."""
    now = now or utcnow()
    counts = {"ok": 0, "retry": 0, "failed": 0, "ignored": 0}
    ap = s.get(AccessPoint, ap_id)
    if ap:
        ap.last_seen, ap.online = now, True
    for r in results:
        job = s.get(LabelUpdate, int(r.get("job_id", 0) or 0))
        label = s.get(Label, job.label_id) if job else None
        if job is None or label is None or job.status != "sent" or label.ap_id != ap_id:
            counts["ignored"] += 1
            continue
        if r.get("battery") is not None:
            label.battery = int(r["battery"])
        if r.get("ok"):
            job.status, job.done_at, job.error = "ok", now, ""
            label.last_content_hash, label.last_update_at, label.status = job.content_hash, now, "ok"
            counts["ok"] += 1
        else:
            _failed_try(job, label, str(r.get("error") or "label did not answer"), now, counts)
    s.commit()
    return counts


def _failed_try(job: LabelUpdate, label: Label, err: str, now: datetime, counts: dict) -> None:
    job.error = err
    if job.tries >= config.MAX_TRIES:
        job.status, job.done_at = "failed", now
        label.status = "failed"
        counts["failed"] += 1
    else:
        job.status, job.delivered_at = "pending", None  # try again
        label.status = "pending"
        counts["retry"] += 1


def expire_unconfirmed(s: Session, now: datetime | None = None) -> int:
    """Collected by an AP but never confirmed: count as a failed try."""
    from datetime import timedelta

    now = now or utcnow()
    limit = now - timedelta(seconds=config.AP_ACK_TIMEOUT)
    jobs = s.scalars(select(LabelUpdate).where(LabelUpdate.status == "sent", LabelUpdate.delivered_at < limit)).all()
    counts = {"retry": 0, "failed": 0}
    for job in jobs:
        label = s.get(Label, job.label_id)
        if label:
            _failed_try(job, label, "AP did not confirm in time", now, counts)
    s.commit()
    return len(jobs)


def ap_is_online(ap: AccessPoint, now: datetime | None = None) -> bool:
    now = now or utcnow()
    return bool(ap.last_seen) and (now - ap.last_seen).total_seconds() <= config.AP_OFFLINE_AFTER


# ---------- demo data ----------

DEMO_LABELS = [("TAG001", "2.9", "100001"), ("TAG002", "2.9", "100002"), ("TAG003", "4.2", "100003"),
               ("TAG004", "2.13", "100004"), ("TAG005", "2.13", "100005")]


def seed_demo(s: Session, gateway: APGateway, reset: bool = False) -> bool:
    """Load sample_data and link 5 labels in store S001. Returns True if it loaded."""
    if reset:
        for model in (LabelUpdate, Label, AccessPoint, Price, Product, Store):
            s.query(model).delete()
        s.commit()
    elif s.scalar(select(Product).limit(1)) is not None:
        return False
    folder = config.BASE_DIR / "sample_data"
    upsert_products(s, read_csv((folder / "products.csv").read_bytes()))
    add_prices(s, read_csv((folder / "prices.csv").read_bytes()))
    ensure_store(s, "S001", "Demo Store")
    for label_id, model, sku in DEMO_LABELS:
        bind_label(s, label_id=label_id, store="S001", model=model, sku=sku, ap_id="AP-S001-1")
    worker_tick(s, gateway)
    return True
