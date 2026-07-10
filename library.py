"""The Library: you save individual facts from the news, each categorized on two
axes at once, by which project it helps and by what it is (its topic). A video you
like is never lost, and you can save just the 30% you care about as separate facts.

Files as memory of record, no vector DB: data/library.jsonl is the record, and
LIBRARY.md is a generated grep-able view grouped by both axes. No LLM here.
"""
from __future__ import annotations

import json
import sys

import util

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

LIBRARY = util.DATA / "library.jsonl"
LIBRARY_MD = util.ROOT / "LIBRARY.md"

# seed taxonomies (both are extensible; the app also offers any tag already in use).
# Rename these to YOUR projects; the two-axis idea is the point, not these labels.
PROJECTS = ["Work", "Personal", "Learning", "Side-project", "Infrastructure", "general"]
TOPICS = ["hardware", "models", "prompt-engineering", "fine-tuning", "rag-memory",
          "agents-orchestration", "asr-tts", "security-injection",
          "data-pipeline", "ui-ux", "business-saas", "tooling"]


def _clean(tags) -> list[str]:
    out = []
    for t in tags or []:
        t = str(t).strip()
        if t and t not in out:
            out.append(t)
    return out


def add_fact(text: str, projects, topics, source_item_id: str | None = None,
             source_url: str = "", source_name: str = "", brief_date: str | None = None,
             note: str = "") -> str:
    text = (text or "").strip()
    if not text:
        raise ValueError("empty fact")
    # fill provenance from pulls.jsonl if we only have an item id
    if source_item_id and not (source_url and source_name):
        pull = next((r for r in util.load_jsonl(util.PULLS) if r.get("id") == source_item_id), {})
        source_url = source_url or pull.get("url", "")
        source_name = source_name or pull.get("source", "")
    fid = util.short_id("fact", text)
    blob = text + " " + note
    util.append_jsonl(LIBRARY, {
        "id": fid, "ts": util.now_iso(), "agent": "manara", "text": text,
        "projects": _clean(projects), "topics": _clean(topics),
        "source_item_id": source_item_id or None, "source_url": source_url,
        "source_name": source_name, "brief_date": brief_date, "note": note.strip(),
        "tags": util.tier_tags(blob), "pii": util.is_sensitive(blob)})
    rebuild_md()
    return fid


def list_facts() -> list[dict]:
    return util.load_jsonl(LIBRARY)


def delete_fact(fid: str) -> None:
    rows = [r for r in list_facts() if r.get("id") != fid]
    util.write_text(LIBRARY, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    rebuild_md()


def taxonomy() -> dict:
    facts = list_facts()
    used_p, used_t = set(), set()
    for f in facts:
        used_p.update(f.get("projects", []))
        used_t.update(f.get("topics", []))
    projects = PROJECTS + [p for p in sorted(used_p) if p not in PROJECTS]
    topics = TOPICS + [t for t in sorted(used_t) if t not in TOPICS]
    return {"projects": projects, "topics": topics}


def rebuild_md() -> None:
    facts = list_facts()

    def group(axis: str) -> str:
        buckets: dict[str, list[dict]] = {}
        for f in facts:
            for k in (f.get(axis) or ["(uncategorized)"]):
                buckets.setdefault(k, []).append(f)
        out = []
        for k in sorted(buckets):
            out.append(f"\n### {k}")
            for f in buckets[k]:
                other = "topics" if axis == "projects" else "projects"
                tags = ", ".join(f.get(other, [])) or "-"
                src = f" ({f.get('source_name')})" if f.get("source_name") else ""
                out.append(f"- {f['text']}  [{tags}]{src}")
        return "\n".join(out)

    md = ("# Manara Library\n\n*Facts you saved from the news, each tagged by project and by topic. "
          "Written by library.py; the record of truth is data\\library.jsonl.*\n\n"
          f"Total facts: {len(facts)}\n\n"
          "## By project\n" + (group("projects") or "\n(none yet)") +
          "\n\n## By topic\n" + (group("topics") or "\n(none yet)") + "\n")
    util.write_text(LIBRARY_MD, md)


if __name__ == "__main__":
    rebuild_md()
    print(f"[library] {len(list_facts())} facts -> {util.rel_posix(LIBRARY_MD)}")
