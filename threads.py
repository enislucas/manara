"""Threads: your own connections and questions about brief items, saved as
Markdown files that grow into a back-and-forth. You ask in the app; a model
answers when you say "follow up" in Claude Code; you can reply from the app;
each thread persists across as many sessions as you want.

Design points that serve honesty and training-data quality:
- Block-level authorship: every turn carries an author marker in an HTML
  comment, so threadexport.py can export your words ONLY, never the model's
  (ToS rule: your words may train a model, the model's words may not).
- The trigger item is FROZEN into the thread, so a follow-up months later still
  stands on the original numbers after briefs regenerate and links rot.
- The follow-up carries an honesty verdict (holds-up|partial|does-not-hold), so
  it does not just flatter the original idea.

No LLM in this file. The model's answers are written by the follow-up routine
(FOLLOWUP.md) which calls `python threads.py answer ...`.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

import util

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stdin, "reconfigure"):
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")

THREADS = util.ROOT / "threads"
THREADS_JSONL = util.DATA / "threads.jsonl"
INDEX = util.ROOT / "THREADS.md"

FRONT_RE = re.compile(r"^---\n(.*?)\n---\n(.*)$", re.S)
TURN_RE = re.compile(r"<!--turn author=(\w+)(?: model=([^\s]+))? ts=([^\s>]+)-->\n(.*?)(?=\n<!--turn |\Z)", re.S)


# ---------------------------- freeze the source item ------------------------

def freeze_source(item_id: str | None, brief_date: str | None) -> str:
    if not item_id:
        return ("## Source (frozen)\n- This thread is about the whole brief"
                + (f" for {brief_date}" if brief_date else "") + ", not one item.\n")
    pull = next((r for r in util.load_jsonl(util.PULLS) if r.get("id") == item_id), {})
    bi = next((r for r in reversed(util.load_jsonl(util.BRIEF_ITEMS)) if r.get("item_id") == item_id), {})
    lines = [f"## Source (frozen {util.now_iso()})",
             f"- title: {pull.get('title', '(unknown)')}",
             f"- source: {pull.get('source', '?')} ({pull.get('type', '?')})",
             f"- url: {pull.get('url', '(none)')}"]
    if bi.get("why_included"):
        lines.append(f"- why it was in the brief: {bi['why_included']}")
    if bi.get("applies_to"):
        lines.append(f"- brief mapped it to: {', '.join(bi['applies_to'])}")
    return "\n".join(lines) + "\n"


# ---------------------------- create / append ------------------------------

def _turn_block(author: str, text: str, model: str | None = None, verdict: str | None = None) -> str:
    ts = util.now_iso()
    tag = f"<!--turn author={author}" + (f" model={model}" if model else "") + f" ts={ts}-->"
    who = "You" if author == "user" else (model or "model").capitalize()
    head = f"### {who} · {ts}"
    body = (f"verdict: {verdict}\n\n" if verdict else "") + text.strip()
    return f"\n{tag}\n{head}\n{body}\n"


def create_thread(item_id: str | None, brief_date: str | None, kind: str, text: str,
                  model_pref: str = "default") -> str:
    THREADS.mkdir(exist_ok=True)
    slug = util.slugify(" ".join(text.split()[:6]))[:40] or "note"
    tid = f"t-{util.now().strftime('%Y%m%d-%H%M%S')}-{slug}"
    front = {"id": tid, "created": util.now_iso(), "item_id": item_id,
             "brief_date": brief_date, "kind": kind, "status": "open",
             "model_pref": model_pref, "tags": util.tier_tags(text)}
    fm = yaml.safe_dump(front, allow_unicode=True, sort_keys=False).strip()
    content = (f"---\n{fm}\n---\n\n{freeze_source(item_id, brief_date)}"
               + _turn_block("user", text))
    util.write_text(THREADS / f"{tid}.md", content)
    util.append_jsonl(THREADS_JSONL, {
        "id": util.short_id("th", tid), "ts": util.now_iso(), "event": "asked",
        "thread_id": tid, "author": "user", "item_id": item_id, "brief_date": brief_date,
        "kind": kind, "model": None, "tags": util.tier_tags(text), "pii": util.is_sensitive(text)})
    rebuild_index()
    return tid


def _path(thread_id: str) -> Path:
    return THREADS / f"{thread_id}.md"


def _set_status(thread_id: str, status: str) -> None:
    p = _path(thread_id)
    text = util.read_text(p)
    m = FRONT_RE.match(text)
    if not m:
        return
    front = yaml.safe_load(m.group(1)) or {}
    front["status"] = status
    fm = yaml.safe_dump(front, allow_unicode=True, sort_keys=False).strip()
    util.write_text(p, f"---\n{fm}\n---\n{m.group(2)}")


def add_model_turn(thread_id: str, text: str, model: str = "model", verdict: str | None = None) -> None:
    p = _path(thread_id)
    util.write_text(p, util.read_text(p).rstrip("\n") + "\n" + _turn_block("model", text, model, verdict))
    _set_status(thread_id, "answered")
    util.append_jsonl(THREADS_JSONL, {
        "id": util.short_id("th", thread_id + "a"), "ts": util.now_iso(), "event": "answered",
        "thread_id": thread_id, "author": "model", "item_id": None, "brief_date": None,
        "kind": None, "model": model, "tags": ["open"], "pii": False})
    rebuild_index()


def add_user_reply(thread_id: str, text: str) -> None:
    p = _path(thread_id)
    util.write_text(p, util.read_text(p).rstrip("\n") + "\n" + _turn_block("user", text))
    _set_status(thread_id, "continued")
    util.append_jsonl(THREADS_JSONL, {
        "id": util.short_id("th", thread_id + "r"), "ts": util.now_iso(), "event": "replied",
        "thread_id": thread_id, "author": "user", "item_id": None, "brief_date": None,
        "kind": None, "model": None, "tags": util.tier_tags(text), "pii": util.is_sensitive(text)})
    rebuild_index()


# ---------------------------- read / render --------------------------------

def parse_thread(path: Path) -> dict | None:
    text = util.read_text(path)
    m = FRONT_RE.match(text)
    if not m:
        return None
    front = yaml.safe_load(m.group(1)) or {}
    body = m.group(2)
    source = ""
    sm = re.search(r"(## Source \(frozen[^\n]*\n(?:- .*\n?)*)", body)
    if sm:
        source = sm.group(1).strip()
    def clean(t: str) -> str:
        return re.sub(r"^\s*###[^\n]*\n", "", t.strip()).strip()
    turns = [{"author": a, "model": mdl, "ts": ts, "text": clean(t)}
             for (a, mdl, ts, t) in TURN_RE.findall(body)]
    front["source_block"] = source
    front["turns"] = turns
    front["path"] = str(path)
    return front


def list_threads(statuses: list[str] | None = None) -> list[dict]:
    if not THREADS.exists():
        return []
    out = []
    for p in sorted(THREADS.glob("t-*.md"), reverse=True):
        t = parse_thread(p)
        if t and (statuses is None or t.get("status") in statuses):
            out.append(t)
    return out


def rebuild_index() -> None:
    threads = list_threads()
    lines = ["# Threads index",
             "*One line per thread (grep-able). Your own connections and questions about the news.*",
             ""]
    for t in threads:
        first = (t["turns"][0]["text"][:90] if t.get("turns") else "").replace("\n", " ")
        lines.append(f"- `{t['id']}` [{t.get('status')}] {t.get('kind')} on "
                     f"{t.get('item_id') or 'whole brief'}: {first}")
    util.write_text(INDEX, "\n".join(lines) + "\n")


# ---------------------------- CLI (used by FOLLOWUP.md) --------------------

def main() -> int:
    ap = argparse.ArgumentParser(description="Manara threads (no LLM)")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("index")
    lp = sub.add_parser("list")
    lp.add_argument("--status", default=None)
    ap_ans = sub.add_parser("answer", help="append a model answer; reads the answer text from stdin")
    ap_ans.add_argument("thread_id")
    ap_ans.add_argument("--model", default="model")
    ap_ans.add_argument("--verdict", default=None, choices=[None, "holds-up", "partial", "does-not-hold"])
    args = ap.parse_args()

    if args.cmd == "index":
        rebuild_index()
        print("[threads] index rebuilt")
    elif args.cmd == "list":
        for t in list_threads([args.status] if args.status else ["open", "continued"]):
            first = t["turns"][0]["text"][:80] if t.get("turns") else ""
            print(f"{t['id']} [{t.get('status')}] {t.get('kind')} | item {t.get('item_id') or '-'} | {first}")
    elif args.cmd == "answer":
        text = sys.stdin.read().strip()
        if not text:
            print("no answer text on stdin")
            return 1
        add_model_turn(args.thread_id, text, model=args.model, verdict=args.verdict)
        print(f"[threads] answered {args.thread_id} ({args.model}, verdict={args.verdict})")
    else:
        ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
