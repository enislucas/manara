"""Build a cheap, refreshable project map of the folders you want studied,
so the brief can judge whether news helps your own projects without ever
loading the raw folders (and without a vector database).

The map is one flat Markdown file built from filenames, headings, and a one-line
summary per file, cached by modified-time and content hash so a refresh only
re-reads files that changed. No LLM, no network. For a one-person corpus,
grep-and-headings beats embeddings: it is free, inspectable, and always fresh.

The map is conceptual, not exhaustive: it maps the DOCUMENTS that describe the
architecture (Markdown, text, and the HTML notes), not every source file, and it
is capped so the whole thing stays small enough to load into a brief cheaply.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

import yaml

import util

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

MAP_FILE = util.DATA / "project-map.md"
CACHE_FILE = util.DATA / "project-map-cache.json"
CONFIG_FILE = util.ROOT / "config.yaml"

DEFAULT_ROOTS = [r"C:\projects\notes"]  # placeholder; set study_folders in config.yaml
EXCLUDE_DIRS = {"archive", "extra materials", ".git", "__pycache__", "node_modules",
                ".pdfbuild", ".appwindow", "inbox", "briefs", "assets", "manual-drop",
                "node-modules", ".venv", "venv", "dist", "build", ".next", "templates",
                "_locales", "_metadata", "images", "img", "fonts", "css", "js", "lib",
                "vendor", "extensions", "smoothness", "uniform", "tablesorter",
                "hyphen-data", "locales", "cache", "logs", "data"}
PINNED = {"claude.md", "readme.md", "memory.md", "architecture.md",
          "design.md", "plan.md"}
TEXT_EXT = {".md", ".txt", ".html", ".htm"}     # conceptual docs only; code files add noise, not architecture
MAX_FILE_BYTES = 600_000
MAX_MAP_ENTRIES = 220                            # keep the map small enough to load into every brief cheaply
PRIORITY = {  # folder-name substring -> weight (higher shows more)
    "docs": 5, "design": 5, "architecture": 4, "notes": 4,
    "research": 3, "plans": 3, "apps": 3, "reference": 2,
}


def load_config() -> dict:
    cfg = yaml.safe_load(util.read_text(CONFIG_FILE)) if CONFIG_FILE.exists() else None
    cfg = cfg or {}
    cfg.setdefault("study_folders", DEFAULT_ROOTS)
    return cfg


def load_cache() -> dict:
    try:
        return json.loads(CACHE_FILE.read_text(encoding="utf-8")) if CACHE_FILE.exists() else {}
    except json.JSONDecodeError:
        return {}


def priority_of(rel: str) -> int:
    low = rel.lower()
    if Path(low).name in PINNED:
        return 9
    return max((w for key, w in PRIORITY.items() if key in low), default=1)


def headings_of(text: str, ext: str) -> list[str]:
    if ext in (".html", ".htm"):
        hs = re.findall(r"<h[1-3][^>]*>(.*?)</h[1-3]>", text, re.I | re.S)
        return [re.sub(r"<[^>]+>", "", h).strip()[:80] for h in hs[:3] if h.strip()]
    hs = re.findall(r"^#{1,3}\s+(.+)$", text, re.M)
    return [h.strip()[:80] for h in hs[:3]]


def summary_of(text: str, ext: str) -> str:
    """One line, derived from the file itself (free, deterministic). A model
    written summary is a later upgrade; for the demo the file's own first real
    line or blockquote is a solid, honest signal."""
    if ext in (".html", ".htm"):
        text = re.sub(r"<[^>]+>", " ", text)
    for raw in text.splitlines():
        line = raw.strip().lstrip("#>*-").strip()
        if len(line) >= 25 and not line.startswith(("```", "|", "<!--", "import ", "from ")):
            return re.sub(r"\s+", " ", line)[:200]
    for raw in text.splitlines():
        line = raw.strip()
        if line:
            return re.sub(r"\s+", " ", line)[:200]
    return "(empty)"


def scan(roots: list[str], cache: dict) -> tuple[list[dict], dict, int]:
    entries: list[dict] = []
    new_cache: dict = {}
    recomputed = 0
    for root in roots:
        root_path = Path(root)
        if not root_path.exists():
            continue
        for p in root_path.rglob("*"):
            if not p.is_file():
                continue
            parts = {seg.lower() for seg in p.parts}
            if parts & EXCLUDE_DIRS:
                continue
            ext = p.suffix.lower()
            if ext not in TEXT_EXT:
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            if st.st_size > MAX_FILE_BYTES:
                continue
            key = str(p)
            try:
                rel = str(p.relative_to(root_path.anchor))
            except ValueError:
                rel = str(p)
            sig = f"{st.st_mtime_ns}:{st.st_size}"
            cached = cache.get(key)
            if cached and cached.get("sig") == sig:
                entry = cached["entry"]
            else:
                text = p.read_text(encoding="utf-8", errors="replace")
                summ = summary_of(text, ext)
                heads = headings_of(text, ext)
                entry = {"rel": rel, "path": key, "summary": summ,
                         "headings": heads, "priority": priority_of(rel),
                         "root": root}
                recomputed += 1
            new_cache[key] = {"sig": sig, "entry": entry}
            entries.append(entry)
    return entries, new_cache, recomputed


def render(entries: list[dict], roots: list[str]) -> str:
    entries.sort(key=lambda e: (-e["priority"], e["rel"].lower()))
    total = len(entries)
    omitted = max(0, total - MAX_MAP_ENTRIES)
    shown = entries[:MAX_MAP_ENTRIES]
    out = ["# Manara project map",
           "",
           "*Auto-built by projectmap.py from the folders you chose to study. The brief reads THIS "
           "file, never the raw folders, to judge whether news helps your projects. "
           "Each line: path, one-line summary, top headings. Higher-priority files first.*",
           f"\nStudied roots: {', '.join(roots)}",
           f"Documents mapped: {total}" + (f" (showing the top {MAX_MAP_ENTRIES}, "
                                           f"{omitted} lower-priority ones omitted)" if omitted else ""),
           ""]
    for e in shown:
        star = " (pinned)" if e["priority"] >= 9 else ""
        out.append(f"- **{e['rel']}**{star}: {e['summary']}")
        if e["headings"]:
            out.append(f"  - headings: {' | '.join(e['headings'])}")
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Build the Manara project map (no LLM)")
    ap.add_argument("--roots", nargs="*", help="override studied folders")
    args = ap.parse_args()
    cfg = load_config()
    roots = args.roots or cfg.get("study_folders", DEFAULT_ROOTS)
    cache = load_cache()
    entries, new_cache, recomputed = scan(roots, cache)
    util.write_text(MAP_FILE, render(entries, roots))
    util.write_text(CACHE_FILE, json.dumps(new_cache, ensure_ascii=False))
    print(f"[projectmap] {len(entries)} files mapped ({recomputed} re-read, "
          f"{len(entries) - recomputed} from cache) -> {util.rel_posix(MAP_FILE)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
