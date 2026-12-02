"""The admin page HTML. Plain HTML + CSS, no build step."""
import html
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from . import config
from .tag_models import TAG_MODELS

e = html.escape

STATUS = {
    "ok": ("Up to date", "ok"),
    "pending": ("Waiting", "wait"),
    "sent": ("Sent to AP", "wait"),
    "failed": ("Failed", "bad"),
    "no_price": ("No price", "bad"),
    "new": ("Not linked", "idle"),
}

CSS = """
:root{--bg:#f4f6f9;--card:#fff;--ink:#14213a;--muted:#64708a;--line:#e3e8ef;--brand:#1f3a5f;--brand2:#2d5a8e;
--ok:#1a7f4b;--okbg:#e6f4ec;--wait:#a15c00;--waitbg:#fdf1de;--bad:#b42318;--badbg:#fde8e6;--idle:#5b6473;--idlebg:#eef0f3}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 "Segoe UI",system-ui,-apple-system,Roboto,Arial,sans-serif}
a{color:var(--brand2);text-decoration:none}a:hover{text-decoration:underline}
header{background:var(--brand);color:#fff}
.bar{max-width:1240px;margin:0 auto;padding:14px 24px;display:flex;align-items:center;gap:14px}
.logo{width:34px;height:34px;border-radius:8px;background:#fff;color:var(--brand);display:grid;place-items:center;font-weight:800;font-size:12px;letter-spacing:.5px}
.bar h1{font-size:17px;margin:0;font-weight:600}.bar .sub{font-size:12px;opacity:.75}
.bar .right{margin-left:auto;display:flex;gap:16px;align-items:center;font-size:13px}.bar .right a{color:#fff;opacity:.85}
.tag{background:rgba(255,255,255,.15);padding:3px 9px;border-radius:99px;font-size:12px}
main{max-width:1240px;margin:0 auto;padding:24px}
.flash{padding:11px 14px;border-radius:8px;margin-bottom:18px;font-size:13.5px}
.flash.good{background:var(--okbg);color:var(--ok)}.flash.err{background:var(--badbg);color:var(--bad)}
.stats{display:grid;grid-template-columns:repeat(5,1fr);gap:14px;margin-bottom:20px}
.stat{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.stat .n{font-size:26px;font-weight:650;line-height:1.1}.stat .l{color:var(--muted);font-size:12.5px;margin-top:2px}
.stat.ok .n{color:var(--ok)}.stat.wait .n{color:var(--wait)}.stat.bad .n{color:var(--bad)}
.row{display:grid;grid-template-columns:1.3fr 1fr;gap:16px;margin-bottom:24px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:18px 20px}
.card h2{font-size:15px;margin:0 0 4px;font-weight:600}.card p.hint{color:var(--muted);margin:0 0 14px;font-size:13px}
.drop{border:1.5px dashed #b8c3d3;border-radius:8px;padding:16px;display:flex;gap:12px;align-items:center;background:#fafbfd}
.drop input[type=file]{flex:1;font-size:13px}
button,.btn{font:inherit;font-size:13px;border-radius:7px;padding:8px 14px;border:1px solid var(--line);background:#fff;color:var(--ink);cursor:pointer;white-space:nowrap}
button.primary{background:var(--brand);border-color:var(--brand);color:#fff}button.primary:hover{background:var(--brand2)}
button:hover{border-color:#b8c3d3}button.danger{color:var(--bad)}button.small{padding:5px 10px;font-size:12px}
.actions{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px}
.link-form{display:grid;grid-template-columns:repeat(5,1fr) auto;gap:8px;align-items:end}
.link-form label{font-size:11.5px;color:var(--muted);display:flex;flex-direction:column;gap:3px}
input[type=text],select{font:inherit;font-size:13px;padding:7px 9px;border:1px solid var(--line);border-radius:7px;background:#fff;width:100%}
.section-head{display:flex;align-items:center;gap:12px;margin:6px 0 14px}.section-head h2{font-size:16px;margin:0;font-weight:600}
.filters{display:flex;gap:6px;margin-left:12px}.chip{white-space:nowrap;padding:5px 11px;border-radius:99px;border:1px solid var(--line);background:#fff;font-size:12.5px;cursor:pointer}
.chip.on{background:var(--ink);color:#fff;border-color:var(--ink)}
input.search{margin-left:auto;width:280px;flex:none}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:16px}
.lab{background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden;display:flex;flex-direction:column}
.shelf{background:linear-gradient(#e9edf2,#dde3ea);padding:16px;display:grid;place-items:center;min-height:150px;border-bottom:1px solid var(--line)}
.shelf img{max-width:100%;max-height:170px;border-radius:4px;box-shadow:0 1px 0 #c9d1dc,0 4px 10px rgba(20,33,58,.12);background:#fff}
.shelf .empty{color:var(--muted);font-size:12.5px}
.info{padding:12px 14px;display:flex;flex-direction:column;gap:6px;flex:1}
.info .top{display:flex;align-items:center;justify-content:space-between;gap:8px}
.info .id{font-weight:650;font-size:14px}.info .name{font-size:13px}
.meta{color:var(--muted);font-size:12px;display:flex;flex-wrap:wrap;gap:4px 12px}
.foot{display:flex;align-items:center;justify-content:space-between;margin-top:auto;padding-top:6px;border-top:1px solid var(--line)}
.pill{font-size:11.5px;font-weight:600;padding:3px 9px;border-radius:99px}
.pill.ok{background:var(--okbg);color:var(--ok)}.pill.wait{background:var(--waitbg);color:var(--wait)}
.pill.bad{background:var(--badbg);color:var(--bad)}.pill.idle{background:var(--idlebg);color:var(--idle)}
.batt{font-size:12px;color:var(--muted)}
table{width:100%;border-collapse:collapse;font-size:13px}th{text-align:left;color:var(--muted);font-weight:600;font-size:12px}
td,th{padding:8px 10px;border-bottom:1px solid var(--line)}
.none{color:var(--muted);text-align:center;padding:40px;background:var(--card);border:1px dashed var(--line);border-radius:10px}
code{background:#eef1f5;padding:1px 5px;border-radius:4px;font-size:12px}
footer{color:var(--muted);font-size:12px;text-align:center;padding:24px}
@media(max-width:900px){.stats{grid-template-columns:repeat(2,1fr)}.row{grid-template-columns:1fr}.link-form{grid-template-columns:1fr 1fr}.search{width:100%}}
"""

JS = """
const chips=[...document.querySelectorAll('.chip')],cards=[...document.querySelectorAll('.lab')],q=document.getElementById('q');
let want='all';
function apply(){const t=(q.value||'').toLowerCase();cards.forEach(c=>{const okS=want==='all'||c.dataset.s===want;
const okT=!t||c.dataset.t.includes(t);c.style.display=okS&&okT?'':'none'})}
chips.forEach(ch=>ch.onclick=()=>{chips.forEach(x=>x.classList.remove('on'));ch.classList.add('on');want=ch.dataset.f;apply()});
q&&q.addEventListener('input',apply);
"""


def _local(dt: datetime | None) -> str:
    if not dt:
        return "never"
    local = dt.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(config.TIMEZONE))
    return local.strftime("%d %b, %H:%M")


def _money(v: float | None) -> str:
    return "" if v is None else f"{config.CURRENCY} {v:,.2f}"


def _ap_block(aps: list, gateway: str) -> str:
    if gateway != "emulator":
        return ""
    if not aps:
        body = ("<p class=hint style='margin:0'>No AP has connected yet. Start the AP emulator on any computer "
                "(see <code>ap_emulator/README.md</code>). Labels wait as <b>Sent to AP</b> until an AP collects them.</p>")
    else:
        rows = "".join(
            f"<tr><td><b>{e(a.id)}</b></td><td>{e(a.store_code)}</td>"
            f"<td><span class='pill {'ok' if on else 'bad'}'>{'Online' if on else 'Offline'}</span></td>"
            f"<td>{n}</td><td>{_local(a.last_seen)}</td><td style='color:var(--muted)'>{e(a.info or '')}</td></tr>"
            for a, on, n in aps)
        body = f"<table><tr><th>AP</th><th>Store</th><th>Status</th><th>Labels</th><th>Last call</th><th>Device</th></tr>{rows}</table>"
    return f"<div class=card style='margin-bottom:24px'><h2>Access points</h2><p class=hint>APs call this server every few seconds to collect new label pictures.</p>{body}</div>"


def render_page(*, labels: list, contents: dict, stats: dict, failed: list, stores: list, aps: list | None = None,
                gateway: str = "fake", msg: str = "", err: str = "") -> str:
    flash = ""
    if msg:
        flash = f"<div class='flash good'>{e(msg)}</div>"
    if err:
        flash = f"<div class='flash err'>{e(err)}</div>"

    cards = []
    for l in labels:
        text, cls = STATUS.get(l.status, (l.status, "idle"))
        c = contents.get(l.id)
        name = c.name if c else ""
        if c and c.promo_price is not None and c.promo_price < c.price:
            price = f"<b style='color:var(--bad)'>{_money(c.promo_price)}</b> <s style='color:var(--muted)'>{_money(c.price)}</s>"
        else:
            price = f"<b>{_money(c.price)}</b>" if c else ""
        img = (f"<img loading=lazy alt='Label {e(l.id)}' src='/api/labels/{e(l.id)}/preview.png?v={e((l.last_content_hash or 'x')[:10])}'>"
               if c else "<div class=empty>Nothing to show yet</div>")
        batt = f"<span class=batt>Battery {l.battery}%</span>" if l.battery is not None else "<span class=batt></span>"
        search = " ".join([l.id, l.store_code, l.sku or "", name]).lower()
        group = "ok" if l.status == "ok" else "pending" if l.status in ("pending", "sent") else "failed" if l.status in ("failed", "no_price") else "other"
        cards.append(f"""<div class=lab data-s='{group}' data-t='{e(search)}'>
<div class=shelf>{img}</div>
<div class=info><div class=top><span class=id>{e(l.id)}</span><span class='pill {cls}'>{text}</span></div>
<div class=name>{e(name) or '<span style=color:var(--muted)>No product</span>'}</div>
<div>{price}</div>
<div class=meta><span>Store {e(l.store_code)}</span><span>Size {e(l.model)}"</span><span>SKU {e(l.sku or '-')}</span><span>Updated {_local(l.last_update_at)}</span></div>
<div class=foot>{batt}<form method=post action='/admin/refresh/{e(l.id)}'><button class=small>Refresh</button></form></div>
</div></div>""")
    grid = f"<div class=grid>{''.join(cards)}</div>" if cards else (
        "<div class=none>No labels yet. Upload an Excel file above, or download the template to start.</div>")

    fail_rows = "".join(
        f"<tr><td>{e(u.label_id)}</td><td>{e(u.reason)}</td><td>{u.tries}</td><td>{e(u.error)}</td><td>{_local(u.done_at)}</td></tr>"
        for u in failed)
    fail_block = (f"<div class=card style='margin-top:24px'><h2>Failed updates</h2><p class=hint>These labels did not answer after {config.MAX_TRIES} tries.</p>"
                  f"<table><tr><th>Label</th><th>Reason</th><th>Tries</th><th>Error</th><th>When</th></tr>{fail_rows}</table></div>") if failed else ""

    models = "".join(f"<option>{m}</option>" for m in TAG_MODELS)
    store_opts = "".join(f"<option value='{e(s.code)}'>{e(s.name)}</option>" for s in stores)

    return f"""<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>
<title>Shelf Label Server</title><style>{CSS}</style></head><body>
<header><div class=bar><div class=logo>ESL</div><div><h1>Shelf Label Server</h1><div class=sub>Prices to shelf labels, automatically</div></div>
<div class=right><span class=tag>Demo</span><a href=/docs>API</a></div></div></header>
<main>{flash}
<div class=stats>
<div class=stat><div class=n>{stats['labels']}</div><div class=l>Labels</div></div>
<div class='stat ok'><div class=n>{stats['ok']}</div><div class=l>Up to date</div></div>
<div class='stat wait'><div class=n>{stats['pending']}</div><div class=l>Waiting to send</div></div>
<div class='stat bad'><div class=n>{stats['failed']}</div><div class=l>Failed</div></div>
<div class=stat><div class=n>{stats['products']}</div><div class=l>Products</div></div>
</div>
<div class=row>
<div class=card><h2>Import from Excel</h2><p class=hint>One row per label: label, store, size, product and price. Upload again any time. Only changed labels are updated.</p>
<form method=post action=/admin/import enctype=multipart/form-data><div class=drop>
<input type=file name=file accept='.xlsx,.csv' required><button class=primary>Upload</button></div></form>
<p class=hint style='margin:10px 0 0'><a href=/admin/template.xlsx>Download the Excel template</a> &nbsp;·&nbsp; .xlsx or .csv</p></div>
<div class=card><h2>Actions</h2><p class=hint>The server checks for changes every few seconds.</p>
<div class=actions>
<form method=post action=/admin/worker><button>Send updates now</button></form>
<form method=post action=/admin/reset-demo onsubmit="return confirm('Delete all data and load the demo data again?')"><button class=danger>Reset demo data</button></form>
</div>
<form method=post action=/admin/bind class=link-form>
<label>Label<input type=text name=label_id required placeholder=TAG010></label>
<label>Store<input type=text name=store list=stores required placeholder=S001></label>
<label>Size<select name=model>{models}</select></label>
<label>SKU<input type=text name=sku required placeholder=100001></label>
<label>AP<input type=text name=ap_id placeholder=optional></label>
<button>Link</button></form><datalist id=stores>{store_opts}</datalist></div>
</div>
{_ap_block(aps or [], gateway)}
<div class=section-head><h2>Labels</h2>
<div class=filters><span class='chip on' data-f=all>All</span><span class=chip data-f=ok>Up to date</span><span class=chip data-f=pending>Waiting</span><span class=chip data-f=failed>Failed</span></div>
<input id=q class=search type=text placeholder='Search label, SKU, product...'></div>
{grid}
{fail_block}
</main><footer>Shelf Label Server · times in {e(config.TIMEZONE)} · prices in {e(config.CURRENCY)}</footer>
<script>{JS}</script></body></html>"""
