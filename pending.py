"""The unified "Check" queue. Every button in the app that asks a future Claude to
do something (prepare go, follow up, research drops, assess sources, research more
sources) logs it here, so nothing an app action asked for is ever lost. In Claude
Code you say one word, "Check", and CHECK.md performs every open request, whether
it is the same day or any later day. The individual trigger words still work for
doing just one.

Files as record: data/requests.jsonl is the append-only log (one event per line);
PENDING.md is the human-readable view you and Claude both read. No LLM here.

Named pending.py (NOT requests.py) on purpose: a module called requests here would
shadow the real `requests` HTTP library that fetch.py imports.
"""
from __future__ import annotations

import argparse
import sys

import util

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

LEDGER = util.DATA / "requests.jsonl"
PENDING_MD = util.ROOT / "PENDING.md"

# kind -> (request file that holds the detail, routine that performs it, plain label)
KINDS: dict[str, tuple[str, str, str]] = {
    "go":               ("GO-REQUEST.md",               "GO.md",               "Build today's brief"),
    "drops":            ("DROPS-REQUEST.md",            "DROPS.md",            "Deep dive each dropped link and idea"),
    "followup":         ("FOLLOWUP-REQUEST.md",         "FOLLOWUP.md",         "Answer your open threads"),
    "assess":           ("ASSESS-REQUEST.md",           "ASSESS.md",           "Score queued sources on credibility, accuracy, relevance, speed"),
    "research_sources": ("RESEARCH-SOURCES-REQUEST.md", "RESEARCH-SOURCES.md", "Find and assess new sources worth following"),
}
# a sensible order for Check to work through
ORDER = ["research_sources", "assess", "drops", "go", "followup"]


def log(kind: str, summary: str = "") -> None:
    if kind not in KINDS:
        raise ValueError(f"unknown request kind: {kind}")
    util.append_jsonl(LEDGER, {"ts": util.now_iso(), "date": util.today(),
                               "kind": kind, "event": "open", "summary": summary.strip()})
    rebuild()


def done(kind: str) -> None:
    util.append_jsonl(LEDGER, {"ts": util.now_iso(), "date": util.today(),
                               "kind": kind, "event": "done", "summary": ""})
    rebuild()


def _state() -> dict[str, dict]:
    """Latest event per kind wins."""
    latest: dict[str, dict] = {}
    for r in util.load_jsonl(LEDGER):
        k = r.get("kind")
        if k in KINDS:
            latest[k] = r
    return latest


def open_requests() -> list[dict]:
    st = _state()
    out = []
    for kind in ORDER:
        r = st.get(kind)
        if r and r.get("event") == "open":
            ref, routine, label = KINDS[kind]
            out.append({"kind": kind, "summary": r.get("summary", ""), "since": r.get("date", ""),
                        "ref": ref, "routine": routine, "label": label,
                        "ref_exists": (util.ROOT / ref).exists()})
    return out


def rebuild() -> None:
    opens = open_requests()
    lines = ["# Manara, pending for \"Check\"", ""]
    if not opens:
        lines += ["Nothing is waiting right now. When you queue something in the app "
                  "(prepare go, follow up, research drops, research more sources), it lands here.", ""]
    else:
        lines += ["These are the actions you queued in the app. In Claude Code, say **Check** and I will do "
                  "every one of them below, in order. It does not matter if you queued them today or days ago, "
                  "nothing here is lost. To do just one, say its own word (go, follow up, research drops, assess, "
                  "research sources).", "",
                  "## Open now", ""]
        for o in opens:
            det = o["ref"] if o["ref_exists"] else f"{o['ref']} (missing, regenerate from the app)"
            summ = f" {o['summary']}" if o["summary"] else ""
            lines.append(f"- [ ] **{o['kind']}** (queued {o['since']}) — {o['label']}.{summ}  "
                         f"Details in `{det}`; run `{o['routine']}`.")
        lines += ["", "## How Check works", "",
                  "1. Read this file and `data/requests.jsonl`.",
                  "2. Do each open item above via its routine, top to bottom.",
                  "3. After each, mark it done with `python pending.py done <kind>` and archive its request file.",
                  "4. Report what you did in plain lines.", ""]
    util.write_text(PENDING_MD, "\n".join(lines))


def main() -> int:
    ap = argparse.ArgumentParser(description="Manara unified Check queue (no LLM)")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("open", help="list open requests")
    ap_l = sub.add_parser("log", help="queue a request")
    ap_l.add_argument("kind", choices=list(KINDS))
    ap_l.add_argument("--summary", default="")
    ap_d = sub.add_parser("done", help="mark a kind done")
    ap_d.add_argument("kind", choices=list(KINDS))
    sub.add_parser("rebuild", help="rewrite PENDING.md from the ledger")
    args = ap.parse_args()

    if args.cmd == "open":
        opens = open_requests()
        if not opens:
            print("nothing pending")
        for o in opens:
            print(f"{o['kind']:16} queued {o['since']}  -> {o['routine']}  ({o['ref']}"
                  f"{'' if o['ref_exists'] else ', MISSING'})  {o['summary']}")
        print(f"\n{len(opens)} open request(s).")
    elif args.cmd == "log":
        log(args.kind, args.summary)
        print(f"[pending] logged {args.kind}")
    elif args.cmd == "done":
        done(args.kind)
        print(f"[pending] {args.kind} marked done")
    elif args.cmd == "rebuild":
        rebuild()
        print(f"[pending] rewrote {util.rel_posix(PENDING_MD)}")
    else:
        ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
