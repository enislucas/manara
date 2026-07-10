"""Manara harvest stage: turns your feedback into the learning loop.

Deterministic, no LLM:
- wrong-mapping verdicts and correction-shaped free text  -> numbered lessons in data/lessons.md
- act verdicts                                            -> pending deep-dive rows in data/actions.jsonl
- weekly (or --force)                                     -> data/source-scores.json recompute
State in data/harvest-state.json keeps every run idempotent: a feedback row is
processed exactly once, so re-runs and the viewer's inline call never duplicate.
brief.py closes the loop: it injects lessons.md + the last 20 feedback rows
into every brief prompt.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta

import util

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

STATE = util.DATA / "harvest-state.json"
SCORE_STALE_DAYS = 6
CORRECTION_CUES = re.compile(
    r"\b(wrong|not |should|instead|stop|don'?t|do not|belongs|actually|missed|"
    r"next time|too (much|many|long|short)|less |more |never|always)\b", re.I)


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    except json.JSONDecodeError:
        return {}


def save_state(state: dict) -> None:
    util.write_text(STATE, json.dumps(state, indent=2, ensure_ascii=False))


def next_lesson_number() -> int:
    text = util.read_text(util.LESSONS)
    nums = [int(n) for n in re.findall(r"^## Lesson (\d+)", text, re.M)]
    return max(nums, default=0) + 1


def item_context(item_id: str) -> tuple[str, list]:
    """Title + the applies_to the brief gave this item (for lesson wording)."""
    title = next((r.get("title", "") for r in util.load_jsonl(util.PULLS) if r.get("id") == item_id), "")
    applies = next((r.get("applies_to", []) for r in reversed(util.load_jsonl(util.BRIEF_ITEMS))
                    if r.get("item_id") == item_id), [])
    return title or item_id or "(whole brief)", applies


def append_lesson(kind: str, row: dict) -> int:
    n = next_lesson_number()
    title, applies = item_context(row.get("item_id") or "")
    date = row.get("brief_date", util.today())
    if kind == "wrong-mapping":
        body = (f"The user marked the mapping for \"{title}\" as WRONG"
                + (f" (the brief mapped it to: {', '.join(applies)})" if applies else "")
                + (f". Their words: \"{row['text']}\"" if row.get("text") else ", without a comment")
                + ".\nRule going forward: do not repeat this mapping; if the comment names the right target, use that target for items of this kind.")
    else:
        body = (f"Correction from the user's free text on the {date} brief: \"{row.get('text', '')}\""
                + "\nRule going forward: apply this correction to how future briefs are selected, ranked, and worded.")
    entry = f"\n## Lesson {n} ({date}, from {row.get('item_id') or 'whole brief'})\n{body}\n"
    existing = util.read_text(util.LESSONS)
    if not existing:
        existing = ("# Manara lessons (numbered correction ledger)\n"
                    "Appended by harvest.py from your verdicts and corrections. "
                    "Every brief prompt reads this whole file.\n")
    util.write_text(util.LESSONS, existing + entry)
    return n


def process_feedback(verbose: bool = True) -> dict:
    state = load_state()
    done: set = set(state.get("processed_feedback_ids", []))
    stats = {"lessons": 0, "deep_dives": 0, "seen": 0}
    for row in util.load_jsonl(util.FEEDBACK):
        rid = row.get("id")
        if not rid or rid in done:
            continue
        done.add(rid)
        stats["seen"] += 1
        verdict = row.get("verdict")
        if verdict == "wrong-mapping":
            n = append_lesson("wrong-mapping", row)
            stats["lessons"] += 1
            if verbose:
                print(f"[harvest] lesson {n} from wrong-mapping on {row.get('item_id')}")
        elif verdict == "act":
            util.append_jsonl(util.ACTIONS, {
                "id": util.short_id("a", rid), "ts": util.now_iso(),
                "item_id": row.get("item_id"), "action": "deep-dive",
                "note": "suggested by feedback" + (f": {row['text']}" if row.get("text") else ""),
            })
            stats["deep_dives"] += 1
            if verbose:
                print(f"[harvest] deep-dive suggestion queued for {row.get('item_id')}")
        elif verdict is None and row.get("text") and CORRECTION_CUES.search(row["text"]):
            n = append_lesson("free-text", row)
            stats["lessons"] += 1
            if verbose:
                print(f"[harvest] lesson {n} from free text on the {row.get('brief_date')} brief")
        elif verdict not in ("useful", "noise", "act", "wrong-mapping", None):
            util.append_jsonl(util.QUARANTINE, {"ts": util.now_iso(), "stream": "feedback",
                                                "reason": f"unknown verdict {verdict!r}", "raw": row})
    state["processed_feedback_ids"] = sorted(done)
    save_state(state)
    return stats


def compute_source_scores(force: bool = False) -> bool:
    state = load_state()
    last = state.get("last_scores_at")
    if last and not force:
        try:
            age = datetime.now().astimezone() - datetime.fromisoformat(last)
            if age < timedelta(days=SCORE_STALE_DAYS):
                return False
        except ValueError:
            pass
    pulls = util.load_jsonl(util.PULLS)
    item_source = {r["id"]: r.get("source", "?") for r in pulls if r.get("id")}
    per: dict[str, dict] = {}
    for r in pulls:
        per.setdefault(r.get("source", "?"), {"pulls": 0, "briefed": 0, "useful": 0,
                                              "act": 0, "noise": 0, "wrong_mapping": 0})["pulls"] += 1
    for r in util.load_jsonl(util.BRIEF_ITEMS):
        src = item_source.get(r.get("item_id"))
        if src in per:
            per[src]["briefed"] += 1
    for r in util.load_jsonl(util.FEEDBACK):
        src = item_source.get(r.get("item_id"))
        v = (r.get("verdict") or "").replace("-", "_")
        if src in per and v in ("useful", "act", "noise", "wrong_mapping"):
            per[src][v] += 1
    for src, s in per.items():
        raw = (s["useful"] + 2 * s["act"] - s["noise"] - s["wrong_mapping"]) / max(s["briefed"], 1)
        s["score"] = round(max(-1.0, min(1.0, raw)), 3)
    util.write_text(util.SOURCE_SCORES, json.dumps(
        {"computed_at": util.now_iso(), "window_days": 9999, "sources": per},
        indent=2, ensure_ascii=False))
    state["last_scores_at"] = util.now_iso()
    save_state(state)
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="Manara harvest stage (no LLM)")
    ap.add_argument("--force-scores", action="store_true", help="recompute source scores now")
    args = ap.parse_args()
    stats = process_feedback()
    print(f"[harvest] processed {stats['seen']} new feedback row(s): "
          f"{stats['lessons']} lesson(s), {stats['deep_dives']} deep-dive suggestion(s)")
    if compute_source_scores(force=args.force_scores):
        print("[harvest] source-scores.json recomputed")
    else:
        print("[harvest] source scores fresh (recompute is weekly; --force-scores overrides)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
