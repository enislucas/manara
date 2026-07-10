"""Manara viewer: a stdlib http.server page (no framework) that renders the
newest brief in the purple-blue cyberpunk theme, logs reading
behavior to data/reads.jsonl, and turns the feedback box into
briefs/FEEDBACK-YYYY-MM-DD.md + data/feedback.jsonl rows.

Localhost only. No external requests, ever.
"""
from __future__ import annotations

import html
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import util

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HOST, PORT = "127.0.0.1", 8737


# ---------------------------- brief loading ---------------------------------

def newest_brief() -> tuple[str, str] | None:
    briefs = sorted(util.BRIEFS.glob("BRIEF-*.md"), reverse=True)
    if not briefs:
        return None
    date = briefs[0].stem.replace("BRIEF-", "")
    return date, util.read_text(briefs[0])


def parse_fence(md: str) -> list[dict]:
    m = re.search(r"```manara-items\s*\n(.*?)```", md, re.S)
    rows = []
    if m:
        for line in m.group(1).strip().splitlines():
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return rows


# ---------------------------- tiny markdown renderer ------------------------

def render_inline(s: str) -> str:
    s = html.escape(s, quote=False)
    s = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)",
               r'<figure><img src="\2" alt="\1" loading="lazy"><figcaption>\1</figcaption></figure>', s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2" target="_blank" rel="noopener">\1</a>', s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<i>\1</i>", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    return s


def md_to_html(md: str) -> str:
    """Small renderer for model-written markdown: headings, lists, quotes,
    fences, images, links, paragraphs. Items (### Bn.) become <details>."""
    md = re.sub(r"```manara-items\s*\n.*?```", "", md, flags=re.S)  # machine block hidden
    out: list[str] = []
    in_code = in_item = False
    list_tag = ""  # "", "ul" or "ol"
    para: list[str] = []
    quote: list[str] = []

    def flush_para():
        nonlocal para
        if para:
            out.append("<p>" + render_inline(" ".join(para)) + "</p>")
            para = []

    def flush_quote():
        nonlocal quote
        if quote:
            out.append("<blockquote>" + "<br>".join(render_inline(q) for q in quote) + "</blockquote>")
            quote = []

    def close_list():
        nonlocal list_tag
        if list_tag:
            out.append(f"</{list_tag}>")
            list_tag = ""

    def close_item():
        nonlocal in_item
        if in_item:
            out.append("</div></details>")
            in_item = False

    for line in md.splitlines():
        if line.strip().startswith("```"):
            flush_para(); flush_quote(); close_list()
            out.append("<pre><code>" if not in_code else "</code></pre>")
            in_code = not in_code
            continue
        if in_code:
            out.append(html.escape(line))
            continue
        h3 = re.match(r"^###\s+(B\d+)\.\s*(.*)$", line)
        if h3:
            flush_para(); flush_quote(); close_list(); close_item()
            bid, title = h3.group(1), h3.group(2)
            out.append(f'<details class="item" data-bid="{bid}" open>'
                       f'<summary><span class="bid">{bid}</span> {render_inline(title)}</summary><div>')
            in_item = True
            continue
        h = re.match(r"^(#{1,4})\s+(.*)$", line)
        if h:
            flush_para(); flush_quote(); close_list()
            if len(h.group(1)) <= 2:
                close_item()
            lvl = len(h.group(1))
            out.append(f"<h{lvl}>{render_inline(h.group(2))}</h{lvl}>")
            continue
        li = re.match(r"^\s*([-*]|\d+\.)\s+(.*)$", line)
        if li:
            flush_para(); flush_quote()
            tag = "ol" if li.group(1)[0].isdigit() else "ul"
            if list_tag != tag:
                close_list()
                out.append(f"<{tag}>")
                list_tag = tag
            out.append("<li>" + render_inline(li.group(2)) + "</li>")
            continue
        if line.strip().startswith(">"):
            flush_para(); close_list()
            quote.append(line.strip().lstrip("> "))
            continue
        if re.match(r"^\s*(---|\*\*\*)\s*$", line):
            flush_para(); flush_quote(); close_list()
            out.append("<hr>")
            continue
        if not line.strip():
            flush_para(); flush_quote(); close_list()
            continue
        flush_quote(); close_list()
        para.append(line.strip())
    flush_para(); flush_quote(); close_list(); close_item()
    if in_code:
        out.append("</code></pre>")
    return "\n".join(out)


# ---------------------------- page template ---------------------------------

CSS = """
:root{--bg:#0A0E1A;--bg2:#0F1526;--panel:#121A30;--panel2:#182240;
--cyan:#00E5FF;--mag:#FF2D95;--pur:#9D4EDD;--amber:#FFD60A;--good:#39D98A;
--ink:#EAF2FF;--ink2:#9AA6C3;--ink3:#5E6A8C;--line:rgba(0,229,255,.25);
--glow-c:0 0 12px rgba(0,229,255,.45);--glow-m:0 0 12px rgba(255,45,149,.45);--r:14px;}
*{box-sizing:border-box}
html,body{margin:0;padding:0;background:var(--bg);color:var(--ink);
font-family:-apple-system,'Segoe UI',Roboto,system-ui,sans-serif;font-size:16px;}
body::before{content:"";position:fixed;inset:0;pointer-events:none;z-index:0;
background:repeating-linear-gradient(0deg,rgba(255,255,255,.015) 0 1px,transparent 1px 3px);}
#app{position:relative;z-index:1;max-width:860px;margin:0 auto;padding:18px 16px 80px;}
header{padding:6px 0 18px;border-bottom:1px solid var(--line);margin-bottom:18px;}
.kicker{font-size:12px;letter-spacing:3px;color:var(--mag);text-shadow:var(--glow-m);text-transform:uppercase;}
h1.logo{margin:2px 0 4px;font-size:30px;letter-spacing:3px;color:var(--cyan);
text-shadow:var(--glow-c);font-family:ui-monospace,'Cascadia Mono',monospace;}
h1.logo span{color:var(--ink3);font-size:18px;letter-spacing:0;}
.sub{font-size:13px;color:var(--ink2);}
h1{font-size:24px;color:var(--ink);}
h2{font-size:16px;letter-spacing:2px;color:var(--cyan);text-transform:uppercase;
margin:26px 0 10px;padding-bottom:6px;border-bottom:1px solid var(--line);}
h3,h4{color:var(--ink);}
a{color:var(--cyan);text-decoration:none;} a:hover{text-decoration:underline;}
p{line-height:1.65;color:var(--ink);} li{line-height:1.6;margin:4px 0;}
blockquote{border-left:3px solid var(--pur);margin:10px 0;padding:4px 14px;color:var(--ink2);
background:rgba(157,78,221,.06);border-radius:0 8px 8px 0;}
code{font-family:ui-monospace,'Cascadia Mono',monospace;font-size:13px;color:#8fd0ff;
background:#10182a;padding:2px 6px;border-radius:6px;}
pre{background:var(--bg2);border:1px solid var(--line);border-radius:var(--r);
padding:12px;overflow-x:auto;} pre code{background:none;padding:0;}
hr{border:none;border-top:1px solid var(--line);margin:18px 0;}
figure{margin:12px 0;} figure img{max-width:100%;border-radius:10px;border:1px solid var(--line);
box-shadow:0 0 0 1px rgba(0,0,0,.4);}
figcaption{font-size:12px;color:var(--ink3);margin-top:4px;}
details.item{background:linear-gradient(180deg,var(--panel),var(--bg2));border:1px solid var(--line);
border-radius:var(--r);margin:12px 0;box-shadow:0 0 0 1px rgba(0,0,0,.4),inset 0 1px 0 rgba(255,255,255,.04);}
details.item>summary{cursor:pointer;padding:13px 16px;font-weight:700;font-size:15px;
color:var(--ink);list-style:none;display:flex;gap:10px;align-items:baseline;}
details.item>summary::-webkit-details-marker{display:none;}
details.item>summary:before{content:"▸";color:var(--mag);transition:transform .15s;}
details.item[open]>summary:before{transform:rotate(90deg);}
details.item>div{padding:0 18px 14px;}
.bid{color:var(--cyan);font-family:ui-monospace,monospace;text-shadow:var(--glow-c);}
#fb{background:linear-gradient(180deg,var(--panel),var(--bg2));border:1px solid var(--pur);
border-radius:var(--r);padding:18px;margin-top:30px;box-shadow:0 0 14px rgba(157,78,221,.25);}
#fb h2{border:none;color:var(--pur);margin-top:0;}
.fbitem{border-top:1px solid rgba(255,255,255,.07);padding:10px 0;}
.fbitem .t{font-size:14px;color:var(--ink);margin-bottom:8px;}
.vbtns{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:8px;}
.vb{padding:8px 14px;border-radius:999px;border:1px solid var(--line);background:var(--bg);
color:var(--ink2);font-size:13px;cursor:pointer;user-select:none;}
.vb.on{color:var(--cyan);border-color:var(--cyan);box-shadow:var(--glow-c);background:rgba(0,229,255,.08);}
.vb.warn.on{color:var(--amber);border-color:var(--amber);box-shadow:0 0 12px rgba(255,214,10,.4);background:rgba(255,214,10,.08);}
.vb.bad.on{color:var(--mag);border-color:var(--mag);box-shadow:var(--glow-m);background:rgba(255,45,149,.08);}
input[type=text],textarea{background:var(--bg);color:var(--ink);border:1px solid var(--line);
border-radius:10px;padding:10px 12px;font-size:14px;width:100%;outline:none;font-family:inherit;}
input:focus,textarea:focus{border-color:var(--cyan);box-shadow:var(--glow-c);}
textarea{min-height:90px;}
.stars{display:flex;gap:8px;margin:10px 0;}
.star{width:44px;height:44px;border-radius:10px;border:1px solid var(--line);background:var(--bg);
color:var(--ink3);font-size:18px;cursor:pointer;display:flex;align-items:center;justify-content:center;}
.star.on{color:var(--amber);border-color:var(--amber);box-shadow:0 0 12px rgba(255,214,10,.4);}
button.submit{margin-top:14px;width:100%;padding:14px;font-size:16px;font-weight:700;letter-spacing:1px;
background:linear-gradient(135deg,rgba(0,229,255,.18),rgba(157,78,221,.18));border:1px solid var(--cyan);
color:var(--cyan);border-radius:10px;cursor:pointer;box-shadow:var(--glow-c);}
button.submit:disabled{opacity:.4;box-shadow:none;}
#toast{position:fixed;left:50%;bottom:26px;transform:translateX(-50%);z-index:99;
background:var(--panel2);border:1px solid var(--good);color:var(--ink);border-radius:12px;
padding:10px 18px;font-size:14px;font-weight:700;box-shadow:0 0 12px rgba(57,217,138,.5);
opacity:0;pointer-events:none;transition:opacity .25s;}
#toast.show{opacity:1;}
.empty{padding:40px;text-align:center;color:var(--ink2);}
.label{display:block;font-size:12px;color:var(--ink2);margin:12px 0 6px;letter-spacing:1px;text-transform:uppercase;}
"""

JS = """
const BRIEF_DATE = "@@DATE@@";
const t0 = Date.now();
function post(path, obj){
  const body = JSON.stringify(obj);
  if (navigator.sendBeacon && path === "/event"){
    navigator.sendBeacon(path, new Blob([body], {type: "application/json"}));
  } else {
    fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body});
  }
}
post("/event", {event: "open", brief_date: BRIEF_DATE, item_id: null, dwell_s: null});
document.querySelectorAll("details.item").forEach(d => {
  d.addEventListener("toggle", () => {
    if (d.open) post("/event", {event: "expand", brief_date: BRIEF_DATE,
      item_id: d.dataset.itemId || null, dwell_s: null});
  });
});
let closed = false;
function logClose(){
  if (closed) return; closed = true;
  post("/event", {event: "close", brief_date: BRIEF_DATE, item_id: null,
    dwell_s: Math.round((Date.now() - t0) / 1000)});
}
window.addEventListener("pagehide", logClose);
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden") logClose();
});

// feedback form
const state = {rating: null, items: {}};
document.querySelectorAll(".vb").forEach(b => {
  b.addEventListener("click", () => {
    const row = b.closest(".fbitem"); const bid = row.dataset.bid;
    const was = b.classList.contains("on");
    row.querySelectorAll(".vb").forEach(x => x.classList.remove("on"));
    if (!was) b.classList.add("on");
    state.items[bid] = state.items[bid] || {};
    state.items[bid].verdict = was ? null : b.dataset.v;
  });
});
document.querySelectorAll(".star").forEach(s => {
  s.addEventListener("click", () => {
    state.rating = parseInt(s.dataset.n);
    document.querySelectorAll(".star").forEach(x =>
      x.classList.toggle("on", parseInt(x.dataset.n) <= state.rating));
  });
});
const form = document.getElementById("fbform");
if (form) form.addEventListener("submit", async ev => {
  ev.preventDefault();
  const items = [];
  document.querySelectorAll(".fbitem").forEach(row => {
    const bid = row.dataset.bid;
    const verdict = (state.items[bid] || {}).verdict || null;
    const comment = row.querySelector("input").value.trim();
    if (verdict || comment) items.push({brief_id: bid, item_id: row.dataset.itemId,
      title: row.dataset.title, verdict, comment});
  });
  const payload = {brief_date: BRIEF_DATE, rating: state.rating,
    text: document.getElementById("fbtext").value.trim(), items};
  const btn = document.getElementById("fbsubmit");
  btn.disabled = true; btn.textContent = "Saving...";
  try {
    const r = await fetch("/feedback", {method: "POST",
      headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)});
    if (!r.ok) throw new Error(await r.text());
    btn.textContent = "Saved. Shukran!";
    const toast = document.getElementById("toast");
    toast.textContent = "Feedback saved: FEEDBACK-" + BRIEF_DATE + ".md";
    toast.classList.add("show");
    setTimeout(() => toast.classList.remove("show"), 4000);
  } catch (e) {
    btn.disabled = false; btn.textContent = "Save feedback";
    alert("Could not save feedback: " + e.message);
  }
});
"""

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Manara @@DATE@@</title><style>@@CSS@@</style></head>
<body><div id="app">
<header>
  <div class="kicker">AI news watchtower // self-learning repository</div>
  <h1 class="logo">MANARA <span>المنارة</span></h1>
  <div class="sub">@@SUB@@</div>
</header>
@@CONTENT@@
@@FORM@@
</div>
<div id="toast"></div>
<script>@@JS@@</script>
</body></html>"""


def feedback_form(rows: list[dict], titles: dict[str, str]) -> str:
    if not rows:
        return ""
    items_html = []
    for row in sorted(rows, key=lambda r: r.get("rank", 99)):
        bid = html.escape(str(row.get("brief_id", "")))
        iid = html.escape(str(row.get("item_id", "")))
        title = html.escape(titles.get(row.get("brief_id", ""), row.get("why_included", ""))[:110])
        items_html.append(f"""
<div class="fbitem" data-bid="{bid}" data-item-id="{iid}" data-title="{title}">
  <div class="t"><span class="bid">{bid}</span> {title}</div>
  <div class="vbtns">
    <span class="vb" data-v="useful">useful</span>
    <span class="vb warn" data-v="noise">noise</span>
    <span class="vb" data-v="act">act on this</span>
    <span class="vb bad" data-v="wrong-mapping">wrong mapping</span>
  </div>
  <input type="text" placeholder="optional comment for this item" maxlength="500">
</div>""")
    stars = "".join(f'<div class="star" data-n="{n}">{n}</div>' for n in range(1, 6))
    return f"""
<form id="fbform"><div id="fb">
<h2>Your feedback (this is what makes the next brief better)</h2>
{''.join(items_html)}
<span class="label">This brief overall, 1 to 5</span>
<div class="stars">{stars}</div>
<span class="label">Anything you want the next brief to know</span>
<textarea id="fbtext" placeholder="what was missing, what was noise, what to watch next..."></textarea>
<button class="submit" id="fbsubmit" type="submit">Save feedback</button>
</div></form>
"""


def build_page() -> str:
    found = newest_brief()
    if not found:
        content = ('<div class="empty">No brief yet. Press the Manara button '
                   '(manara.bat) to fetch and generate the first one.</div>')
        return (PAGE.replace("@@CSS@@", CSS).replace("@@JS@@", JS)
                .replace("@@DATE@@", "").replace("@@SUB@@", "no briefs on disk yet")
                .replace("@@CONTENT@@", content).replace("@@FORM@@", ""))
    date, md = found
    rows = parse_fence(md)
    titles = {m.group(1): m.group(2) for m in re.finditer(r"^###\s+(B\d+)\.\s*(.*)$", md, re.M)}
    content = md_to_html(md)
    # stamp item ids onto the <details> blocks so expand events carry them
    bid_to_item = {r.get("brief_id"): r.get("item_id") for r in rows}
    content = re.sub(r'data-bid="(B\d+)"',
                     lambda m: f'data-bid="{m.group(1)}" data-item-id="{html.escape(str(bid_to_item.get(m.group(1), "")))}"',
                     content)
    return (PAGE.replace("@@CSS@@", CSS).replace("@@JS@@", JS)
            .replace("@@DATE@@", date)
            .replace("@@SUB@@", f"brief for {date} · {len(rows)} ranked items · feedback box at the end")
            .replace("@@CONTENT@@", content)
            .replace("@@FORM@@", feedback_form(rows, titles)))


# ---------------------------- feedback persistence --------------------------

def valid_date(s) -> bool:
    return isinstance(s, str) and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", s))


def save_feedback(payload: dict) -> str:
    # brief_date becomes part of a file path: strict YYYY-MM-DD or today, never
    # anything else (verifier finding: traversal via crafted brief_date)
    date = payload.get("brief_date")
    if not valid_date(date):
        date = util.today()
    ts = util.now_iso()
    lines = [f"\n## Submitted {ts}\n"]
    if payload.get("rating"):
        lines.append(f"Overall rating: {payload['rating']}/5\n")
    if payload.get("text"):
        lines.append("Free text:\n> " + payload["text"].replace("\n", "\n> ") + "\n")
    items = payload.get("items") or []
    if items:
        lines.append("Item verdicts:")
        for it in items:
            v = it.get("verdict") or "no verdict"
            c = f" Comment: {it['comment']}" if it.get("comment") else ""
            lines.append(f"- {it.get('brief_id')} ({it.get('item_id')}): {v}.{c}")
        lines.append("")
    path = util.BRIEFS / f"FEEDBACK-{date}.md"
    existing = util.read_text(path)
    if not existing:
        existing = f"# Feedback for the {date} brief\n"
    util.write_text(path, existing + "\n".join(lines))

    for it in items:
        text = it.get("comment") or ""
        util.append_jsonl(util.FEEDBACK, {
            "id": util.short_id("f", text), "ts": ts, "brief_date": date,
            "item_id": it.get("item_id"), "verdict": it.get("verdict"),
            "rating": None, "text": text,
            "tags": util.tier_tags(text), "pii": util.is_sensitive(text),
        })
    if payload.get("rating") or payload.get("text"):
        text = payload.get("text") or ""
        util.append_jsonl(util.FEEDBACK, {
            "id": util.short_id("f", text), "ts": ts, "brief_date": date,
            "item_id": None, "verdict": None, "rating": payload.get("rating"),
            "text": text, "tags": util.tier_tags(text), "pii": util.is_sensitive(text),
        })
    return str(path)


# ---------------------------- http server -----------------------------------

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # quiet console, keep errors
        pass

    def _send(self, code: int, body: bytes, ctype: str = "text/html; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send(200, build_page().encode("utf-8"))
            return
        if self.path == "/health":
            self._send(200, b'{"ok": true}', "application/json")
            return
        m = re.match(r"^/assets/([\d-]+)/([^/?]+)$", self.path)
        if m:
            f = util.INBOX / m.group(1) / "assets" / Path(m.group(2)).name
            if f.exists() and f.is_file():
                ext = f.suffix.lower().lstrip(".")
                ctype = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
                         "gif": "image/gif", "webp": "image/webp"}.get(ext, "application/octet-stream")
                self._send(200, f.read_bytes(), ctype)
                return
        self._send(404, b"not found", "text/plain")

    def do_POST(self):
        # JSON content type required: a cross-origin form post cannot set this
        # without a CORS preflight this server never grants
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            self._send(400, b"expected application/json", "text/plain")
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
            if not isinstance(payload, dict):
                raise ValueError("payload must be an object")
        except (ValueError, json.JSONDecodeError):
            self._send(400, b"bad json", "text/plain")
            return
        try:
            if self.path == "/event":
                event = payload.get("event")
                if event not in ("open", "expand", "close"):
                    self._send(400, b"unknown event", "text/plain")
                    return
                bd = payload.get("brief_date")
                util.append_jsonl(util.READS, {
                    "id": util.short_id("r", str(payload)), "ts": util.now_iso(),
                    "brief_date": bd if valid_date(bd) else util.today(),
                    "event": event, "item_id": payload.get("item_id") or None,
                    "dwell_s": payload.get("dwell_s") if isinstance(payload.get("dwell_s"), (int, float)) else None,
                })
                self._send(200, b'{"ok": true}', "application/json")
                return
            if self.path == "/feedback":
                path = save_feedback(payload)
                print(f"[manara viewer] feedback saved: {path}")
                try:  # close the learning loop right away; feedback is saved either way
                    import harvest
                    harvest.process_feedback(verbose=False)
                except Exception as ex:
                    print(f"[manara viewer] harvest deferred to next button press: {ex}")
                self._send(200, json.dumps({"ok": True, "file": path}).encode(), "application/json")
                return
            self._send(404, b"not found", "text/plain")
        except Exception as ex:
            print(f"[manara viewer] error handling {self.path}: {ex}")
            self._send(500, b"internal error; feedback may not be saved", "text/plain")


def main() -> int:
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"[manara viewer] serving http://{HOST}:{PORT} (Ctrl+C stops it)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
