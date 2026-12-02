# ESL Server

Our own server for electronic shelf labels.
Chain: **SAP (later) → this server → AP in store → labels**.

Right now the AP is a **fake AP**: it saves each label as a picture in `output/labels/<store>/`.
When you know your AP brand, you swap in the real one (see "Next steps" below).

## Run it

Needs Python 3.11 or newer.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate     Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open:
- http://localhost:8000 : admin page (upload files, link labels, see label pictures)
- http://localhost:8000/docs : all API endpoints, you can try them there

## Try it in 1 minute

1. On the admin page, click **Download the Excel template** (or use `sample_data/labels-template.xlsx`).
2. Fill it in: one row per label (label_id, store, size, sku, ean, name, unit, price, promo_price, valid_from).
3. Upload it with **Import from Excel**. The labels appear with their pictures.
4. Change a price in Excel and upload again. Only that label is updated.

The pictures the fake AP "sends" are saved in `output/labels/<store>/`.

## Excel format

One sheet, one row per label. Column names can also be written like "Label ID", "Store Code",
"Barcode", "Product Name", "Selling Price", "Offer Price". See the **Help** sheet in the template.
You can also upload separate sheets or CSV files for products only or prices only.

## AP emulator (Postman)

Until the real AP arrives, **Postman plays the AP**.

1. In Postman: **Import** > pick `postman/ESL-AP-emulator.postman_collection.json`.
2. Click the collection > **Variables**: set `base_url` (http://localhost:8000 or your Railway link)
   and `password` (your DEMO_PASSWORD, empty if none). Save.
3. Run **1. AP poll**. Open the **Visualize** tab to see the label pictures the AP collected.
4. Run **2. AP confirm**. The labels turn **Up to date** on the web page.
5. Change a price (request **5**), wait 5 seconds, and run **1** again: only that label comes back.

How a label moves: `Waiting` > `Sent to AP` (ready to collect) > AP collects it > AP confirms > `Up to date`.
If the AP collects but does not confirm within 60 seconds, it counts as a failed try (3 tries, then `Failed`).

**When the real AP arrives:** if it can call a server we choose, it uses the same two endpoints
(`GET /ap/v1/poll`, `POST /ap/v1/result`). If it only speaks its maker's own protocol,
we write a small gateway in `app/gateway/` for it. Nothing else changes.

## How it works

| Part | File | What it does |
|---|---|---|
| The "one door" | `app/services.py` (`upsert_products`, `add_prices`) | All data comes in here: CSV, API, and later SAP |
| Prices and timing | `app/services.py` (`current_price`, `apply_due_prices`) | The newest price whose start time has passed is the live price. Future prices wait. |
| Excel import | `app/excel.py`, `services.import_sheets` | Reads .xlsx/.csv, makes the template |
| Label picture | `app/renderer.py` | Makes a white/black/red picture for each tag size (font: Inter, in `app/fonts`) |
| Admin page | `app/admin_page.py` | The web page design |
| Tag sizes | `app/tag_models.py` | Pixel sizes. **Fix these to match your real tags.** |
| Queue | `app/services.py` (`process_queue`) | Sends only labels whose content changed. Retries 3 times, then marks as failed. |
| AP connection | `app/gateway/`, `app/ap_api.py` | How APs get pictures. `emulator` (default): APs call in. `fake`: save files only. |
| Worker | `app/main.py` | Runs every 5 seconds in the background |
| Database | `app/models.py` | stores, products, prices, access_points, labels, label_updates |

## CSV formats

`products.csv`
```
sku,ean,name,unit
100001,6281007012345,Fresh Full Cream Milk,1 L
```

`prices.csv` (empty `valid_from` = starts now; no time zone = Qatar time)
```
store,sku,price,promo_price,valid_from
S001,100001,6.50,,
S001,100001,6.25,,2027-01-01 06:00
```

## Settings (environment variables)

| Name | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | SQLite file `esl.db` | Use PostgreSQL for real use |
| `TIMEZONE` | `Asia/Qatar` | Time zone for prices without one |
| `CURRENCY` | `QAR` | Shown on labels |
| `WORKER_INTERVAL` | `5` | Seconds between worker rounds |
| `MAX_TRIES` | `3` | Tries before a label is marked failed |
| `GATEWAY` | `emulator` | `emulator` = APs call in to collect pictures. `fake` = only save picture files |
| `AP_KEY` | empty | Key APs send in header `X-AP-Key`. Empty = use DEMO_PASSWORD |
| `AP_ACK_TIMEOUT` | `60` | Seconds an AP has to confirm a picture |
| `DEMO_PASSWORD` | empty (off) | Password for the whole site. **Set it when online.** |
| `DEMO_USER` | `admin` | User name for the password |
| `SEED_DEMO` | `0` | `1` = load sample data when the database is empty |
| `API_KEY` | empty (off) | If set, API calls need header `X-API-Key` |

## Put it online (Render.com)

1. Put this folder in a GitHub repository.
2. On render.com: **New > Blueprint**, pick the repository. It reads `render.yaml`.
3. Type a password for `DEMO_PASSWORD` and click **Apply**.
4. Open the `https://....onrender.com` link. Log in with user `admin` and your password.

The free plan sleeps after 15 minutes without visitors and takes about a minute to wake up.
Its data is lost on restart, but demo data loads again on its own (`SEED_DEMO=1`).
For a client meeting, the "starter" plan never sleeps.

There is also a `Dockerfile` for any host that runs Docker.

## Tests

```bash
pytest -q
```

## Next steps

1. **Real AP:** see "When the real AP arrives" above. Send the AP's API document and we add it.
2. **Tag sizes:** put the real pixel sizes and colors in `app/tag_models.py`.
3. **Arabic names:** add `arabic-reshaper`, `python-bidi` and an Arabic font to the renderer.
4. **Real user accounts** instead of one shared password.
5. **SAP (later):** a new endpoint that receives SAP IDocs and calls `upsert_products` / `add_prices`.
