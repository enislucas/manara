"""Shared helpers for Manara. Every writer of a data stream goes through here
so no stream ever diverges in shape (DATA-SCHEMAS.md is the contract)."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
INBOX = ROOT / "inbox"
BRIEFS = ROOT / "briefs"
MANUAL = ROOT / "manual-drop"
ASSETS_URL_PREFIX = "/assets"  # viewer maps /assets/<date>/x -> inbox/<date>/assets/x

PULLS = DATA / "pulls.jsonl"
BRIEF_ITEMS = DATA / "brief-items.jsonl"
READS = DATA / "reads.jsonl"
FEEDBACK = DATA / "feedback.jsonl"
ACTIONS = DATA / "actions.jsonl"
QUARANTINE = DATA / "quarantine.jsonl"
SOURCE_SCORES = DATA / "source-scores.json"
LESSONS = DATA / "lessons.md"


def now() -> datetime:
    return datetime.now().astimezone()


def now_iso() -> str:
    return now().isoformat(timespec="seconds")


def today() -> str:
    return now().strftime("%Y-%m-%d")


def item_id(url: str, date: str | None = None) -> str:
    d = (date or today()).replace("-", "")
    return f"m-{d}-{hashlib.sha256(url.encode('utf-8')).hexdigest()[:10]}"


def short_id(prefix: str, seed: str = "") -> str:
    stamp = now().strftime("%Y%m%d-%H%M%S")
    h = hashlib.sha256((seed + now_iso()).encode("utf-8")).hexdigest()[:4]
    return f"{prefix}-{stamp}-{h}"


def slugify(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", name).strip("-").lower()
    return s or "source"


def append_jsonl(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows: list[dict] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                append_jsonl(QUARANTINE, {"ts": now_iso(), "stream": path.name, "raw": line[:2000]})
    return rows


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


# --- tier screen (unknown leans sensitive; deterministic, no LLM) ---------
# Put one name per line in private-names.txt (gitignored) and any row mentioning
# those people is tagged sensitive so exports can filter it. Ships empty.
def _load_private_names() -> list[str]:
    p = ROOT / "private-names.txt"
    if not p.exists():
        return []
    return [ln.strip().lower() for ln in p.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.startswith("#")]


_PRIVATE_NAMES = _load_private_names()
_SENSITIVE_RES = [
    re.compile(r"[€$£]\s?\d"),                          # money amounts
    re.compile(r"\b\d+[.,]?\d*\s?(eur|euro|euros|usd|lei|ron)\b", re.I),
    re.compile(r"\b[\w.+-]+@[\w-]+\.[a-z]{2,}\b", re.I),  # email
    re.compile(r"\+?\d[\d \-]{8,}\d"),                   # phone-ish
    re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b"),     # IBAN-ish
]


def is_sensitive(text: str) -> bool:
    if not text:
        return False
    low = text.lower()
    if any(re.search(rf"\b{re.escape(n)}\b", low) for n in _PRIVATE_NAMES):
        return True
    return any(rx.search(text) for rx in _SENSITIVE_RES)


def tier_tags(text: str) -> list[str]:
    return ["sensitive"] if is_sensitive(text) else ["open"]


def rel_posix(path: Path) -> str:
    """Repo-relative forward-slash path for JSONL rows and frontmatter."""
    return path.resolve().relative_to(ROOT).as_posix()
