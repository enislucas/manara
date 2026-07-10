"""Curiosities: standing questions you want answered over time. Unlike a source
(a place to pull from) or a thread (a reaction to one brief item), a curiosity is
an open question the pipeline actively HUNTS across the whole internet on every
"go", not just your source list. Findings accrete with dates and links until you
close it.

Files as record: one Markdown file per curiosity in the curiosities folder, plus a
data/curiosities.jsonl index. No LLM here; the web search happens in GO.md and
writes findings back through add_finding().
"""
from __future__ import annotations

import argparse
import re
import sys

import yaml

import util

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stdin, "reconfigure"):
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")

CURIO = util.ROOT / "curiosities"
INDEX = util.DATA / "curiosities.jsonl"

FRONT_RE = re.compile(r"^---\n(.*?)\n---\n(.*)$", re.S)


def create(question: str, search_terms=None) -> str:
    question = (question or "").strip()
    if not question:
        raise ValueError("empty question")
    CURIO.mkdir(exist_ok=True)
    cid = f"c-{util.now().strftime('%Y%m%d-%H%M%S')}-{util.slugify(question)[:36]}"
    front = {"id": cid, "created": util.now_iso(), "status": "open",
             "search_terms": search_terms or [], "tags": util.tier_tags(question)}
    fm = yaml.safe_dump(front, allow_unicode=True, sort_keys=False).strip()
    body = (f"---\n{fm}\n---\n\n## Question\n{question}\n\n## Findings\n"
            "_The pipeline searches the open internet for this on every go and logs what it finds below._\n")
    util.write_text(CURIO / f"{cid}.md", body)
    util.append_jsonl(INDEX, {"id": util.short_id("cu", cid), "ts": util.now_iso(),
                              "event": "asked", "curiosity_id": cid,
                              "tags": util.tier_tags(question), "pii": util.is_sensitive(question)})
    return cid


def _path(cid: str):
    return CURIO / f"{cid}.md"


def parse(path) -> dict | None:
    text = util.read_text(path)
    m = FRONT_RE.match(text)
    if not m:
        return None
    front = yaml.safe_load(m.group(1)) or {}
    body = m.group(2)
    qm = re.search(r"##\s*Question\s*\n(.+?)(?=\n##|\Z)", body, re.S)
    front["question"] = qm.group(1).strip() if qm else ""
    findings = []
    for fm2 in re.finditer(r"^### (.+?) \((.+?)\)\n(.*?)(?=\n### |\Z)", body, re.S | re.M):
        findings.append({"date": fm2.group(1).strip(), "checked": fm2.group(2).strip(),
                         "text": fm2.group(3).strip()})
    front["findings"] = findings
    front["path"] = str(path)
    return front


def list_curiosities(statuses=None) -> list[dict]:
    if not CURIO.exists():
        return []
    out = []
    for p in sorted(CURIO.glob("c-*.md"), reverse=True):
        c = parse(p)
        if c and (statuses is None or c.get("status") in statuses):
            out.append(c)
    return out


def add_finding(cid: str, text: str, status: str | None = None) -> None:
    p = _path(cid)
    if not p.exists():
        raise FileNotFoundError(cid)
    stamp = util.now().strftime("%Y-%m-%d %H:%M")
    block = f"\n### {util.today()} ({stamp})\n{text.strip()}\n"
    util.write_text(p, util.read_text(p).rstrip("\n") + "\n" + block)
    if status:
        set_status(cid, status)
    util.append_jsonl(INDEX, {"id": util.short_id("cu", cid + "f"), "ts": util.now_iso(),
                              "event": "finding", "curiosity_id": cid, "tags": ["open"], "pii": False})


def set_status(cid: str, status: str) -> None:
    p = _path(cid)
    text = util.read_text(p)
    m = FRONT_RE.match(text)
    if not m:
        return
    front = yaml.safe_load(m.group(1)) or {}
    front["status"] = status
    fm = yaml.safe_dump(front, allow_unicode=True, sort_keys=False).strip()
    util.write_text(p, f"---\n{fm}\n---\n{m.group(2)}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Manara curiosities (no LLM)")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("list")
    ap_f = sub.add_parser("finding", help="append a finding; reads text from stdin")
    ap_f.add_argument("curiosity_id")
    ap_f.add_argument("--status", default=None, choices=[None, "open", "answered", "closed"])
    ap_c = sub.add_parser("close")
    ap_c.add_argument("curiosity_id")
    args = ap.parse_args()
    if args.cmd == "list":
        for c in list_curiosities(["open", "answered"]):
            print(f"{c['id']} [{c['status']}] {c['question'][:80]}"
                  f"  (terms: {', '.join(c.get('search_terms') or []) or 'none'})")
    elif args.cmd == "finding":
        text = sys.stdin.read().strip()
        if not text:
            print("no finding text on stdin")
            return 1
        add_finding(args.curiosity_id, text, status=args.status)
        print(f"[curiosity] finding added to {args.curiosity_id}")
    elif args.cmd == "close":
        set_status(args.curiosity_id, "closed")
        print(f"[curiosity] closed {args.curiosity_id}")
    else:
        ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
