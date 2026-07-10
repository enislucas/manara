"""Manara add-a-link mode (the companion to the sources sweep in fetch.py).

Two ways to use it, both free and no LLM:
  python addlink.py <url> [<url> ...]      add one or more links right now
  python addlink.py --from <file.md>       add every new link found in a file
  python addlink.py --from-library         add new links from the saved-link
                                            libraries listed in sources.yaml

Each added link is fetched into today's inbox exactly like a swept source, so it
flows into the next brief. Links already pulled before are skipped. Instagram and
X links cannot be fetched automatically in v1, so they are listed with a note to
drop them into the manual-drop folder instead. A link file can sit anywhere on
disk (the saved-link libraries live outside this folder, which is fine, they are
read only).
"""
from __future__ import annotations

import argparse
import re
import sys
import traceback
from pathlib import Path

import yaml

import util
import fetch

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

LINK_CAP = 20  # most links added from files in a single run; the rest are listed as pending


def classify(url: str) -> str:
    u = url.lower()
    if "youtube.com/watch" in u or "youtu.be/" in u or "youtube.com/shorts" in u or "/live/" in u:
        return "youtube-video"
    if "youtube.com/@" in u or "youtube.com/channel" in u or "youtube.com/c/" in u or "youtube.com/playlist" in u:
        return "youtube-channel"
    if "instagram.com" in u or ("x.com" in u) or "twitter.com" in u:
        return "social"
    if re.search(r"github\.com/[^/]+/[^/]+", u):
        return "github"
    return "article"


def add_youtube_video(ctx: fetch.RunCtx, url: str) -> str | None:
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "skip_download": True,
            "socket_timeout": 30, "retries": 2, "extractor_retries": 1}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    watch = f"https://www.youtube.com/watch?v={info['id']}" if info.get("id") else url
    if watch in ctx.seen_urls:
        ctx.log(f"already have this video, skipping: {watch}")
        return None
    return fetch.write_youtube_item(ctx, {"name": "added link"}, watch, info)


def add_one(ctx: fetch.RunCtx, url: str) -> bool:
    url = url.strip()
    if url:
        # House rule: every link that enters Manara is kept forever in the permanent
        # ledger, whether or not the fetch below succeeds or the queue is later cleared.
        import linklog
        linklog.record(url, "queue-fetch")
    if not url or url in ctx.seen_urls:
        if url:
            ctx.log(f"already added before, skipping: {url}")
        return False
    kind = classify(url)
    src = {"name": "added link"}
    try:
        if kind == "youtube-video":
            return bool(add_youtube_video(ctx, url))
        if kind == "youtube-channel":
            # a whole channel: hand to the normal channel fetcher (newest few)
            fetch.fetch_youtube(ctx, {"name": "added channel", "type": "youtube", "url": url})
            return True
        if kind == "github":
            fetch.fetch_github(ctx, {"name": "added repo", "type": "github", "url": url})
            return True
        if kind == "social":
            ck = fetch.cookie_opts()
            if not ck:
                ctx.log(f"Instagram/X need a cookies file to fetch (see INSTAGRAM-X-SETUP.md). "
                        f"For now drop a screenshot or the text into manual-drop\\ for: {url}")
                return False
            import yt_dlp
            typ = "instagram" if "instagram" in url.lower() else "x"
            opts = {"quiet": True, "no_warnings": True, "skip_download": True,
                    "socket_timeout": 30, "retries": 1, **ck}
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
            return bool(fetch.write_social_item(ctx, {"name": "added link"}, url, info, typ))
        return bool(fetch.write_article_item(ctx, {**src, "type": "blog"}, url))
    except Exception as ex:
        ctx.log(f"FAIL adding {url}: {ex}")
        ctx.log("  " + traceback.format_exc(limit=2).strip().replace("\n", " | "))
        return False


def links_from_text(text: str) -> list[str]:
    # markdown [..](url) first, then any bare http(s) urls; de-duplicate, keep order
    urls = re.findall(r"\]\((https?://[^)\s]+)\)", text)
    urls += re.findall(r"(?<![(\w])(https?://[^\s)>\]]+)", text)
    seen, out = set(), []
    for u in urls:
        u = u.rstrip(".,);]")
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def library_paths() -> list[Path]:
    cfg = yaml.safe_load(util.read_text(util.ROOT / "sources.yaml")) or {}
    return [Path(p) for p in (cfg.get("link_libraries") or [])]


def run_files(ctx: fetch.RunCtx, paths: list[Path], list_only: bool) -> None:
    all_links: list[str] = []
    for p in paths:
        if not p.exists():
            ctx.log(f"link file not found (skipping): {p}")
            continue
        found = links_from_text(util.read_text(p))
        ctx.log(f"{p.name}: {len(found)} link(s) found")
        all_links += found

    fetchable, social, already = [], [], 0
    seen_here = set()
    for u in all_links:
        if u in seen_here:
            continue
        seen_here.add(u)
        if u in ctx.seen_urls:
            already += 1
        elif classify(u) == "social":
            social.append(u)
        else:
            fetchable.append(u)

    print(f"\n  {len(fetchable)} new fetchable, {already} already pulled, "
          f"{len(social)} Instagram/X (manual-drop only)")
    if social:
        print("  Instagram/X links to drop into manual-drop\\ by hand:")
        for u in social[:30]:
            print(f"    - {u}")

    if list_only:
        print("\n  --list given: nothing fetched. Re-run without --list to add the fetchable links.")
        for u in fetchable[:60]:
            print(f"    + {u}")
        return

    to_add = fetchable[:LINK_CAP]
    if len(fetchable) > LINK_CAP:
        ctx.log(f"adding the first {LINK_CAP} new links this run; {len(fetchable) - LINK_CAP} "
                f"remain and will be added on the next run (kept deliberate, not silent).")
    added = 0
    for u in to_add:
        if add_one(ctx, u):
            added += 1
    print(f"\n  added {added} link(s) to inbox/{ctx.date}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Manara add-a-link (no LLM)")
    ap.add_argument("urls", nargs="*", help="one or more links to add now")
    ap.add_argument("--from", dest="files", action="append", default=[],
                    help="read links from a markdown/text file (repeatable)")
    ap.add_argument("--from-library", action="store_true",
                    help="read links from the saved-link libraries in sources.yaml")
    ap.add_argument("--list", action="store_true",
                    help="with --from/--from-library: only list what would be added")
    args = ap.parse_args()

    ctx = fetch.RunCtx(util.today())
    print(f"[manara add-link] {ctx.date}")

    paths = [Path(f) for f in args.files]
    if args.from_library:
        paths += library_paths()
    if paths:
        run_files(ctx, paths, args.list)
    if args.urls:
        added = sum(1 for u in args.urls if add_one(ctx, u))
        print(f"\n  added {added} of {len(args.urls)} link(s) to inbox/{ctx.date}")
    if not paths and not args.urls:
        ap.print_help()
        return 1

    log_path = ctx.day_dir / "FETCH-LOG.md"
    entry = (f"\n## Add-link run {util.now_iso()}\n"
             + "\n".join(f"- {l}" for l in ctx.log_lines)
             + f"\n- **added this run: {ctx.new_items}**\n")
    util.write_text(log_path, util.read_text(log_path) + entry)
    print(f"  the added links will appear in the next brief. log: {log_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
