"""End-to-end tests. Run: pytest -q"""
import os
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["OUTPUT_DIR"] = f"{_tmp}/out"
os.environ["WORKER_INTERVAL"] = "0"  # no background worker in tests

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import services  # noqa: E402
from app.db import Base, SessionLocal, engine, init_db  # noqa: E402
from app.gateway import FakeGateway, set_gateway  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Label, LabelUpdate, utcnow  # noqa: E402
from app.renderer import LabelContent, render  # noqa: E402

SAMPLES = Path(__file__).parent.parent / "sample_data"


@pytest.fixture()
def gw():
    Base.metadata.drop_all(engine)
    init_db()
    g = FakeGateway(Path(os.environ["OUTPUT_DIR"]))
    set_gateway(g)
    return g


@pytest.fixture()
def client(gw):
    with TestClient(app) as c:
        yield c


def load_samples(client):
    r = client.post("/api/import/products", files={"file": ("p.csv", (SAMPLES / "products.csv").read_bytes())})
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 5
    r = client.post("/api/import/prices", files={"file": ("p.csv", (SAMPLES / "prices.csv").read_bytes())})
    assert r.status_code == 200, r.text
    assert r.json()["added"] == 6


def test_full_flow(client, gw):
    load_samples(client)
    r = client.post("/api/labels/bind", json={"label_id": "L1", "store": "S001", "model": "2.9", "sku": "100001", "ap_id": "AP1"})
    assert r.status_code == 200, r.text
    r = client.post("/api/worker/run").json()
    assert r["ok"] == 1
    assert gw.sent == ["L1"]
    assert (Path(os.environ["OUTPUT_DIR"]) / "labels" / "S001" / "L1.png").exists()
    labels = client.get("/api/labels").json()
    assert labels[0]["status"] == "ok" and labels[0]["battery"] == 100
    # Nothing changed: running again sends nothing.
    assert client.post("/api/worker/run").json()["ok"] == 0
    assert client.get("/api/labels/L1/preview.png").headers["content-type"] == "image/png"
    assert client.get("/").status_code == 200


def test_price_change_now_updates_label(client, gw):
    load_samples(client)
    client.post("/api/labels/bind", json={"label_id": "L1", "store": "S001", "model": "2.9", "sku": "100003"})
    client.post("/api/worker/run")
    r = client.post("/api/prices", json=[{"store": "S001", "sku": "100003", "price": 8.50}])
    assert r.status_code == 200
    assert client.post("/api/worker/run").json()["ok"] == 1
    assert gw.sent == ["L1", "L1"]


def test_future_price_waits_for_its_time(gw):
    with SessionLocal() as s:
        services.upsert_products(s, [{"sku": "A", "name": "Apple"}])
        services.add_prices(s, [{"store": "S1", "sku": "A", "price": 5, "valid_from": "2026-01-01T00:00+00:00"}])
        services.add_prices(s, [{"store": "S1", "sku": "A", "price": 4, "valid_from": "2026-06-01T06:00+00:00"}])
        services.bind_label(s, label_id="L", store="S1", model="2.13", sku="A")

        before = datetime(2026, 5, 31, 12, 0)
        assert services.worker_tick(s, gw, before)["ok"] == 1
        assert services.current_price(s, "S1", "A", before).price == 5

        # One minute before start: nothing new is sent.
        assert services.worker_tick(s, gw, datetime(2026, 6, 1, 5, 59))["ok"] == 0
        # At start time: the label gets the new price.
        at = datetime(2026, 6, 1, 6, 0)
        assert services.worker_tick(s, gw, at)["ok"] == 1
        assert services.current_price(s, "S1", "A", at).price == 4


def test_local_time_zone_is_used(gw):
    # 06:00 in Qatar (UTC+3) is 03:00 UTC.
    assert services.to_utc("2026-12-03 06:00") == datetime(2026, 12, 3, 3, 0)


def test_failed_label_retries_then_fails(gw):
    gw.fail_labels = {"BAD"}
    with SessionLocal() as s:
        services.upsert_products(s, [{"sku": "A", "name": "Apple"}])
        services.add_prices(s, [{"store": "S1", "sku": "A", "price": 5}])
        services.bind_label(s, label_id="BAD", store="S1", model="2.9", sku="A")
        later = utcnow() + timedelta(seconds=1)
        for _ in range(3):
            services.worker_tick(s, gw, later)
        job = s.query(LabelUpdate).filter_by(label_id="BAD").one()
        assert job.status == "failed" and job.tries == 3
        assert s.get(Label, "BAD").status == "failed"


def test_product_rename_refreshes_labels(gw):
    with SessionLocal() as s:
        services.upsert_products(s, [{"sku": "A", "name": "Apple"}])
        services.add_prices(s, [{"store": "S1", "sku": "A", "price": 5}])
        services.bind_label(s, label_id="L", store="S1", model="2.9", sku="A")
        later = utcnow() + timedelta(seconds=1)
        services.worker_tick(s, gw, later)
        services.upsert_products(s, [{"sku": "A", "name": "Green Apple"}])
        assert services.worker_tick(s, gw, later)["ok"] == 1


def test_bad_input_is_rejected(client):
    r = client.post("/api/prices", json=[{"store": "S1", "sku": "NOPE", "price": 1}])
    assert r.status_code == 400 and "unknown sku" in r.text
    r = client.post("/api/labels/bind", json={"label_id": "X", "store": "S1", "model": "99", "sku": None})
    assert r.status_code == 400


def test_render_all_sizes_three_colors():
    for model in ["2.13", "2.9", "4.2", "7.5"]:
        img = render(LabelContent(name="Basmati Rice Premium Long Grain Extra", price=42, promo_price=35.95,
                                  unit="5 kg", sku="100002", ean="6281007054321", model=model))
        colors = {c for _, c in img.getcolors(10_000)}
        assert colors <= {(255, 255, 255), (0, 0, 0), (200, 16, 16)}


def test_demo_seed_and_password(gw, monkeypatch):
    from app import config
    with SessionLocal() as s:
        assert services.seed_demo(s, gw) is True
        assert services.seed_demo(s, gw) is False  # not twice
        assert s.query(Label).filter_by(status="ok").count() == 5
    monkeypatch.setattr(config, "DEMO_PASSWORD", "secret")
    with TestClient(app) as c:
        assert c.get("/").status_code == 401
        assert c.get("/api/health").status_code == 200
        assert c.get("/", auth=("admin", "wrong")).status_code == 401
        assert c.get("/", auth=("admin", "secret")).status_code == 200
        assert c.post("/admin/reset-demo", auth=("admin", "secret"), follow_redirects=False).status_code == 303


def test_excel_import_all_in_one(client, gw):
    from app.excel import make_template
    data = make_template()
    r = client.post("/api/import", files={"file": ("labels.xlsx", data)})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["labels_linked"] == 5 and j["products_new"] == 5 and j["prices_new"] == 5
    assert client.post("/api/worker/run").json()["ok"] == 5
    # Same file again: nothing changes, nothing is sent.
    j = client.post("/api/import", files={"file": ("labels.xlsx", data)}).json()
    assert j["labels_linked"] == 0 and j["labels_same"] == 5 and j["prices_new"] == 0
    assert client.post("/api/worker/run").json()["ok"] == 0


def test_excel_price_change_and_aliases(client, gw):
    import io
    from openpyxl import Workbook
    def book(price):
        wb = Workbook(); ws = wb.active
        ws.append(["Label ID", "Store Code", "Tag Size", "Article", "Barcode", "Product Name", "UOM", "Selling Price", "Offer Price"])
        ws.append(["T1", "S9", 2.9, 555, 6281000000017, "Dates Box", "1 kg", price, None])
        b = io.BytesIO(); wb.save(b); return b.getvalue()
    assert client.post("/api/import", files={"file": ("a.xlsx", book(20))}).json()["labels_linked"] == 1
    client.post("/api/worker/run")
    j = client.post("/api/import", files={"file": ("a.xlsx", book(18.5))}).json()
    assert j["prices_new"] == 1
    assert client.post("/api/worker/run").json()["ok"] == 1
    lab = client.get("/api/labels").json()[0]
    assert lab["sku"] == "555" and lab["model"] == "2.9"


def test_excel_bad_rows_give_clear_errors(client):
    import io
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active
    ws.append(["label_id", "store", "size", "sku", "name", "price"])
    ws.append(["T1", "S1", "9.9", "1", "X", 5])
    b = io.BytesIO(); wb.save(b)
    r = client.post("/api/import", files={"file": ("bad.xlsx", b.getvalue())})
    assert r.status_code == 400 and "row 2" in r.text and "size" in r.text
    r = client.post("/admin/import", files={"file": ("bad.xlsx", b.getvalue())}, follow_redirects=False)
    assert r.status_code == 303 and "err=" in r.headers["location"]


def test_admin_page_and_template(client, gw):
    with SessionLocal() as s:
        services.seed_demo(s, gw)
    page = client.get("/").text
    assert "Shelf Label Server" in page and "TAG003" in page and "Up to date" in page
    r = client.get("/admin/template.xlsx")
    assert r.status_code == 200 and r.content[:2] == b"PK"
    r = client.post("/admin/import", files={"file": ("t.xlsx", r.content)}, follow_redirects=False)
    assert "msg=" in r.headers["location"]


def test_ap_collects_and_confirms(gw):
    """The emulated AP flow: server marks jobs 'sent', AP polls, AP confirms."""
    from app.gateway import CollectingGateway
    cg = CollectingGateway()
    set_gateway(cg)
    with TestClient(app) as c:
        with SessionLocal() as s:
            services.seed_demo(s, cg)
            assert s.query(Label).filter_by(status="sent").count() == 5
        r = c.get("/ap/v1/poll", params={"ap_id": "AP-S001-1", "store": "S001", "info": "Postman"})
        jobs = r.json()["jobs"]
        assert len(jobs) == 5 and jobs[0]["png_base64"]
        assert c.get("/ap/v1/poll", params={"ap_id": "AP-S001-1"}).json()["jobs"] == []  # not twice
        res = [{"job_id": j["job_id"], "ok": True, "battery": 97} for j in jobs[:4]]
        res.append({"job_id": jobs[4]["job_id"], "ok": False, "error": "no answer"})
        out = c.post("/ap/v1/result", json={"ap_id": "AP-S001-1", "results": res}).json()
        assert out["ok"] == 4 and out["retry"] == 1
        labels = {l["id"]: l for l in c.get("/api/labels").json()}
        assert labels["TAG001"]["status"] == "ok" and labels["TAG001"]["battery"] == 97
        assert labels["TAG005"]["status"] == "pending"
        c.post("/api/worker/run")
        again = c.get("/ap/v1/poll", params={"ap_id": "AP-S001-1"}).json()["jobs"]
        assert [j["label_id"] for j in again] == ["TAG005"]
        aps = c.get("/api/aps").json()
        assert aps[0]["online"] is True and aps[0]["info"] == "Postman"
        assert "Access points" in c.get("/").text


def test_ap_key_and_timeout(gw, monkeypatch):
    from datetime import timedelta
    from app import config
    from app.gateway import CollectingGateway
    cg = CollectingGateway()
    set_gateway(cg)
    monkeypatch.setattr(config, "DEMO_PASSWORD", "secret")
    with TestClient(app) as c:
        assert c.get("/ap/v1/poll", params={"ap_id": "A"}).status_code == 401
        assert c.get("/ap/v1/poll", params={"ap_id": "A"}, headers={"X-AP-Key": "secret"}).status_code == 200
    with SessionLocal() as s:
        services.upsert_products(s, [{"sku": "A", "name": "Apple"}])
        services.add_prices(s, [{"store": "S1", "sku": "A", "price": 5}])
        services.bind_label(s, label_id="L", store="S1", model="2.9", sku="A")
        now = utcnow() + timedelta(seconds=1)
        services.worker_tick(s, cg, now)
        assert len(services.ap_poll(s, "AP9", "S1", now=now)) == 1
        later = now + timedelta(seconds=config.AP_ACK_TIMEOUT + 1)
        assert services.worker_tick(s, cg, later)["timed_out"] == 1
        assert s.get(Label, "L").status in ("pending", "sent")


def test_old_database_gets_new_columns(gw):
    from sqlalchemy import inspect, text
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE label_updates DROP COLUMN delivered_at"))
    init_db()
    assert "delivered_at" in {c["name"] for c in inspect(engine).get_columns("label_updates")}
