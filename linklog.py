"""The permanent link ledger. The rule: a link, once pasted, is NEVER deleted.

Queues get cleared after a fetch, deep-dive cards can be deleted from the app,
but every link that ever entered Manara stays recorded here forever, with its
first-seen date, where it came from, and (when a deep dive ran) its title.

Files as record: data/links-ledger.jsonl is the append-only log (this module
never removes a line from it, there is deliberately no delete function), and
LINKS.md is the generated human view. Backlog files you import from and the
link_libraries in sources.yaml are read-only sources; nothing in Manara writes
to them. No LLM here.
"""
from __future__ import annotations

import json
import re
import sys

import util

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

LEDGER = util.DATA / "links-ledger.jsonl"
LINKS_MD = util.ROOT / "LINKS.md"

URL_RE = re.compile(r"https?://\S+")


def record(url: str, origin: str, title: str = "") -> bool:
    """Append a link to the permanent ledger (no-op if that url is already there
    and this adds nothing new). origin says where it entered: pasted | drop |
    import | queue-fetch | seed."""
    url = (url or "").strip()
    if not URL_RE.match(url):
        return False
    rows = util.load_jsonl(LEDGER)
    known = {r.get("url"): r for r in rows}
    if url in known:
        # never a second row for the same url unless we can enrich it with a title
        if title and not known[url].get("title"):
            util.append_jsonl(LEDGER, {"ts": util.now_iso(), "date": util.today(),
                                       "url": url, "origin": origin, "title": title.strip(),
                                       "event": "title"})
            rebuild()
            return True
        return False
    util.append_jsonl(LEDGER, {"ts": util.now_iso(), "date": util.today(), "url": url,
                               "origin": origin, "title": title.strip(), "event": "seen"})
    rebuild()
    return True


def links() -> list[dict]:
    """One entry per unique url, first-seen date kept, newest title wins."""
    out: dict[str, dict] = {}
    for r in util.load_jsonl(LEDGER):
        u = r.get("url")
        if not u:
            continue
        if u not in out:
            out[u] = {"url": u, "date": r.get("date", ""), "origin": r.get("origin", ""),
                      "title": r.get("title", "")}
        elif r.get("title"):
            out[u]["title"] = r["title"]
    return list(out.values())


def rebuild() -> None:
    rows = links()
    by_date: dict[str, list[dict]] = {}
    for r in rows:
        by_date.setdefault(r["date"] or "(undated)", []).append(r)
    lines = ["# Manara links, the permanent record", "",
             "*Every link that ever entered Manara, kept forever. Queues get cleared after a fetch and "
             "deep-dive cards can be deleted in the app, but this file only ever grows. Written by "
             "linklog.py; the record of truth is data\\links-ledger.jsonl.*", "",
             f"Total links: {len(rows)}", ""]
    for d in sorted(by_date, reverse=True):
        lines.append(f"## {d}")
        for r in by_date[d]:
            t = f" — {r['title']}" if r["title"] else ""
            lines.append(f"- {r['url']}{t}  `({r['origin']})`")
        lines.append("")
    util.write_text(LINKS_MD, "\n".join(lines))


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Manara permanent link ledger (append-only, no LLM)")
    sub = ap.add_subparsers(dest="cmd")
    ap_r = sub.add_parser("record")
    ap_r.add_argument("url")
    ap_r.add_argument("--origin", default="pasted")
    ap_r.add_argument("--title", default="")
    sub.add_parser("list")
    sub.add_parser("rebuild")
    args = ap.parse_args()
    if args.cmd == "record":
        added = record(args.url, args.origin, args.title)
        print(f"[links] {'recorded' if added else 'already known'}: {args.url}")
    elif args.cmd == "list":
        for r in links():
            print(f"{r['date']}  {r['url']}  {r['title']}")
        print(f"\n{len(links())} link(s), permanent.")
    elif args.cmd == "rebuild":
        rebuild()
        print(f"[links] rewrote {util.rel_posix(LINKS_MD)}")
    else:
        ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
