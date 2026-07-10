"""Build training data from threads using your turns ONLY.

The model's turns are hard-excluded: under Anthropic's ToS your words are
training targets and the model's words never are. This extractor reads every
thread, keeps only the turn blocks you wrote (by their author markers), and
writes them with the frozen item context, so a future model can learn how you
connect news to your work and what you ask, in your own voice. No LLM, no
network.
"""
from __future__ import annotations

import re
import sys

import yaml

import util
import threads as tm

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

OUT = util.DATA / "thread-training.jsonl"


def main() -> int:
    rows = []
    for t in tm.list_threads():
        item_id = t.get("item_id")
        brief_date = t.get("brief_date")
        kind = t.get("kind")
        source_title = ""
        m = re.search(r"- title: (.+)", t.get("source_block", ""))
        if m:
            source_title = m.group(1).strip()
        user_turns = [tn for tn in t.get("turns", []) if tn["author"] == "user"]
        for i, tn in enumerate(user_turns):
            rows.append({
                "id": util.short_id("tt", t["id"] + str(i)),
                "ts": tn["ts"], "agent": "manara", "thread_id": t["id"],
                "item_id": item_id, "brief_date": brief_date, "kind": kind,
                "source_title": source_title, "turn": i,
                "is_opening": i == 0,
                "user_text": tn["text"],           # the target: your words only
                "tags": util.tier_tags(tn["text"]),
                "pii": util.is_sensitive(tn["text"]),
            })
    # whole-file rewrite so the export always reflects the current threads
    header = ("# thread-training.jsonl is built by threadexport.py from your thread turns ONLY.\n"
              "# The model's answers are never included (ToS: your words train, the model's do not).\n")
    body = "".join(__import__("json").dumps(r, ensure_ascii=False) + "\n" for r in rows)
    util.write_text(OUT, header + body)
    sensitive = sum(1 for r in rows if r["pii"])
    print(f"[threadexport] {len(rows)} of your turns exported ({sensitive} sensitive, local only) "
          f"-> {util.rel_posix(OUT)}. Model turns excluded by design.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
