"""Deep dives ("Video brief + Implementation"): when you drop a single link or a
raw idea/rumor, Manara researches THAT ONE THING on its own and produces a small
self-contained box brief plus an honest "how it applies to your projects" section.

This is different from the daily brief (which ranks the day's flood) and from a
curiosity (a standing question hunted forever). A drop is one link or one idea,
turned into one usable card, separate from all the others. It is the answer to a
pile of saved links that never got used: each one becomes its own brief.

Files as record: one Markdown file per drop in the drops folder, plus a
data/drops.jsonl index. No LLM here. The research happens in DROPS.md (Claude Code,
which has web + vision) and writes the result back through save_result().
"""
from __future__ import annotations

import argparse
import json
import re
import sys

import yaml

import linklog
import util

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stdin, "reconfigure"):
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")

DROPS = util.ROOT / "drops"
INDEX = util.DATA / "drops.jsonl"

FRONT_RE = re.compile(r"^---\n(.*?)\n---\n(.*)$", re.S)
URL_RE = re.compile(r"https?://\S+")


def looks_like_link(text: str) -> bool:
    return bool(URL_RE.match((text or "").strip()))


def create(text: str, kind: str | None = None, url: str = "") -> str:
    """Queue one drop. kind is auto-detected (link vs idea) if not given."""
    text = (text or "").strip()
    if not text:
        raise ValueError("empty drop")
    if kind is None:
        kind = "link" if looks_like_link(text) else "idea"
    if kind == "link" and not url:
        m = URL_RE.search(text)
        url = m.group(0) if m else text
    DROPS.mkdir(exist_ok=True)
    label = url if kind == "link" else text
    did = f"d-{util.now().strftime('%Y%m%d-%H%M%S')}-{util.slugify(label)[:36]}"
    front = {"id": did, "created": util.now_iso(), "status": "queued",
             "kind": kind, "url": url, "title": "",
             "tags": util.tier_tags(text), "pii": util.is_sensitive(text)}
    fm = yaml.safe_dump(front, allow_unicode=True, sort_keys=False).strip()
    heading = "Link" if kind == "link" else "Idea / rumor"
    body = (f"---\n{fm}\n---\n\n## What you dropped ({heading})\n{text}\n\n"
            "## Brief\n_Queued. The research step reads or searches this and writes a dense box brief here._\n\n"
            "## Applies to your projects\n_Queued. How this could help your projects, honestly, or that it does not._\n\n"
            "## Sources\n_Queued._\n")
    util.write_text(DROPS / f"{did}.md", body)
    util.append_jsonl(INDEX, {"id": util.short_id("dr", did), "ts": util.now_iso(),
                              "event": "dropped", "drop_id": did, "kind": kind, "url": url,
                              "tags": util.tier_tags(text), "pii": util.is_sensitive(text)})
    if kind == "link" and url:
        # The rule: a pasted link is never lost. The permanent ledger keeps it
        # even if the queue is cleared or this drop card is later deleted.
        linklog.record(url, "drop")
    return did


def _path(did: str):
    return DROPS / f"{did}.md"


def _section(body: str, name: str) -> str:
    m = re.search(rf"##\s*{re.escape(name)}\s*\n(.*?)(?=\n##\s|\Z)", body, re.S)
    return m.group(1).strip() if m else ""


def parse(path) -> dict | None:
    text = util.read_text(path)
    m = FRONT_RE.match(text)
    if not m:
        return None
    front = yaml.safe_load(m.group(1)) or {}
    body = m.group(2)
    front["dropped"] = _section(body, "What you dropped (Link)") or _section(body, "What you dropped (Idea / rumor)")
    front["brief"] = _section(body, "Brief")
    front["implementation"] = _section(body, "Applies to your projects")
    front["sources"] = _section(body, "Sources")
    front["path"] = str(path)
    return front


def list_drops(statuses=None) -> list[dict]:
    if not DROPS.exists():
        return []
    out = []
    for p in sorted(DROPS.glob("d-*.md"), reverse=True):
        d = parse(p)
        if d and (statuses is None or d.get("status") in statuses):
            out.append(d)
    return out


def save_result(did: str, title: str, brief_md: str, implementation_md: str,
                sources=None, status: str = "done") -> None:
    """Write the researched box brief back into the drop and mark it done."""
    p = _path(did)
    if not p.exists():
        raise FileNotFoundError(did)
    text = util.read_text(p)
    mm = FRONT_RE.match(text)
    front = yaml.safe_load(mm.group(1)) or {}
    front["title"] = (title or "").strip() or front.get("title") or ""
    front["status"] = status
    front["researched"] = util.now_iso()
    dropped = _section(mm.group(2), "What you dropped (Link)") or _section(mm.group(2), "What you dropped (Idea / rumor)")
    heading = "Link" if front.get("kind") == "link" else "Idea / rumor"
    srcs = sources or []
    src_block = "\n".join(f"- {s}" for s in srcs) if srcs else "_none recorded_"
    fm = yaml.safe_dump(front, allow_unicode=True, sort_keys=False).strip()
    body = (f"---\n{fm}\n---\n\n## What you dropped ({heading})\n{dropped}\n\n"
            f"## Brief\n{brief_md.strip()}\n\n"
            f"## Applies to your projects\n{implementation_md.strip()}\n\n"
            f"## Sources\n{src_block}\n")
    util.write_text(p, body)
    util.append_jsonl(INDEX, {"id": util.short_id("dr", did + "r"), "ts": util.now_iso(),
                              "event": "researched", "drop_id": did, "kind": front.get("kind"),
                              "url": front.get("url", ""), "tags": front.get("tags") or ["open"],
                              "pii": bool(front.get("pii"))})
    if front.get("kind") == "link" and front.get("url"):
        linklog.record(front["url"], "drop", title=front.get("title", ""))


def verdict(did: str, decision: str) -> None:
    """Your review of a researched deep dive: approved stays visible in the app,
    denied is hidden there (the card file and the link's LINKS.md entry both stay,
    nothing is deleted). Verdicts are logged; they are your own words, so they
    make good training data if you ever teach a model your taste."""
    if decision not in ("approved", "denied"):
        raise ValueError("verdict must be approved or denied")
    set_status(did, decision)
    d = parse(_path(did)) or {}
    util.append_jsonl(INDEX, {"id": util.short_id("dr", did + decision), "ts": util.now_iso(),
                              "event": decision, "drop_id": did, "kind": d.get("kind"),
                              "url": d.get("url", ""), "tags": d.get("tags") or ["open"],
                              "pii": bool(d.get("pii"))})


def set_status(did: str, status: str) -> None:
    p = _path(did)
    text = util.read_text(p)
    m = FRONT_RE.match(text)
    if not m:
        return
    front = yaml.safe_load(m.group(1)) or {}
    front["status"] = status
    fm = yaml.safe_dump(front, allow_unicode=True, sort_keys=False).strip()
    util.write_text(p, f"---\n{fm}\n---\n{m.group(2)}")


def delete(did: str) -> None:
    p = _path(did)
    if p.exists():
        p.unlink()


def import_links(path_str: str) -> int:
    """Turn a backlog file (one URL or idea per line) into queued drops. Skips
    blanks, comments, and anything already queued so re-running is safe."""
    from pathlib import Path
    src = Path(path_str)
    if not src.exists():
        raise FileNotFoundError(path_str)
    have = {d.get("url") for d in list_drops() if d.get("url")}
    have_ideas = {d.get("dropped", "").strip() for d in list_drops() if d.get("kind") == "idea"}
    n = 0
    for raw in util.read_text(src).splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = URL_RE.search(line)
        url = m.group(0).rstrip(").,]") if m else ""
        if url and url in have:
            continue
        if not url and line in have_ideas:
            continue
        # a line carrying a url is a LINK drop even when the url sits mid-line
        # (bulleted "- https://..." backlogs are the normal case)
        create(line, kind="link" if url else "idea", url=url)
        have.add(url) if url else have_ideas.add(line)
        n += 1
    return n


def main() -> int:
    ap = argparse.ArgumentParser(description="Manara deep dives / drops (no LLM)")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("list")
    sub.add_parser("queued")
    ap_c = sub.add_parser("create", help="queue a drop; text is the arg")
    ap_c.add_argument("text")
    ap_s = sub.add_parser("save", help="write research back; reads a JSON blob on stdin")
    ap_s.add_argument("drop_id")
    ap_d = sub.add_parser("delete")
    ap_d.add_argument("drop_id")
    ap_i = sub.add_parser("import", help="import a backlog file of links/ideas into queued drops")
    ap_i.add_argument("file")
    args = ap.parse_args()

    if args.cmd == "list":
        for d in list_drops():
            print(f"{d['id']} [{d['status']}] ({d['kind']}) {d.get('title') or d.get('url') or d.get('dropped','')[:70]}")
    elif args.cmd == "queued":
        q = list_drops(["queued"])
        for d in q:
            tgt = d.get("url") or d.get("dropped", "")[:100]
            print(f"{d['id']} | {d['kind']} | {tgt}")
        print(f"\n{len(q)} queued drop(s).")
    elif args.cmd == "create":
        did = create(args.text)
        print(f"[drop] queued {did}")
    elif args.cmd == "save":
        blob = json.loads(sys.stdin.read() or "{}")
        save_result(args.drop_id, blob.get("title", ""), blob.get("brief", ""),
                    blob.get("implementation", ""), blob.get("sources") or [],
                    status=blob.get("status", "done"))
        print(f"[drop] saved research to {args.drop_id}")
    elif args.cmd == "delete":
        delete(args.drop_id)
        print(f"[drop] deleted {args.drop_id}")
    elif args.cmd == "import":
        n = import_links(args.file)
        print(f"[drop] imported {n} new drop(s) from {args.file}")
    else:
        ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
