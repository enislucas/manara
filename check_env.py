"""Manara readiness check: verifies every dependency the button needs.
Prints one line per dependency, exits 0 only if all are OK. No LLM, no network."""
from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ok = True


def check(name: str, good: bool, hint: str) -> None:
    global ok
    print(f"  [{'OK ' if good else 'MISSING'}] {name}" + ("" if good else f"  -> {hint}"))
    ok = ok and good


check("python 3.10+", sys.version_info >= (3, 10), "install Python 3.12 from python.org, tick 'Add to PATH'")
check("yt-dlp (YouTube fetcher)", shutil.which("yt-dlp") is not None or importlib.util.find_spec("yt_dlp") is not None,
      "pip install yt-dlp")
check("ffmpeg (chapter frames)", shutil.which("ffmpeg") is not None,
      "winget install Gyan.FFmpeg, then reopen the window")
for mod, pipname in [("yaml", "pyyaml"), ("requests", "requests"), ("feedparser", "feedparser"),
                     ("trafilatura", "trafilatura"), ("bs4", "beautifulsoup4")]:
    check(f"python package: {pipname}", importlib.util.find_spec(mod) is not None, f"pip install {pipname}")

try:
    from brief import find_claude
    exe = find_claude()
    ver = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=60)
    check(f"claude CLI ({exe})", ver.returncode == 0, "open VS Code once so the Claude Code extension installs")
except Exception as ex:
    check("claude CLI", False, f"not found ({ex}); install Claude Code or add claude to PATH")

print()
print("  All good. Press the button: manara-app.bat" if ok else "  Fix the MISSING lines above, then run this again.")
sys.exit(0 if ok else 1)
