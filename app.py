"""Manara desktop app: a native window (pywebview over Edge WebView2).

This is the control surface. It never calls the AI. It reads and writes plain
files: sources.yaml, config.yaml, the queue of added links and raw ideas, and
the feedback that feeds the learning loop. The brief itself is produced when the
user says "go" in Claude Code (see GO.md). The app has a free "Fetch now" preview
that runs the fetch stage (no AI) so you can pull today's items without the brief.
"""
from __future__ import annotations

import base64
import html as _html
import json
import re
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

# Launched from the desktop shortcut via pythonw (no console), sys.stdout/stderr are
# None. The module-level stdout setup below and in imported modules would crash on that,
# so give the app a log file first. This is why the shortcut silently did nothing.
if sys.stdout is None or sys.stderr is None:
    _logf = open(Path(__file__).with_name("app.log"), "a", encoding="utf-8", errors="replace", buffering=1)
    if sys.stdout is None:
        sys.stdout = _logf
    if sys.stderr is None:
        sys.stderr = _logf

import yaml

import util
import viewer  # reuse the fence parser and feedback writer
import threads as threadmod
import library as libmod
import curiosities as curiomod
import drops as dropsmod
import pending as pendmod

CONF_CLASS = {"confirmed": "good", "reported": "warn", "rumored": "mag"}


def _img_data_uri(asset_url: str) -> str | None:
    mm = re.match(r"/assets/([\d-]+)/(.+)$", asset_url)
    if not mm:
        return None
    f = util.INBOX / mm.group(1) / "assets" / Path(mm.group(2)).name
    if not f.exists():
        return None
    ext = f.suffix.lower().lstrip(".")
    mime = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png", "gif": "gif", "webp": "webp"}.get(ext, "jpeg")
    return f"data:image/{mime};base64," + base64.b64encode(f.read_bytes()).decode("ascii")


def _inline(s: str) -> str:
    s = _html.escape(s, quote=False)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<i>\1</i>", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\(([^)]+)\)\*", r'<span class="cite">(\1)</span>', s)  # author citation *(X)*
    # any stray image renders as a zoomable image, never as raw ![..](..) text
    s = re.sub(r"!\[([^\]]*)\]\((/assets/[^)]+)\)",
               lambda m: f'<img class="zoom" alt="{m.group(1)}" src="{_img_data_uri(m.group(2)) or m.group(2)}">', s)
    s = re.sub(r"(?<!\")(https?://[^\s<)]+)", r'<a class="lnk" href="\1">\1</a>', s)
    return s


def _num(s: str):
    m = re.search(r"-?\d[\d,]*\.?\d*", (s or "").replace(",", ""))
    try:
        return float(m.group()) if m else None
    except ValueError:
        return None


def _md_table(block_lines: list[str]) -> str:
    rows = [[c.strip() for c in re.split(r"\s*\|\s*", ln.strip().strip("|"))] for ln in block_lines if ln.strip()]
    if len(rows) < 2:
        return "<p>" + _inline(" ".join(block_lines)) + "</p>"
    header = rows[0]
    data = [r for r in rows[1:] if not all(re.fullmatch(r":?-{2,}:?", (c or "-")) for c in r)]
    ncol = len(header)
    colmax: dict[int, float] = {}
    for ci in range(ncol):
        vals = [_num(r[ci]) for r in data if ci < len(r) and _num(r[ci]) is not None]
        if vals and len(vals) == len(data) and ci > 0:  # never bar the label column
            colmax[ci] = max((abs(v) for v in vals), default=1) or 1
    th = "".join(f"<th>{_inline(h)}</th>" for h in header)
    trs = ""
    for r in data:
        tds = ""
        for ci in range(ncol):
            cell = r[ci] if ci < len(r) else ""
            if ci in colmax:
                v = _num(cell) or 0
                w = min(abs(v) / colmax[ci] * 100, 100)
                tds += (f'<td class="num"><span class="bar" style="width:{w:.0f}%"></span>'
                        f'<span class="v">{_inline(cell)}</span></td>')
            else:
                tds += f"<td>{_inline(cell)}</td>"
        trs += f"<tr>{tds}</tr>"
    return f'<div class="tbl-wrap"><table class="dtbl"><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table></div>'


def _cap_first(text: str) -> str:
    """Presentable guarantee: if a body starts with a bare lowercase letter, capitalize
    it. Leaves code spans, paths, and markers alone (only touches a plain first letter),
    so old briefs written before the voice rule still read properly."""
    s = (text or "").lstrip()
    if s and s[0].islower():
        i = len(text) - len(s)
        return text[:i] + s[0].upper() + s[1:]
    return text


def _md(text: str) -> str:
    """Block-level markdown for thread turns and item bodies: paragraphs, bullet
    lists, sub-labels, and tables (with inline bars). Nothing renders as raw ## or -."""
    lines = (text or "").split("\n")
    out: list[str] = []
    para: list[str] = []
    lst: list[str] = []

    def flush_p():
        if para:
            out.append("<p>" + _inline(" ".join(para)) + "</p>")
            para.clear()

    def flush_l():
        if lst:
            out.append("<ul>" + "".join(f"<li>{_inline(x)}</li>" for x in lst) + "</ul>")
            lst.clear()

    i = 0
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if "|" in s and s.count("|") >= 2:
            flush_p(); flush_l()
            tb = []
            while i < len(lines) and "|" in lines[i]:
                tb.append(lines[i]); i += 1
            out.append(_md_table(tb)); continue
        lm = re.match(r"^\s*[-*]\s+(.+)", ln)
        if lm:
            flush_p(); lst.append(lm.group(1)); i += 1; continue
        hm = re.match(r"^#{2,4}\s+(.+)", s)
        if hm:
            flush_p(); flush_l(); out.append(f'<div class="mdlabel">{_inline(hm.group(1))}</div>'); i += 1; continue
        if not s:
            flush_p(); flush_l(); i += 1; continue
        para.append(s); i += 1
    flush_p(); flush_l()
    return "".join(out)


def _actbar(bid: str, item_id: str, title: str) -> str:
    t = _html.escape(title, quote=True)
    i = _html.escape(item_id or "", quote=True)
    return (
        f'<div class="actbar" data-bid="{bid}" data-item="{i}" data-title="{t}">'
        '<div class="vrow">'
        '<button class="vb" data-v="useful">useful</button>'
        '<button class="vb warn" data-v="noise">noise</button>'
        '<button class="vb good" data-v="act">act on this</button>'
        '<button class="vb mag" data-v="wrong-mapping">wrong mapping</button>'
        '<button class="vb save" data-save="1">save fact</button>'
        '<button class="vb ask" data-ask="1">ask / connect</button>'
        '</div>'
        '<input class="vcomment" type="text" placeholder="a correction for this item (optional)">'
        '<div class="askbox" data-kind="connection" hidden>'
        '<div class="seg"><button class="on" data-k="connection">a connection I see</button>'
        '<button data-k="question">a question</button></div>'
        '<textarea placeholder="your connection or question, in your words"></textarea>'
        '<button class="primary asksave">Save to threads</button>'
        '</div></div>')


def render_brief_rich(md: str, date: str) -> dict:
    """Parse the model's brief markdown into a designed reading layout: a
    day-at-a-glance bar, a table of contents, and one card per item with a
    confidence stripe, the why-it-matters callout, the three-part frame, a
    zoomable image, and a clickable source. Robust to briefs that do not carry
    every field (older briefs render cleanly too)."""
    rows = viewer.parse_fence(md)
    meta = {r.get("brief_id"): r for r in rows}
    body = re.sub(r"```manara-items\s*\n.*?```", "", md, flags=re.S)

    def section_between(start_pat: str, end_pats: list[str]) -> str:
        m = re.search(start_pat, body)
        if not m:
            return ""
        rest = body[m.end():]
        ends = [e.search(rest).start() for e in map(re.compile, end_pats) if e.search(rest)]
        return rest[:min(ends)] if ends else rest

    # intro: between the H1 title and the ranked section
    intro = ""
    im = re.search(r"^#\s+Manara Brief[^\n]*\n(.*?)(?=\n##\s)", body, re.S | re.M)
    if im:
        intro = im.group(1).strip()

    tldr_md = section_between(r"##\s+TL;?DR", [r"\n##\s"])
    twomin_md = section_between(r"##\s+(?:The\s+)?2[-\s]?minute(?:\s+read|\s+summary)?", [r"\n##\s"])
    items_md = section_between(r"##\s+The items, ranked", [r"\n##\s+Applies to your projects", r"\n##\s+One thing"])
    applies_md = section_between(r"##\s+Applies to your projects", [r"\n##\s+One thing"])
    act_md = section_between(r"##\s+One thing to act on", [r"\n##\s+Curiosit", r"\Z"])
    curio_md = section_between(r"##\s+Curiosit", [r"\Z"])

    # parse items
    items, toc, fb_items = [], [], []
    blocks = re.split(r"\n(?=###\s+B\d+\.)", items_md)
    skim = ""
    for blk in blocks:
        hm = re.match(r"###\s+(B\d+)\.\s*(.+)", blk)
        if not hm:
            sk = re.search(r"\*\*Also today:\*\*(.+)", blk, re.S)
            if sk:
                skim = sk.group(1).strip()
            continue
        bid, title = hm.group(1), hm.group(2).strip()
        row = meta.get(bid, {})
        conf = ""
        cm = re.search(r"\*\*Confidence:\*\*\s*(\w[\w-]*)", blk)
        if cm:
            conf = cm.group(1).lower()
        why = ""
        wm = re.search(r"\*\*Why it matters:\*\*\s*(.+?)(?=\n\n|\n\*\*|\n!\[|\nSource:|\Z)", blk, re.S)
        if wm:
            why = _cap_first(" ".join(wm.group(1).split()))
        parts = []
        for label in ["What changed", "Corroborated", "Why it matters for you", "Still uncertain"]:
            # capture through blank lines (a part may contain a table) up to the next label/source
            pm = re.search(rf"\*\*{re.escape(label)}:\*\*\s*(.+?)(?=\n\*\*[A-Z]|\n!\[|\nSource:|\Z)", blk, re.S)
            if pm:
                parts.append((label, _cap_first(pm.group(1).strip())))
        # fallback body = prose that is not a labeled line, image, or source
        body_txt = ""
        if not parts:
            leftover = blk[hm.end():]
            leftover = re.sub(r"\*\*(Why it matters|Confidence)[^\n]*\n?", "", leftover)
            leftover = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", leftover)
            leftover = re.sub(r"Source:.*", "", leftover)
            leftover = re.sub(r"`m-[\w-]+`", "", leftover)
            body_txt = leftover.strip()
        img = None
        gm = re.search(r"!\[([^\]]*)\]\((/assets/[^)]+)\)", blk)
        if gm:
            uri = _img_data_uri(gm.group(2))
            if uri:
                img = (gm.group(1), uri)
        src = None
        sm = re.search(r"Source:\s*(\S+)", blk)
        if sm:
            src = sm.group(1)
        item_id = row.get("item_id") or ""
        iidm = re.search(r"`(m-[\w-]+)`", blk)
        if iidm:
            item_id = iidm.group(1)
        toc.append({"bid": bid, "title": title, "conf": conf})
        fb_items.append({"brief_id": bid, "item_id": item_id, "title": title})
        items.append({"bid": bid, "title": title, "conf": conf, "why": why, "parts": parts,
                      "body": body_txt, "img": img, "src": src, "item_id": item_id,
                      "section": row.get("section", ""), "corroborated_by": row.get("corroborated_by", [])})

    # day at a glance, from the fence
    sec_counts: dict[str, int] = {}
    for r in rows:
        sec_counts[r.get("section", "?")] = sec_counts.get(r.get("section", "?"), 0) + 1
    conf_counts: dict[str, int] = {}
    for it in items:
        conf_counts[it["conf"] or "untagged"] = conf_counts.get(it["conf"] or "untagged", 0) + 1

    # ---- build HTML ----
    def esc(s):
        return _html.escape(s or "", quote=False)

    parts_html = []
    # glance
    total = len(items)
    sec_bar = "".join(
        f'<span class="gseg gseg-{esc(k)}" style="flex:{v}" title="{esc(k)}: {v}"></span>'
        for k, v in sorted(sec_counts.items(), key=lambda x: -x[1]))
    sec_legend = " ".join(f'<span class="glegend"><i class="gdot gseg-{esc(k)}"></i>{esc(k)} {v}</span>'
                          for k, v in sorted(sec_counts.items(), key=lambda x: -x[1]))
    conf_chips = " ".join(
        f'<span class="cchip conf-{CONF_CLASS.get(k, "cy")}">{v} {esc(k)}</span>'
        for k, v in sorted(conf_counts.items(), key=lambda x: -x[1]) if k != "untagged")
    parts_html.append(
        f'<div class="glance"><div class="gtop"><span class="gnum">{total}</span>'
        f'<span class="glab">items today</span>{conf_chips}</div>'
        f'<div class="gbar">{sec_bar}</div><div class="glegendrow">{sec_legend}</div></div>')

    if tldr_md.strip():
        bullets = re.findall(r"^\s*[-*]\s+(.+)$", tldr_md, re.M)
        inner = ("<ul>" + "".join(f"<li>{_inline(b)}</li>" for b in bullets) + "</ul>") if bullets else f'<div>{_md(tldr_md.strip())}</div>'
        parts_html.append(f'<div class="tldr"><span class="tllabel">TL;DR</span>{inner}</div>')
    if twomin_md.strip():
        parts_html.append(f'<div class="twomin"><span class="tllabel">the 2 minute read</span>'
                          f'<div class="twobody">{_md(twomin_md.strip())}</div></div>')
    if intro:
        parts_html.append(f'<p class="lead">{_inline(intro)}</p>')

    parts_html.append('<h2 class="sec">The items</h2>')
    for it in items:
        cc = CONF_CLASS.get(it["conf"], "cy")
        conf_pill = (f'<span class="cpill conf-{cc}">{esc(it["conf"])}</span>' if it["conf"] else "")
        sectag = f'<span class="sectag">{esc(it["section"])}</span>' if it["section"] else ""
        cb = it.get("corroborated_by") or []
        corrob = f'<span class="corrob">corroborated · {esc(", ".join(cb))}</span>' if len(cb) >= 2 else ""
        title = it["title"]
        upd = ""
        if title.lower().startswith("update:"):
            title, upd = title[7:].strip(), '<span class="updchip">update</span>'
        why = f'<div class="why"><span class="wl">Why it matters</span>{_inline(it["why"])}</div>' if it["why"] else ""
        parts_blocks = ""
        for label, txt in it["parts"]:
            pl = {"What changed": "cy", "Corroborated": "good", "Why it matters for you": "pu", "Still uncertain": "warn"}.get(label, "cy")
            parts_blocks += f'<div class="part"><span class="pl pl-{pl}">{esc(label)}</span><div>{_md(txt)}</div></div>'
        bodyp = f'<div class="ibody">{_md(it["body"])}</div>' if it["body"] else ""
        imgp = ""
        if it["img"]:
            alt, uri = it["img"]
            imgp = (f'<figure class="imgwrap"><img src="{uri}" alt="{esc(alt)}" class="zoom">'
                    f'<figcaption>{esc(alt)}</figcaption></figure>')
        srcp = ""
        if it["src"]:
            srcp = f'<a class="srcchip lnk" href="{esc(it["src"])}">source ↗</a>'
        idp = f'<span class="idchip">{esc(it["item_id"])}</span>' if it["item_id"] else ""
        parts_html.append(
            f'<article class="icard conf-{cc}" id="{it["bid"]}">'
            f'<div class="ihead"><span class="rank">{it["bid"]}</span>{upd}'
            f'<h3 class="ititle">{esc(title)}</h3>{sectag}{conf_pill}{corrob}</div>'
            f'{why}{parts_blocks}{bodyp}{imgp}'
            f'<div class="ifoot">{srcp}{idp}</div>'
            f'{_actbar(it["bid"], it["item_id"], it["title"])}'
            '</article>')

    if applies_md.strip():
        parts_html.append('<h2 class="sec">Applies to your projects</h2>')
        for mline in re.finditer(r"\*\*(B\d+)\s*->\s*([^*]+)\*\*:\s*(.+)", applies_md):
            bid, targets, txt = mline.group(1), mline.group(2).strip(), mline.group(3).strip()
            change = ' <span class="planflag">plan-change</span>' if "plan-change" in txt.lower() else ""
            parts_html.append(
                f'<div class="mapcard"><a class="maplink" href="#{bid}">{bid}</a>'
                f'<span class="arrow">to</span><span class="target">{esc(targets)}</span>{change}'
                f'<div class="maptxt">{_inline(txt)}</div></div>')
        tail = re.search(r"\n([^*\n][^\n]*no connection[^\n]*)$", applies_md.strip())
        if tail:
            parts_html.append(f'<p class="mapnote">{esc(tail.group(1).strip())}</p>')

    if act_md.strip():
        parts_html.append('<div class="actnow"><span class="anlabel">One thing to act on</span>'
                          f'<div>{_inline(act_md.strip())}</div></div>')

    if curio_md.strip():
        parts_html.append('<div class="curiobrief"><span class="anlabel">Curiosities</span>'
                          f'<div>{_md(curio_md.strip())}</div></div>')

    if skim:
        parts_html.append(f'<div class="skim"><span class="anlabel">Also today</span>{_inline(skim)}</div>')

    return {"date": date, "content": "".join(parts_html), "toc": toc, "items": fb_items}

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

QUEUE = util.ROOT / "queue"
LINKS_FILE = QUEUE / "links.txt"
IDEAS_DIR = QUEUE / "ideas"
GO_REQUEST = util.ROOT / "GO-REQUEST.md"
CONFIG_FILE = util.ROOT / "config.yaml"
PY = sys.executable


def _run(args: list[str], timeout: int = 900) -> str:
    try:
        p = subprocess.run([PY, *args], cwd=str(util.ROOT), capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return (p.stdout or "") + (("\n" + p.stderr) if p.returncode else "")
    except subprocess.TimeoutExpired:
        return f"(timed out after {timeout}s)"


class Api:
    def get_logo(self) -> str:
        p = util.ROOT / "assets" / "manara-logo-128.png"
        if not p.exists():
            return ""
        return "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode("ascii")

    # ---- brief ----
    def get_brief(self, date=None) -> dict:
        briefs = sorted(util.BRIEFS.glob("BRIEF-*.md"), reverse=True)
        if not briefs:
            return {"date": None, "content": "", "toc": [], "items": []}
        path = None
        if date:
            p = util.BRIEFS / f"BRIEF-{date}.md"
            if p.exists():
                path = p
        path = path or briefs[0]
        return render_brief_rich(util.read_text(path), path.stem.replace("BRIEF-", ""))

    def get_briefs(self) -> list:
        """Every saved daily brief, newest first, for the Ctrl+K search."""
        out = []
        for p in sorted(util.BRIEFS.glob("BRIEF-*.md"), reverse=True):
            date = p.stem.replace("BRIEF-", "")
            md = util.read_text(p)
            tm = re.search(r"^#\s+Manara Brief,?\s*(.+)$", md, re.M)
            title = tm.group(1).strip() if tm else date
            bm = re.search(r"##\s+TLDR\s*\n-\s*(.+)", md)
            sub = (bm.group(1).strip()[:90] if bm else "")
            out.append({"date": date, "title": title, "sub": sub,
                        "count": len(viewer.parse_fence(md))})
        return out

    def open_url(self, url) -> dict:
        if isinstance(url, str) and re.match(r"https?://", url):
            webbrowser.open(url)
            return {"ok": True}
        return {"ok": False}

    def save_feedback(self, payload: dict) -> dict:
        path = viewer.save_feedback(payload)
        try:
            import harvest
            harvest.process_feedback(verbose=False)
        except Exception:
            pass
        return {"ok": True, "file": path}

    # ---- sources ----
    def _load_sources(self) -> dict:
        return yaml.safe_load(util.read_text(util.ROOT / "sources.yaml")) or {"sources": []}

    def get_sources(self) -> list:
        return self._load_sources().get("sources") or []

    def get_recommendations(self) -> list:
        data = yaml.safe_load(util.read_text(util.ROOT / "recommendations.yaml")) or {}
        recs = data.get("recommendations") or []
        have = {(s.get("url") or "") for s in self.get_sources()}
        assess = self.get_assessments()
        req = util.read_text(util.ROOT / "ASSESS-REQUEST.md")
        for r in recs:
            r["added"] = r.get("url") in have
            r["assessment"] = assess.get(r.get("url"))
            r["assess_queued"] = bool(r.get("url") and r["url"] in req)
        return recs

    def get_assessments(self) -> dict:
        out = {}
        for r in util.load_jsonl(util.DATA / "source-assessments.jsonl"):
            if r.get("url"):
                out[r["url"]] = r  # newest wins
        return out

    def request_assessment(self, name, typ, url) -> dict:
        path = util.ROOT / "ASSESS-REQUEST.md"
        existing = util.read_text(path)
        if not existing:
            existing = ("# Manara source-assessment queue\n\nThe user wants these sources assessed. When they "
                        "say **assess** in Claude Code, run ASSESS.md against each, then clear this file.\n\n")
        if url and url in existing:
            return {"ok": True, "already": True}
        util.write_text(path, existing + f"- {name} | {typ} | {url}\n")
        queued = [l for l in util.read_text(path).splitlines() if l.startswith("- ")]
        pendmod.log("assess", f"{len(queued)} source(s) to score")
        return {"ok": True}

    def add_source(self, name: str, typ: str, url: str, priority: int) -> dict:
        cfg = self._load_sources()
        srcs = cfg.get("sources") or []
        if any((s.get("url") or "").strip() == url.strip() for s in srcs):
            return {"ok": False, "error": "that url is already a source"}
        srcs.append({"name": name.strip() or url, "type": typ, "url": url.strip(),
                     "priority": int(priority) if str(priority).isdigit() else 2})
        cfg["sources"] = srcs
        self._write_sources(cfg)
        # every source the user adds is auto-queued for assessment (credibility, accuracy,
        # relevance, speed); they never have to click "assess" per source.
        queued = not self.get_assessments().get(url.strip())
        if queued:
            self.request_assessment(name.strip() or url, typ, url.strip())
        return {"ok": True, "assess_queued": queued}

    def remove_source(self, url: str) -> dict:
        cfg = self._load_sources()
        cfg["sources"] = [s for s in (cfg.get("sources") or []) if (s.get("url") or "") != url]
        self._write_sources(cfg)
        return {"ok": True}

    def _write_sources(self, cfg: dict) -> None:
        # preserve the header comment, rewrite the sources block
        header = ("# sources.yaml  (Manara watch-list, edited by the app or by hand)\n"
                  "# type: youtube | rss | blog | github | instagram | x | manual\n"
                  "# priority: 1 = must-read, 2 = normal, 3 = skim\n\n")
        body = yaml.safe_dump({"sources": cfg.get("sources") or []},
                              allow_unicode=True, sort_keys=False)
        libs = cfg.get("link_libraries")
        tail = ("\nlink_libraries:\n" + "".join(f"  - {p}\n" for p in libs)) if libs else ""
        util.write_text(util.ROOT / "sources.yaml", header + body + tail)

    # ---- folders ----
    def _load_config(self) -> dict:
        cfg = yaml.safe_load(util.read_text(CONFIG_FILE)) if CONFIG_FILE.exists() else {}
        return cfg or {}

    def get_folders(self) -> list:
        return self._load_config().get("study_folders") or []

    def add_folder(self, path: str) -> dict:
        cfg = self._load_config()
        folders = cfg.get("study_folders") or []
        path = path.strip().strip('"')
        if not path:
            return {"ok": False, "error": "empty path"}
        if not Path(path).exists():
            return {"ok": False, "error": "that folder does not exist on disk"}
        if path in folders:
            return {"ok": False, "error": "already studied"}
        folders.append(path)
        cfg["study_folders"] = folders
        self._write_config(cfg)
        return {"ok": True}

    def remove_folder(self, path: str) -> dict:
        cfg = self._load_config()
        cfg["study_folders"] = [f for f in (cfg.get("study_folders") or []) if f != path]
        self._write_config(cfg)
        return {"ok": True}

    def _write_config(self, cfg: dict) -> None:
        util.write_text(CONFIG_FILE, yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False))

    # ---- add: links and raw ideas ----
    def add_link(self, url: str) -> dict:
        url = url.strip()
        if not re.match(r"https?://", url):
            return {"ok": False, "error": "that does not look like a link (needs http)"}
        existing = util.read_text(LINKS_FILE).splitlines()
        if url not in existing:
            util.write_text(LINKS_FILE, util.read_text(LINKS_FILE).rstrip("\n") + ("\n" if existing else "") + url + "\n")
        # every dropped link also becomes its own deep dive (box brief + implementation)
        did = dropsmod.create(url, kind="link", url=url)
        self.prepare_drops()  # so a bare "Check" also researches it, not only "go"/"research drops"
        return {"ok": True, "drop_id": did}

    def add_idea(self, text: str) -> dict:
        text = text.strip()
        if not text:
            return {"ok": False, "error": "empty idea"}
        name = util.now().strftime("%Y-%m-%d-%H%M%S") + ".md"
        util.write_text(IDEAS_DIR / name, f"# Idea captured {util.now_iso()}\n\n{text}\n")
        # the idea/rumor also becomes its own deep dive, researched across the web
        did = dropsmod.create(text, kind="idea")
        self.prepare_drops()
        return {"ok": True, "file": util.rel_posix(IDEAS_DIR / name), "drop_id": did}

    # ---- deep dives: one dropped link or idea -> one box brief + implementation ----
    def add_drop(self, text: str) -> dict:
        try:
            did = dropsmod.create(text)
            self.prepare_drops()
            return {"ok": True, "id": did}
        except ValueError as ex:
            return {"ok": False, "error": str(ex)}

    def get_drops(self) -> list:
        out = []
        for d in dropsmod.list_drops():
            researched = d.get("status") in ("done", "approved", "denied")
            out.append({
                "id": d["id"], "status": d.get("status"), "kind": d.get("kind"),
                "url": d.get("url", ""), "title": d.get("title") or "",
                "created": d.get("created", ""), "researched": d.get("researched", ""),
                "dropped": d.get("dropped", ""),
                "brief_html": _md(d.get("brief", "")) if researched else "",
                "impl_html": _md(d.get("implementation", "")) if researched else "",
                "sources_html": _md(d.get("sources", "")) if researched else "",
            })
        return out

    def verdict_drop(self, did, decision) -> dict:
        try:
            dropsmod.verdict(did, decision)
            return {"ok": True}
        except (ValueError, FileNotFoundError) as ex:
            return {"ok": False, "error": str(ex)}

    def delete_drop(self, did) -> dict:
        dropsmod.delete(did)
        self.prepare_drops()  # keep the Check queue and DROPS-REQUEST.md in sync
        return {"ok": True}

    def prepare_drops(self) -> dict:
        q = dropsmod.list_drops(["queued"])
        path = util.ROOT / "DROPS-REQUEST.md"
        if not q:  # never leave an orphan request file or a stale Check entry with nothing behind it
            if path.exists():
                path.unlink()
            pendmod.done("drops")
            return {"ok": True, "queued": 0}
        lines = ["# Manara deep-dive queue (Video brief + Implementation)\n",
                 "The user dropped these links and ideas. When they say **research drops** (or during **go**), "
                 "run `DROPS.md`: research each ONE on its own and write back a box brief plus "
                 "how it applies to their projects. Each is separate from the others.\n"]
        for d in q:
            tgt = d.get("url") or (d.get("dropped", "")[:200])
            lines.append(f"- `{d['id']}` | {d.get('kind')} | {tgt}")
        util.write_text(path, "\n".join(lines) + "\n")
        if q:
            pendmod.log("drops", f"{len(q)} deep dive(s) to research")
        return {"ok": True, "queued": len(q)}

    # ---- research more sources (find + assess new sources to follow) ----
    def research_more_sources(self, note: str = "") -> dict:
        have = "\n".join(f"- {s.get('name')} | {s.get('type')} | {s.get('url')}"
                         for s in self.get_sources())
        lines = [f"# Manara request: research more sources ({util.now_iso()})", "",
                 "The user pressed Research more sources. When they say **Check** (or **research sources**) in "
                 "Claude Code, run RESEARCH-SOURCES.md: find new, high-quality sources worth "
                 "following for their projects, assess each one honestly (credibility, accuracy, relevance, "
                 "speed), and add the good ones to recommendations.yaml with their scores so they show in the "
                 "app with no button to press.", "",
                 "## Sources already followed (do not repeat these)", have or "(none)"]
        if note.strip():
            lines += ["", "## The user's note for this run", note.strip()]
        util.write_text(util.ROOT / "RESEARCH-SOURCES-REQUEST.md", "\n".join(lines) + "\n")
        pendmod.log("research_sources", note.strip() or "find new sources worth following")
        return {"ok": True}

    def get_pending(self) -> list:
        return pendmod.open_requests()

    def import_backlog(self, path: str) -> dict:
        try:
            n = dropsmod.import_links(path.strip().strip('"'))
            if n:
                self.prepare_drops()  # imported backlog is now visible to "Check"
            return {"ok": True, "imported": n}
        except FileNotFoundError:
            return {"ok": False, "error": "file not found: " + path}

    # ---- curiosities (standing questions the pipeline hunts across the whole web) ----
    def add_curiosity(self, question, search_terms) -> dict:
        try:
            terms = [t.strip() for t in (search_terms or "").split(",") if t.strip()] \
                if isinstance(search_terms, str) else (search_terms or [])
            cid = curiomod.create(question, terms)
            return {"ok": True, "id": cid}
        except ValueError as ex:
            return {"ok": False, "error": str(ex)}

    def get_curiosities(self) -> list:
        out = []
        for c in curiomod.list_curiosities():
            out.append({
                "id": c["id"], "status": c.get("status"), "question": c.get("question"),
                "search_terms": c.get("search_terms") or [],
                "findings": [{"date": f["date"], "checked": f["checked"], "html": _md(f["text"])}
                             for f in c.get("findings", [])],
            })
        return out

    def close_curiosity(self, cid) -> dict:
        curiomod.set_status(cid, "closed")
        return {"ok": True}

    def get_queue(self) -> dict:
        links = [l for l in util.read_text(LINKS_FILE).splitlines() if l.strip()]
        ideas = []
        if IDEAS_DIR.exists():
            for f in sorted(IDEAS_DIR.glob("*.md")):
                body = util.read_text(f)
                ideas.append({"file": f.name, "text": re.sub(r"^#.*\n+", "", body).strip()[:200]})
        return {"links": links, "ideas": ideas}

    # ---- threads (the user's own connections and questions) ----
    def ask_thread(self, item_id, brief_date, kind, text) -> dict:
        text = (text or "").strip()
        if not text:
            return {"ok": False, "error": "empty"}
        if kind not in ("connection", "question"):
            kind = "question"
        tid = threadmod.create_thread(item_id or None, brief_date or None, kind, text)
        return {"ok": True, "id": tid}

    def get_threads(self) -> list:
        out = []
        for t in threadmod.list_threads():
            fields = [{"k": m.group(1).strip(), "v": m.group(2).strip()}
                      for m in re.finditer(r"^- ([^:]+):\s*(.+)$", t.get("source_block", ""), re.M)]
            turns = []
            for tn in t.get("turns", []):
                txt, verdict = tn["text"], None
                vm = re.match(r"verdict:\s*([\w-]+)\s*", txt)
                if vm and tn["author"] == "model":
                    verdict, txt = vm.group(1), txt[vm.end():].lstrip()
                turns.append({"author": tn["author"],
                              "who": "You" if tn["author"] == "user" else (tn.get("model") or "model"),
                              "ts": tn["ts"], "verdict": verdict, "html": _md(txt)})
            out.append({"id": t["id"], "status": t.get("status"), "kind": t.get("kind"),
                        "item_id": t.get("item_id"), "brief_date": t.get("brief_date"),
                        "fields": fields, "turns": turns})
        return out

    def reply_thread(self, thread_id, text) -> dict:
        text = (text or "").strip()
        if not text:
            return {"ok": False, "error": "empty"}
        threadmod.add_user_reply(thread_id, text)
        return {"ok": True}

    def prepare_followup(self) -> dict:
        open_threads = threadmod.list_threads(["open", "continued"])
        fpath = util.ROOT / "FOLLOWUP-REQUEST.md"
        if not open_threads:  # nothing to answer: do not arm the trigger with an orphan file
            if fpath.exists():
                fpath.unlink()
            return {"ok": True, "count": 0}
        lines = [f"# Manara follow-up request ({util.now_iso()})", "",
                 "The user wants their open threads answered. When they say follow up in Claude Code, "
                 "run FOLLOWUP.md against these threads.", "",
                 f"## {len(open_threads)} thread(s) waiting"]
        for t in open_threads:
            first = (t["turns"][0]["text"][:100] if t.get("turns") else "").replace("\n", " ")
            lines.append(f"- `{t['id']}` [{t.get('status')}] {t.get('kind')} on "
                         f"{t.get('item_id') or 'whole brief'}: {first}")
        util.write_text(fpath, "\n".join(lines) + "\n")
        pendmod.log("followup", f"{len(open_threads)} thread(s) waiting")
        return {"ok": True, "count": len(open_threads)}

    # ---- library (saved facts, dual-axis) ----
    def get_taxonomy(self) -> dict:
        return libmod.taxonomy()

    def save_fact(self, text, projects, topics, source_item_id=None, brief_date=None, note="") -> dict:
        try:
            fid = libmod.add_fact(text, projects or [], topics or [],
                                  source_item_id=source_item_id or None,
                                  brief_date=brief_date or None, note=note or "")
            return {"ok": True, "id": fid}
        except ValueError as ex:
            return {"ok": False, "error": str(ex)}

    def get_library(self) -> dict:
        return {"facts": libmod.list_facts(), "taxonomy": libmod.taxonomy()}

    def delete_fact(self, fid) -> dict:
        libmod.delete_fact(fid)
        return {"ok": True}

    # ---- fetch now (free preview, no AI) ----
    def fetch_now(self) -> dict:
        out = _run(["fetch.py"])
        if LINKS_FILE.exists() and util.read_text(LINKS_FILE).strip():
            out += "\n" + _run(["addlink.py", "--from", str(LINKS_FILE)])
        tail = "\n".join(out.strip().splitlines()[-12:])
        return {"ok": True, "log": tail}

    # ---- prepare go (writes the request Claude Code acts on) ----
    def prepare_go(self, note: str = "") -> dict:
        q = self.get_queue()
        folders = self.get_folders()
        lines = [f"# Manara go-request ({util.now_iso()})", "",
                 "The user pressed Prepare go in the app. When they say go in Claude Code, "
                 "run GO.md against this request.", "",
                 "## What the user wants this run", "- Fetch today's items from all sources in sources.yaml.",
                 f"- Also fetch the {len(q['links'])} queued link(s) in queue\\links.txt.",
                 f"- Consider the {len(q['ideas'])} raw idea(s) in queue\\ideas\\ as steering for ranking.",
                 "- Apply any corrections/feedback saved since the last brief (lessons.md already holds them).",
                 f"- Study these folders for the applies-to-your-projects section: {', '.join(folders)}.",
                 ]
        drops_queued = len(dropsmod.list_drops(["queued"]))
        if drops_queued:
            self.prepare_drops()
            lines.append(f"- Research the {drops_queued} queued deep dive(s): run DROPS.md "
                         "against DROPS-REQUEST.md (one box brief + implementation per drop).")
        if note.strip():
            lines += ["", "## The user's note for this run", note.strip()]
        util.write_text(GO_REQUEST, "\n".join(lines) + "\n")
        pendmod.log("go", f"{len(q['links'])} link(s), {len(q['ideas'])} idea(s)"
                    + (f", {drops_queued} deep dive(s)" if drops_queued else ""))
        return {"ok": True, "path": str(GO_REQUEST), "phrase": "go",
                "queued_links": len(q["links"]), "ideas": len(q["ideas"]),
                "drops_queued": drops_queued}

    def get_paths(self) -> dict:
        return {
            "sources": str(util.ROOT / "sources.yaml"),
            "config (folders + cookies)": str(CONFIG_FILE),
            "queued links": str(LINKS_FILE),
            "all links ever (never deleted)": str(util.ROOT / "LINKS.md"),
            "raw ideas": str(IDEAS_DIR),
            "go-request": str(GO_REQUEST),
            "latest brief": str(max(util.BRIEFS.glob("BRIEF-*.md"), default="(none yet)", key=lambda p: str(p))),
            "briefs + feedback": str(util.BRIEFS),
            "data (corpus)": str(util.DATA),
            "project map": str(util.DATA / "project-map.md"),
        }

    def get_status(self) -> dict:
        q = self.get_queue()
        briefs = sorted(util.BRIEFS.glob("BRIEF-*.md"), reverse=True)
        open_threads = len(threadmod.list_threads(["open", "continued"]))
        all_drops = dropsmod.list_drops()
        drops_queued = sum(1 for d in all_drops if d.get("status") == "queued")
        pend = pendmod.open_requests()
        return {"version": APP_VERSION,
                "pending": len(pend),
                "pending_kinds": [p["kind"] for p in pend],
                "sources": len(self.get_sources()), "links": len(q["links"]),
                "ideas": len(q["ideas"]), "folders": len(self.get_folders()),
                "threads_open": open_threads, "threads_total": len(threadmod.list_threads()),
                "library": len(libmod.list_facts()),
                "curiosities": len(curiomod.list_curiosities(["open", "answered"])),
                "drops": len(all_drops), "drops_queued": drops_queued,
                "last_brief": briefs[0].stem.replace("BRIEF-", "") if briefs else None,
                "go_pending": GO_REQUEST.exists(),
                "drops_pending": (util.ROOT / "DROPS-REQUEST.md").exists(),
                "followup_pending": (util.ROOT / "FOLLOWUP-REQUEST.md").exists()}

    def open_path(self, path: str) -> dict:
        try:
            import os
            os.startfile(path)  # noqa: reveal in Explorer / default app
            return {"ok": True}
        except Exception as ex:
            return {"ok": False, "error": str(ex)}


APP_VERSION = "7.0"  # wave history in CHANGELOG.md; bump on each feature wave
WINDOW_TITLE = "Manara — the lighthouse"


def _autocommit_loop() -> None:
    """Everything the app writes already lands on disk; this also commits it to git every
    ~25s so the corpus is versioned and backed up without you ever running git by hand."""
    import time
    while True:
        time.sleep(25)
        try:
            st = subprocess.run(["git", "status", "--porcelain"], cwd=str(util.ROOT),
                                capture_output=True, text=True, timeout=20)
            if st.returncode == 0 and st.stdout.strip():
                subprocess.run(["git", "add", "-A"], cwd=str(util.ROOT), capture_output=True, timeout=30)
                subprocess.run(["git", "commit", "-m", "manara: auto-save"], cwd=str(util.ROOT),
                               capture_output=True, timeout=30)
        except Exception:
            pass


def _set_window_icon() -> None:
    """Give the window and taskbar the lighthouse icon (the default is python's)."""
    import time
    import ctypes
    ico = str(util.ROOT / "assets" / "manara.ico")
    if not Path(ico).exists():
        return
    u = ctypes.windll.user32
    WM_SETICON, ICON_SMALL, ICON_BIG, IMAGE_ICON, LR_LOADFROMFILE = 0x80, 0, 1, 1, 0x10
    for _ in range(30):  # wait for the window to exist, then stamp the icon
        time.sleep(0.4)
        hwnd = u.FindWindowW(None, WINDOW_TITLE)
        if hwnd:
            for size, which in ((16, ICON_SMALL), (32, ICON_BIG)):
                h = u.LoadImageW(0, ico, IMAGE_ICON, size, size, LR_LOADFROMFILE)
                if h:
                    u.SendMessageW(hwnd, WM_SETICON, which, h)
            return


def main() -> int:
    import webview
    try:  # if Manara is already open, focus it instead of opening a duplicate window
        import ctypes
        hwnd = ctypes.windll.user32.FindWindowW(None, WINDOW_TITLE)
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            ctypes.windll.user32.SetForegroundWindow(hwnd)
            return 0
    except Exception:
        pass
    try:  # so the taskbar uses our window icon, not python's, and groups as its own app
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Manara.App")
    except Exception:
        pass
    QUEUE.mkdir(exist_ok=True)
    IDEAS_DIR.mkdir(parents=True, exist_ok=True)
    html = util.read_text(util.ROOT / "app.html")
    api = Api()
    webview.create_window(WINDOW_TITLE, html=html, js_api=api,
                          width=1180, height=820, min_size=(940, 640),
                          maximized=True, background_color="#0A0E1A")
    threading.Thread(target=_set_window_icon, daemon=True).start()
    threading.Thread(target=_autocommit_loop, daemon=True).start()
    webview.start()
    return 0


if __name__ == "__main__":
    sys.exit(main())
