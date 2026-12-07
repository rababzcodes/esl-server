"""The web server: API + a simple admin page.

Run:  uvicorn app.main:app --reload
Then open http://localhost:8000  (admin page) or http://localhost:8000/docs (API).
"""
import asyncio
import base64
import secrets
import logging
from contextlib import asynccontextmanager
from datetime import datetime
from urllib.parse import urlencode

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import config, excel, services
from .admin_page import render_page
from .ap_api import router as ap_router
from .db import SessionLocal, get_session, init_db
from .gateway import get_gateway
from .models import AccessPoint, Label, LabelUpdate, Price, Product, Store
from .renderer import render_png

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("esl")


async def _worker_loop():
    while True:
        try:
            with SessionLocal() as s:
                r = services.worker_tick(s, get_gateway())
                if any(r.values()):
                    log.info("worker: %s", r)
        except Exception:
            log.exception("worker error")
        await asyncio.sleep(config.WORKER_INTERVAL)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    if config.SEED_DEMO:
        with SessionLocal() as s:
            if services.seed_demo(s, get_gateway()):
                log.info("demo data loaded")
    task = asyncio.create_task(_worker_loop()) if config.WORKER_INTERVAL > 0 else None
    yield
    if task:
        task.cancel()


app = FastAPI(title="ESL Server", version="0.1.0", lifespan=lifespan)


@app.middleware("http")
async def password_check(request: Request, call_next):
    """Ask for a user name and password on every page when DEMO_PASSWORD is set."""
    # APs use their own key (X-AP-Key), checked in ap_api.py.
    if not config.DEMO_PASSWORD or request.url.path == "/api/health" or request.url.path.startswith("/ap/"):
        return await call_next(request)
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("basic "):
        try:
            user, _, pw = base64.b64decode(auth[6:]).decode().partition(":")
        except Exception:
            user, pw = "", ""
        if secrets.compare_digest(user, config.DEMO_USER) and secrets.compare_digest(pw, config.DEMO_PASSWORD):
            return await call_next(request)
    return Response("Login needed", status_code=401, headers={"WWW-Authenticate": 'Basic realm="ESL Server"'})


app.include_router(ap_router)


def check_key(x_api_key: str | None = Header(default=None)):
    if config.API_KEY and x_api_key != config.API_KEY:
        raise HTTPException(401, "Wrong or missing X-API-Key")


def _bad(e: Exception):
    raise HTTPException(400, str(e))


# ---------- API: data in (the one door) ----------

class ProductIn(BaseModel):
    sku: str
    ean: str = ""
    name: str
    unit: str = ""


class PriceIn(BaseModel):
    store: str
    sku: str
    price: float
    promo_price: float | None = None
    valid_from: datetime | None = None  # no time zone = config.TIMEZONE


class StoreIn(BaseModel):
    code: str
    name: str = ""


class BindIn(BaseModel):
    label_id: str
    store: str
    model: str
    sku: str | None = None
    ap_id: str | None = None
    template: str = "standard"


@app.post("/api/stores", dependencies=[Depends(check_key)])
def api_store(body: StoreIn, s: Session = Depends(get_session)):
    services.ensure_store(s, body.code, body.name)
    s.commit()
    return {"ok": True}


@app.post("/api/products", dependencies=[Depends(check_key)])
def api_products(body: list[ProductIn], s: Session = Depends(get_session)):
    try:
        return services.upsert_products(s, [b.model_dump() for b in body])
    except services.ImportError_ as e:
        _bad(e)


@app.post("/api/prices", dependencies=[Depends(check_key)])
def api_prices(body: list[PriceIn], s: Session = Depends(get_session)):
    try:
        return services.add_prices(s, [b.model_dump() for b in body])
    except services.ImportError_ as e:
        _bad(e)


@app.post("/api/import/products", dependencies=[Depends(check_key)])
async def import_products(file: UploadFile = File(...), s: Session = Depends(get_session)):
    try:
        return services.upsert_products(s, services.read_csv(await file.read()))
    except (services.ImportError_, UnicodeDecodeError) as e:
        _bad(e)


@app.post("/api/import/prices", dependencies=[Depends(check_key)])
async def import_prices(file: UploadFile = File(...), s: Session = Depends(get_session)):
    try:
        return services.add_prices(s, services.read_csv(await file.read()))
    except (services.ImportError_, UnicodeDecodeError) as e:
        _bad(e)


# ---------- API: labels ----------

@app.post("/api/labels/bind", dependencies=[Depends(check_key)])
def api_bind(body: BindIn, s: Session = Depends(get_session)):
    try:
        label = services.bind_label(s, **body.model_dump(exclude={"store"}), store=body.store)
    except services.ImportError_ as e:
        _bad(e)
    return {"ok": True, "label_id": label.id}


@app.post("/api/labels/{label_id}/refresh", dependencies=[Depends(check_key)])
def api_refresh(label_id: str, s: Session = Depends(get_session)):
    if s.get(Label, label_id) is None:
        raise HTTPException(404, "Label not found")
    services.queue_update(s, label_id, reason="manual refresh", force=True)
    s.commit()
    return {"ok": True}


def _ascii(text, limit):
    """Tag font is ASCII only: drop other characters and cut to the field size."""
    text = "".join(ch for ch in str(text or "") if 32 <= ord(ch) <= 126)
    return " ".join(text.split())[:limit]


def _tag_lines(content, promo):
    lines = {
        "line_title": _ascii(content.name, 32),
        "line_sub": _ascii(content.unit, 24),
        "line_code": _ascii(f"SKU {content.sku}" if content.sku else "", 24),
        "line_foot": "PROMO" if promo else "",
        "line_note": _ascii(f"was {float(content.price):.2f}", 24) if promo else "",
    }
    return lines


@app.get("/api/labels")
def api_labels(store: str | None = None, status: str | None = None, s: Session = Depends(get_session)):
    q = select(Label)
    if store:
        q = q.where(Label.store_code == store)
    if status:
        q = q.where(Label.status == status)
    out = []
    for l in s.scalars(q.order_by(Label.id)):
        item = {"id": l.id, "store": l.store_code, "model": l.model, "sku": l.sku, "ap_id": l.ap_id,
                "status": l.status, "battery": l.battery, "last_update_at": l.last_update_at}
        # Price the label shows now (promo first). The custom AP firmware reads "id" + "price" + "currency".
        content = services.label_content(s, l)
        if content is not None:
            promo = content.promo_price is not None
            shown = content.promo_price if promo else content.price
            item["price"] = round(float(shown), 2)
            item["currency"] = config.CURRENCY
            # Label lines the tag draws itself (ASCII, short). See firmware/tag price tag layout.
            item.update(_tag_lines(content, promo))
        out.append(item)
    return out


@app.get("/api/labels/{label_id}/preview.png")
def api_preview(label_id: str, s: Session = Depends(get_session)):
    """What this label should show right now."""
    label = s.get(Label, label_id)
    if label is None:
        raise HTTPException(404, "Label not found")
    content = services.label_content(s, label)
    if content is None:
        raise HTTPException(404, "No product or no current price for this label")
    return Response(render_png(content), media_type="image/png")


@app.get("/api/aps")
def api_aps(s: Session = Depends(get_session)):
    return [{"id": a.id, "store": a.store_code, "online": services.ap_is_online(a), "last_seen": a.last_seen, "info": a.info}
            for a in s.scalars(select(AccessPoint).order_by(AccessPoint.id))]


@app.get("/api/updates")
def api_updates(status: str | None = None, limit: int = 100, s: Session = Depends(get_session)):
    q = select(LabelUpdate).order_by(LabelUpdate.id.desc()).limit(min(limit, 1000))
    if status:
        q = q.where(LabelUpdate.status == status)
    return [
        {"id": u.id, "label_id": u.label_id, "status": u.status, "reason": u.reason, "tries": u.tries,
         "error": u.error, "created_at": u.created_at, "done_at": u.done_at}
        for u in s.scalars(q)
    ]


@app.post("/api/worker/run", dependencies=[Depends(check_key)])
def api_run_worker(s: Session = Depends(get_session)):
    """Run one worker round now (handy when testing)."""
    return services.worker_tick(s, get_gateway())


@app.get("/api/health")
def health(s: Session = Depends(get_session)):
    return {
        "ok": True,
        "products": s.scalar(select(func.count()).select_from(Product)),
        "prices": s.scalar(select(func.count()).select_from(Price)),
        "labels": s.scalar(select(func.count()).select_from(Label)),
        "pending": s.scalar(select(func.count()).select_from(LabelUpdate).where(LabelUpdate.status == "pending")),
        "failed": s.scalar(select(func.count()).select_from(LabelUpdate).where(LabelUpdate.status == "failed")),
    }


# ---------- admin page (protected by DEMO_PASSWORD when set) ----------

def _read_upload(filename: str, data: bytes) -> list[tuple[str, list[dict]]]:
    name = (filename or "").lower()
    if name.endswith(".xlsx") or data[:2] == b"PK":
        try:
            return excel.read_xlsx(data)
        except ValueError as err:
            raise services.ImportError_(str(err)) from err
    if name.endswith(".xls"):
        raise services.ImportError_("Old .xls files are not supported. In Excel use File > Save As > .xlsx")
    return [("CSV", excel.normalize_rows(services.read_csv(data)))]


def _summary(r: dict) -> str:
    parts = []
    if r["labels_linked"]:
        parts.append(f"{r['labels_linked']} labels linked")
    if r["products_new"] or r["products_changed"]:
        parts.append(f"{r['products_new']} new and {r['products_changed']} changed products")
    if r["prices_new"]:
        parts.append(f"{r['prices_new']} new prices")
    same = r["labels_same"] + r["prices_same"]
    if same:
        parts.append(f"{same} rows had no change")
    return "Import done: " + (", ".join(parts) if parts else "nothing changed") + "."


def _back(msg: str = "", err: str = "") -> RedirectResponse:
    q = urlencode({k: v for k, v in (("msg", msg), ("err", err)) if v})
    return RedirectResponse("/" + (f"?{q}" if q else ""), status_code=303)


@app.get("/", response_class=HTMLResponse)
def admin(msg: str = "", err: str = "", s: Session = Depends(get_session)):
    labels = s.scalars(select(Label).order_by(Label.store_code, Label.id)).all()
    contents = {l.id: c for l in labels if (c := services.label_content(s, l)) is not None}
    count = lambda q: s.scalar(select(func.count()).select_from(Label).where(q))  # noqa: E731
    stats = {
        "labels": len(labels),
        "ok": count(Label.status == "ok"),
        "pending": count(Label.status.in_(["pending", "sent"])),
        "failed": count(Label.status.in_(["failed", "no_price"])),
        "products": s.scalar(select(func.count()).select_from(Product)),
    }
    failed = s.scalars(select(LabelUpdate).where(LabelUpdate.status == "failed").order_by(LabelUpdate.id.desc()).limit(50)).all()
    stores = s.scalars(select(Store).order_by(Store.code)).all()
    aps = [(ap, services.ap_is_online(ap), sum(1 for l in labels if l.ap_id == ap.id))
           for ap in s.scalars(select(AccessPoint).order_by(AccessPoint.store_code, AccessPoint.id))]
    return render_page(labels=labels, contents=contents, stats=stats, failed=failed, stores=stores, aps=aps,
                       gateway=config.GATEWAY, msg=msg, err=err)


@app.get("/admin/template.xlsx")
def admin_template():
    return Response(excel.make_template(),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="esl-labels-template.xlsx"'})


@app.post("/admin/import")
async def admin_import(file: UploadFile = File(...), s: Session = Depends(get_session)):
    try:
        result = services.import_sheets(s, _read_upload(file.filename, await file.read()))
    except (services.ImportError_, UnicodeDecodeError) as err:
        s.rollback()
        return _back(err=f"Import failed. {err}")
    services.worker_tick(s, get_gateway())
    return _back(msg=_summary(result))


@app.post("/api/import", dependencies=[Depends(check_key)])
async def api_import(file: UploadFile = File(...), s: Session = Depends(get_session)):
    """Upload an Excel (.xlsx) or CSV file with labels, products and/or prices."""
    try:
        return services.import_sheets(s, _read_upload(file.filename, await file.read()))
    except (services.ImportError_, UnicodeDecodeError) as err:
        s.rollback()
        _bad(err)


@app.post("/admin/bind")
async def admin_bind(label_id: str = Form(...), store: str = Form(...), model: str = Form(...), sku: str = Form(...),
                     ap_id: str = Form(""), s: Session = Depends(get_session)):
    try:
        services.bind_label(s, label_id=label_id.strip(), store=store.strip(), model=model, sku=sku.strip(), ap_id=ap_id.strip() or None)
    except services.ImportError_ as err:
        s.rollback()
        return _back(err=f"Link failed. {err}")
    services.worker_tick(s, get_gateway())
    return _back(msg=f"Label {label_id.strip()} linked to SKU {sku.strip()}.")


@app.post("/admin/refresh/{label_id}")
def admin_refresh(label_id: str, s: Session = Depends(get_session)):
    if s.get(Label, label_id):
        services.queue_update(s, label_id, reason="manual refresh", force=True)
        s.commit()
        services.worker_tick(s, get_gateway())
        return _back(msg=f"Label {label_id} sent again.")
    return _back(err=f"Label {label_id} not found.")


@app.post("/admin/worker")
def admin_worker(s: Session = Depends(get_session)):
    r = services.worker_tick(s, get_gateway())
    if get_gateway().collects:
        return _back(msg=f"{r['sent']} labels are ready for their AP.")
    return _back(msg=f"Sent {r['ok']} labels. {r['failed']} failed.")


@app.post("/admin/reset-demo")
def admin_reset_demo(s: Session = Depends(get_session)):
    services.seed_demo(s, get_gateway(), reset=True)
    return _back(msg="Demo data loaded again.")
