"""Manara fetch stage: sources.yaml in, inbox/YYYY-MM-DD/<source>/item.md out.

No LLM anywhere in this file. Fail-soft per source: one broken feed never kills
the run; failures land in the day's FETCH-LOG.md. Dedupe: a url that already has
a pulls.jsonl row is never fetched again (content-change types like github
readme / page-watch encode the content hash into the url, so real changes are
new urls). --scheduled behaves identically; it exists as the future hook and
opens nothing (fetch never opens anything).
"""
from __future__ import annotations

import argparse
import base64
import difflib
import hashlib
import json
import re
import shutil
import subprocess
import sys
import traceback
from pathlib import Path

import requests
import yaml

import util

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) manara-local-fetcher"}
MAX_YT_VIDEOS = 3          # newest unseen videos per channel per run
MAX_FEED_ITEMS = 5         # newest unseen entries per feed per run
RECENT_DAYS = 7            # once a source has history, only items this fresh are accepted
                           # (stops repeated presses from walking back through old posts)
MAX_ITEM_IMAGES = 5        # downloaded in-content images per item
MAX_IMAGE_BYTES = 2_000_000
MAX_CHAPTER_FRAMES = 8
SOURCE_TIMEOUT = 150       # seconds per source in a full sweep; a slower source is skipped, not allowed to stall
GITHUB_STATE = util.DATA / "github-state.json"
PAGEWATCH_STATE = util.DATA / "page-watch.json"
README_STORE = util.DATA / "github-readmes"
MAX_SOCIAL_POSTS = 3       # newest posts per Instagram/X account per run


def cookie_opts() -> dict:
    """yt-dlp cookie options for Instagram and X, if a cookies file is set up
    (see INSTAGRAM-X-SETUP.md). Empty dict when there is none."""
    cfg = yaml.safe_load(util.read_text(util.ROOT / "config.yaml")) or {}
    name = cfg.get("cookies_file") or "cookies.txt"
    path = (util.ROOT / name) if not Path(name).is_absolute() else Path(name)
    return {"cookiefile": str(path)} if path.exists() else {}


class RunCtx:
    def __init__(self, date: str):
        self.date = date
        self.day_dir = util.INBOX / date
        self.assets = self.day_dir / "assets"
        self.log_lines: list[str] = []
        self.new_items = 0
        pulls = util.load_jsonl(util.PULLS)
        self.seen_urls = {r.get("url") for r in pulls}
        self.sources_with_history = {r.get("source") for r in pulls}

    def log(self, line: str) -> None:
        print("  " + line)
        self.log_lines.append(line)

    def too_old(self, source: dict, published: str) -> bool:
        """A source we already follow only accepts recent items; a brand-new
        source gets its newest batch regardless of age (day one is never empty).
        Unknown dates pass (never silently drop what we cannot judge)."""
        if source.get("name") not in self.sources_with_history:
            return False
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", published or ""):
            return False
        from datetime import datetime, timedelta
        cutoff = datetime.now() - timedelta(days=RECENT_DAYS)
        return datetime.strptime(published, "%Y-%m-%d") < cutoff


def load_state(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except json.JSONDecodeError:
        return {}


def save_state(path: Path, state: dict) -> None:
    util.write_text(path, json.dumps(state, indent=2, ensure_ascii=False))


def write_item(ctx: RunCtx, source: dict, *, url: str, title: str, body: str,
               published: str, images: list[Path], typ: str) -> str | None:
    """Write one item.md + pulls.jsonl row. Returns the item id, or None if the
    frontmatter would be incomplete (fetch gate)."""
    if not url or not title:
        ctx.log(f"GATE: dropped malformed item (url={url!r}, title={title!r})")
        return None
    iid = util.item_id(url, ctx.date)
    rel_images = [util.rel_posix(p) for p in images]
    front = {
        "id": iid, "source": source["name"], "type": typ, "url": url,
        "published": published or "unknown", "fetched_at": util.now_iso(),
        "images": rel_images, "title": title,
    }
    folder = ctx.day_dir / util.slugify(source["name"])
    fm = yaml.safe_dump(front, allow_unicode=True, sort_keys=False).strip()
    util.write_text(folder / f"{iid}.md", f"---\n{fm}\n---\n\n# {title}\n\n{body.strip()}\n")
    util.append_jsonl(util.PULLS, {
        "id": iid, "ts": util.now_iso(), "agent": "manara",
        "source": source["name"], "type": typ, "url": url, "title": title,
        "chars": len(body), "images": rel_images, "tags": ["open"], "pii": False,
    })
    ctx.seen_urls.add(url)
    ctx.new_items += 1
    ctx.log(f"item: {title[:70]} ({iid})")
    return iid


def download_image(ctx: RunCtx, url: str, filename: str) -> Path | None:
    try:
        r = requests.get(url, headers=UA, timeout=30, stream=True)
        r.raise_for_status()
        buf, total = [], 0
        for chunk in r.iter_content(65536):
            total += len(chunk)
            if total > MAX_IMAGE_BYTES:
                return None
            buf.append(chunk)
        ctx.assets.mkdir(parents=True, exist_ok=True)
        p = ctx.assets / filename
        p.write_bytes(b"".join(buf))
        return p
    except Exception:
        return None


# --------------------------- YouTube ---------------------------------------

def parse_json3_captions(raw: str) -> str:
    data = json.loads(raw)
    parts: list[str] = []
    for ev in data.get("events", []):
        for seg in ev.get("segs", []) or []:
            t = seg.get("utf8", "")
            if t:
                parts.append(t)
    text = "".join(parts)
    return re.sub(r"\n{2,}", "\n", text).strip()


def parse_vtt_captions(raw: str) -> str:
    lines = []
    for line in raw.splitlines():
        s = line.strip()
        if not s or "-->" in s or s == "WEBVTT" or s.isdigit() or s.startswith(("Kind:", "Language:", "NOTE")):
            continue
        s = re.sub(r"<[^>]+>", "", s)
        if s and (not lines or lines[-1] != s):  # collapse rolling repeats
            lines.append(s)
    return "\n".join(lines)


def get_captions(info: dict) -> str:
    pools = [info.get("subtitles") or {}, info.get("automatic_captions") or {}]
    for pool in pools:
        for lang in ("en", "en-orig", "en-US", "en-GB"):
            for track in pool.get(lang, []):
                if track.get("ext") not in ("json3", "vtt"):
                    continue
                try:
                    r = requests.get(track["url"], headers=UA, timeout=60)
                    r.raise_for_status()
                    text = (parse_json3_captions(r.text) if track["ext"] == "json3"
                            else parse_vtt_captions(r.text))
                    if text:
                        return text
                except Exception:
                    continue
    return ""


def pick_stream_url(info: dict) -> tuple[str, str]:
    """Lowest workable https mp4 video stream for frame grabs. Returns (url, headers_blob)."""
    candidates = [f for f in info.get("formats", [])
                  if f.get("vcodec") not in (None, "none")
                  and str(f.get("protocol", "")).startswith("http")
                  and f.get("url")]
    if not candidates:
        return "", ""
    # aim for a ~720p stream so frames are sharp (1280x720), not a blurry 360p. On YouTube the
    # only muxed stream is often 360p and the sharp ones are video-only (DASH), so we grab from
    # those; ffmpeg pulls a single frame from a video-only URL fine. Prefer mp4/avc (most
    # ffmpeg-friendly) and the height closest to 720, capped at 1080 to keep the grab quick.
    def score(f):
        h = f.get("height") or 0
        if h > 1080:
            h = 0  # deprioritise 1440/2160 (slow, overkill)
        ext_penalty = 0 if f.get("ext") == "mp4" else 1
        return (abs(h - 720), ext_penalty, -(f.get("height") or 0))
    candidates.sort(key=score)
    best = candidates[0]
    headers = best.get("http_headers") or {}
    blob = "".join(f"{k}: {v}\r\n" for k, v in headers.items())
    return best["url"], blob


def grab_frame_ytdlp(ctx: RunCtx, watch: str, t: float, filename: str) -> Path | None:
    """Sharp chapter frame: download a ~1.4s 720p clip at time t via yt-dlp (it holds the
    auth that a raw ffmpeg request to the DASH URL lacks, which 403s), then take one frame.
    Gives 1280x720 frames instead of a blurry 360p."""
    import glob
    import os
    import yt_dlp
    from yt_dlp.utils import download_range_func
    ctx.assets.mkdir(parents=True, exist_ok=True)
    out = ctx.assets / filename
    base = str(out.with_suffix(""))
    tmpl = base + ".clip.%(ext)s"
    start = max(t, 0.2)
    opts = {"quiet": True, "no_warnings": True,
            # up to 1440p so small dashboard/table text is legible when you click to zoom
            "format": "bestvideo[height<=1440][ext=mp4]/bestvideo[height<=1440]/bestvideo[height<=1080]/best",
            "download_ranges": download_range_func(None, [(start, start + 1.4)]),
            "force_keyframes_at_cuts": True, "outtmpl": tmpl, "overwrites": True,
            "socket_timeout": 30, "retries": 1}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([watch])
    except Exception:
        return None
    clips = glob.glob(base + ".clip.*")
    if not clips:
        return None
    try:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", clips[0],
                        "-frames:v", "1", "-q:v", "2", "-an", str(out)],
                       timeout=30, capture_output=True, check=True)
        ok = out.exists() and out.stat().st_size > 0
    except Exception:
        ok = False
    finally:
        for c in clips:
            try:
                os.remove(c)
            except OSError:
                pass
    return out if ok else None


def grab_frame(ctx: RunCtx, stream_url: str, headers_blob: str, t: float, filename: str) -> Path | None:
    ctx.assets.mkdir(parents=True, exist_ok=True)
    out = ctx.assets / filename
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    if headers_blob:
        cmd += ["-headers", headers_blob]
    cmd += ["-ss", f"{max(t, 0.5):.1f}", "-i", stream_url, "-frames:v", "1", "-q:v", "2", "-an", str(out)]
    try:
        subprocess.run(cmd, timeout=20, capture_output=True, check=True)
        return out if out.exists() and out.stat().st_size > 0 else None
    except Exception:
        if out.exists():
            out.unlink(missing_ok=True)
        return None


def resolve_channel_id(url: str) -> str | None:
    """Get a channel's UC id. Some channel crawls are very slow via yt-dlp, but
    every channel exposes a fast per-channel Atom feed keyed by this id."""
    m = re.search(r"/channel/(UC[\w-]+)", url)
    if m:
        return m.group(1)
    try:
        r = requests.get(url, headers=UA, timeout=30)
        m = re.search(r'"(?:channelId|externalId)":"(UC[\w-]+)"', r.text) or \
            re.search(r'/channel/(UC[\w-]+)', r.text)
        return m.group(1) if m else None
    except Exception:
        return None


def youtube_candidates(ctx: RunCtx, source: dict) -> list[tuple[str, str]]:
    """Newest videos as (watch_url, published_iso). Prefer the channel Atom feed
    (fast, reliable); fall back to a bounded yt-dlp listing only if needed."""
    import feedparser
    from time import strftime
    cid = resolve_channel_id(source["url"])
    if cid:
        try:
            raw = requests.get(f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}",
                               headers=UA, timeout=30).content
            feed = feedparser.parse(raw)
            cands = []
            for e in feed.entries:
                link = e.get("link")
                pub = strftime("%Y-%m-%d", e["published_parsed"]) if e.get("published_parsed") else ""
                if link:
                    cands.append((link, pub))
            if cands:
                return cands
        except Exception as ex:
            ctx.log(f"youtube: channel feed failed ({ex}); trying slower listing")
    import yt_dlp
    channel = source["url"].rstrip("/")
    listing_url = channel if "/watch" in channel else (
        channel + ("/videos" if not channel.endswith(("/videos", "/streams")) else ""))
    flat = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist",
            "playlist_items": "1-10", "skip_download": True,
            "socket_timeout": 30, "retries": 1, "extractor_retries": 1}
    with yt_dlp.YoutubeDL(flat) as ydl:
        listing = ydl.extract_info(listing_url, download=False)
    entries = listing.get("entries") or ([listing] if listing.get("id") else [])
    return [(f"https://www.youtube.com/watch?v={e['id']}", "") for e in entries if e.get("id")]


def fetch_youtube(ctx: RunCtx, source: dict) -> None:
    import yt_dlp

    candidates = youtube_candidates(ctx, source)
    fresh = [(w, p) for (w, p) in candidates if w not in ctx.seen_urls]
    if not fresh:
        ctx.log("youtube: nothing new")
        return

    full = {"quiet": True, "no_warnings": True, "skip_download": True,
            "socket_timeout": 30, "retries": 2, "extractor_retries": 1}
    accepted = 0
    for watch, pub in fresh:
        if accepted >= MAX_YT_VIDEOS:
            break
        if pub and ctx.too_old(source, pub):
            ctx.log(f"youtube: skipping older-than-{RECENT_DAYS}d video ({pub})")
            continue
        with yt_dlp.YoutubeDL(full) as ydl:
            info = ydl.extract_info(watch, download=False)
        upload = info.get("upload_date") or ""
        upload_iso = f"{upload[:4]}-{upload[4:6]}-{upload[6:]}" if re.fullmatch(r"\d{8}", upload) else pub
        if ctx.too_old(source, upload_iso):
            ctx.log(f"youtube: skipping older-than-{RECENT_DAYS}d video ({upload_iso})")
            continue
        accepted += 1
        write_youtube_item(ctx, source, watch, info)


def write_youtube_item(ctx: RunCtx, source: dict, watch: str, info: dict) -> str | None:
    """Turn one already-extracted video info dict into an inbox item.
    Shared by the channel sweep and the single-link add path."""
    upload = info.get("upload_date") or ""
    upload_iso = f"{upload[:4]}-{upload[4:6]}-{upload[6:]}" if re.fullmatch(r"\d{8}", upload) else ""
    iid = util.item_id(watch, ctx.date)
    images: list[Path] = []
    if info.get("thumbnail"):
        p = download_image(ctx, info["thumbnail"], f"{iid}-thumb.jpg")
        if p:
            images.append(p)
    chapters = info.get("chapters") or []
    chapter_md = ""
    if chapters:
        frames_ok = True  # after one failed grab, stop trying (bounds latency)
        lines = []
        for n, ch in enumerate(chapters[:MAX_CHAPTER_FRAMES], 1):
            start = ch.get("start_time") or 0
            mark = f"{int(start // 60)}:{int(start % 60):02d}"
            line = f"- [{mark}] {ch.get('title', f'chapter {n}')}"
            if frames_ok:
                # grab from INSIDE the chapter (about 40% in, capped), not the opening
                # title/transition, so the frame shows the content being discussed
                nxt = chapters[n]["start_time"] if n < len(chapters) and chapters[n].get("start_time") else start + 40
                grab_t = start + min(max((nxt - start) * 0.4, 2.0), 25.0)
                frame = grab_frame_ytdlp(ctx, watch, grab_t, f"{iid}-ch{n:02d}.jpg")
                if frame:
                    images.append(frame)
                    line += f" (frame: {util.rel_posix(frame)})"
                else:
                    frames_ok = False  # give up on frames for this video, keep the chapter text
            lines.append(line)
        if len(chapters) > MAX_CHAPTER_FRAMES:
            lines.append(f"- ... {len(chapters) - MAX_CHAPTER_FRAMES} more chapters (frames capped)")
        chapter_md = "## Chapters\n" + "\n".join(lines) + "\n\n"
    captions = get_captions(info)
    body = (f"{info.get('description', '').strip()}\n\n{chapter_md}"
            + (f"## Transcript (auto captions)\n\n{captions}\n" if captions
               else "## Transcript\n\n(no captions available)\n"))
    return write_item(ctx, source, url=watch, title=info.get("title", watch), body=body,
                      published=upload_iso or "unknown", images=images, typ="youtube")


# --------------------------- RSS / blogs / page-watch ----------------------

def extract_article(url: str) -> str:
    import trafilatura
    downloaded = trafilatura.fetch_url(url)
    if downloaded is None:
        r = requests.get(url, headers=UA, timeout=60)
        r.raise_for_status()
        downloaded = r.text
    md = trafilatura.extract(downloaded, output_format="markdown",
                             include_images=True, include_links=True, favor_recall=True)
    if md:
        return md
    # readability-style fallback: strip tags, keep text
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(downloaded, "lxml")
    for bad in soup(["script", "style", "nav", "footer", "header", "aside"]):
        bad.decompose()
    return re.sub(r"\n{3,}", "\n\n", soup.get_text("\n")).strip()


def localize_images(ctx: RunCtx, iid: str, md: str, base_url: str) -> tuple[str, list[Path]]:
    from urllib.parse import urljoin
    images: list[Path] = []
    n = 0

    def repl(m: re.Match) -> str:
        nonlocal n
        if n >= MAX_ITEM_IMAGES:
            return m.group(0)
        src = urljoin(base_url, m.group(2))
        ext = Path(src.split("?")[0]).suffix.lower()
        if ext not in (".jpg", ".jpeg", ".png", ".gif", ".webp"):
            return m.group(0)
        n += 1
        p = download_image(ctx, src, f"{iid}-img{n}{ext}")
        if not p:
            return m.group(0)
        images.append(p)
        return f"![{m.group(1)}]({util.rel_posix(p)})"

    md = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)[^)]*\)", repl, md)
    return md, images


def write_article_item(ctx: RunCtx, source: dict, url: str,
                       title: str | None = None, published: str = "unknown") -> str | None:
    """Fetch one article/blog URL into an inbox item. Shared by the single-link
    add path (the RSS sweep keeps its own loop because it carries feed metadata)."""
    iid = util.item_id(url, ctx.date)
    md = extract_article(url)
    md, images = localize_images(ctx, iid, md, url)
    if not title:
        m = re.search(r"^#\s+(.+)$", md, re.M)
        title = m.group(1).strip() if m else url
    return write_item(ctx, source, url=url, title=title, body=md,
                      published=published, images=images, typ=source.get("type", "blog"))


def page_watch(ctx: RunCtx, source: dict) -> None:
    url = source["url"]
    text = extract_article(url)
    if not text:
        ctx.log(f"page-watch: could not extract {url}")
        return
    h = hashlib.sha256(text.encode("utf-8")).hexdigest()
    state = load_state(PAGEWATCH_STATE)
    prev = state.get(url, {})
    if prev.get("hash") == h:
        ctx.log("page-watch: unchanged")
        return
    watch_url = f"{url}#pw-{h[:8]}"
    if watch_url in ctx.seen_urls:
        ctx.log("page-watch: already pulled this version")
        return
    note = "First snapshot of this page." if not prev else "Page changed since the last check; full new snapshot below."
    iid = util.item_id(watch_url, ctx.date)
    md, images = localize_images(ctx, iid, text, url)
    write_item(ctx, source, url=watch_url, title=f"{source['name']} (page update)",
               body=f"*{note}*\n\n{md}", published="unknown", images=images, typ=source.get("type", "rss"))
    state[url] = {"hash": h, "ts": util.now_iso()}
    save_state(PAGEWATCH_STATE, state)


def fetch_rss(ctx: RunCtx, source: dict) -> None:
    import feedparser
    from time import strftime

    r = requests.get(source["url"], headers=UA, timeout=60)
    feed = feedparser.parse(r.content)
    if not feed.entries:
        ctx.log("no feed entries found; falling back to page-watch")
        page_watch(ctx, source)
        return
    fresh = [e for e in feed.entries if e.get("link") and e["link"] not in ctx.seen_urls]
    if not fresh:
        ctx.log("rss: nothing new")
        return
    accepted = 0
    for e in fresh:
        if accepted >= MAX_FEED_ITEMS:
            break
        link = e["link"]
        published = ""
        if e.get("published_parsed"):
            published = strftime("%Y-%m-%d", e["published_parsed"])
        elif e.get("updated_parsed"):
            published = strftime("%Y-%m-%d", e["updated_parsed"])
        if ctx.too_old(source, published):
            ctx.log(f"rss: skipping older-than-{RECENT_DAYS}d entry ({published})")
            continue
        iid = util.item_id(link, ctx.date)
        try:
            md = extract_article(link)
        except Exception as ex:
            ctx.log(f"FAIL extracting {link}: {ex}")
            continue
        md, images = localize_images(ctx, iid, md, link)
        accepted += 1
        write_item(ctx, source, url=link, title=e.get("title", link), body=md,
                   published=published, images=images, typ=source.get("type", "rss"))


# --------------------------- Instagram / X ----------------------------------

def write_social_item(ctx: RunCtx, source: dict, url: str, info: dict, typ: str) -> str | None:
    iid = util.item_id(url, ctx.date)
    images: list[Path] = []
    thumb = info.get("thumbnail") or (info.get("thumbnails") or [{}])[-1].get("url")
    if thumb:
        p = download_image(ctx, thumb, f"{iid}-thumb.jpg")
        if p:
            images.append(p)
    title = (info.get("title") or info.get("description") or url).strip().split("\n")[0][:120]
    body = (info.get("description") or info.get("title") or "(no text)").strip()
    up = info.get("upload_date") or ""
    pub = f"{up[:4]}-{up[4:6]}-{up[6:]}" if re.fullmatch(r"\d{8}", up) else "unknown"
    who = info.get("uploader") or info.get("channel") or source.get("name", "")
    return write_item(ctx, source, url=url, title=f"{who}: {title}" if who else title,
                      body=body, published=pub, images=images, typ=typ)


def fetch_social(ctx: RunCtx, source: dict) -> None:
    """Instagram and X accounts, via yt-dlp with your login cookies. Without a
    cookies file these platforms return nothing, so we skip with an honest note."""
    import yt_dlp
    ck = cookie_opts()
    typ = source.get("type", "x")
    if not ck:
        ctx.log(f"{source['name']}: {typ} needs a cookies file to fetch (see INSTAGRAM-X-SETUP.md); "
                f"until then drop a screenshot or the link into manual-drop\\")
        return
    base = {"quiet": True, "no_warnings": True, "skip_download": True,
            "socket_timeout": 30, "retries": 1, "extractor_retries": 1, **ck}
    flat = {**base, "extract_flat": "in_playlist", "playlist_items": f"1-{MAX_SOCIAL_POSTS}"}
    try:
        with yt_dlp.YoutubeDL(flat) as ydl:
            listing = ydl.extract_info(source["url"], download=False)
    except Exception as ex:
        ctx.log(f"{source['name']}: could not list posts ({ex}); try adding specific post links instead")
        return
    entries = listing.get("entries") or ([listing] if listing.get("id") else [])
    fresh = [e.get("url") or e.get("webpage_url") for e in entries
             if (e.get("url") or e.get("webpage_url")) and (e.get("url") or e.get("webpage_url")) not in ctx.seen_urls]
    if not fresh:
        ctx.log(f"{typ}: nothing new")
        return
    for url in fresh[:MAX_SOCIAL_POSTS]:
        try:
            with yt_dlp.YoutubeDL(base) as ydl:
                info = ydl.extract_info(url, download=False)
            write_social_item(ctx, source, url, info, typ)
        except Exception as ex:
            ctx.log(f"FAIL {typ} post {url}: {ex}")


# --------------------------- GitHub -----------------------------------------

def fetch_github(ctx: RunCtx, source: dict) -> None:
    m = re.search(r"github\.com/([^/]+)/([^/\s]+)", source["url"])
    if not m:
        ctx.log(f"FAIL: cannot parse owner/repo from {source['url']}")
        return
    owner, repo = m.group(1), m.group(2).removesuffix(".git")
    api = f"https://api.github.com/repos/{owner}/{repo}"
    gh_headers = {"Accept": "application/vnd.github+json", **UA}

    # releases
    try:
        rels = requests.get(f"{api}/releases?per_page=5", headers=gh_headers, timeout=60).json()
        if isinstance(rels, dict):  # API error shape
            raise RuntimeError(rels.get("message", "github api error"))
        new = [r_ for r_ in rels if r_.get("html_url") and r_["html_url"] not in ctx.seen_urls
               and not ctx.too_old(source, (r_.get("published_at") or "")[:10])]
        for rel in reversed(new):  # oldest first so ranks read naturally
            title = f"{owner}/{repo} release: {rel.get('name') or rel.get('tag_name')}"
            body = rel.get("body") or "(no release notes)"
            write_item(ctx, source, url=rel["html_url"], title=title,
                       body=body, published=(rel.get("published_at") or "")[:10],
                       images=[], typ="github")
        if not new:
            ctx.log("github releases: nothing new")
    except Exception as ex:
        ctx.log(f"FAIL releases {owner}/{repo}: {ex}")

    # README change detection
    try:
        readme = requests.get(f"{api}/readme", headers=gh_headers, timeout=60).json()
        content = base64.b64decode(readme.get("content", "")).decode("utf-8", errors="replace")
        h = hashlib.sha256(content.encode("utf-8")).hexdigest()
        state = load_state(GITHUB_STATE)
        key = f"{owner}/{repo}"
        prev_hash = state.get(key, {}).get("readme_hash")
        store = README_STORE / f"{util.slugify(key)}.md"
        if prev_hash == h:
            ctx.log("github readme: unchanged")
        else:
            if prev_hash is None:
                ctx.log("github readme: first snapshot stored (diffs start next run)")
            else:
                old = util.read_text(store)
                diff = list(difflib.unified_diff(old.splitlines(), content.splitlines(),
                                                 "README (before)", "README (after)", lineterm=""))[:200]
                url = f"https://github.com/{owner}/{repo}#readme-{h[:8]}"
                write_item(ctx, source, url=url, title=f"{owner}/{repo} README changed",
                           body="```diff\n" + "\n".join(diff) + "\n```",
                           published=ctx.date, images=[], typ="github")
            util.write_text(store, content)
            state[key] = {"readme_hash": h, "ts": util.now_iso()}
            save_state(GITHUB_STATE, state)
    except Exception as ex:
        ctx.log(f"FAIL readme {owner}/{repo}: {ex}")


# --------------------------- manual drop ------------------------------------

def sweep_manual_drop(ctx: RunCtx) -> None:
    files = [p for p in util.MANUAL.iterdir() if p.is_file()] if util.MANUAL.exists() else []
    if not files:
        return
    source = {"name": "manual-drop"}
    for f in files:
        pseudo_url = f"manual-drop/{f.name}"
        if pseudo_url in ctx.seen_urls:
            continue
        iid = util.item_id(pseudo_url, ctx.date)
        images: list[Path] = []
        if f.suffix.lower() in (".jpg", ".jpeg", ".png", ".gif", ".webp"):
            ctx.assets.mkdir(parents=True, exist_ok=True)
            dest = ctx.assets / f"{iid}{f.suffix.lower()}"
            shutil.move(str(f), dest)
            images.append(dest)
            body = f"Manually dropped image.\n\n![{f.name}]({util.rel_posix(dest)})"
        elif f.suffix.lower() in (".txt", ".md", ".url"):
            body = f.read_text(encoding="utf-8", errors="replace")
            dest_dir = ctx.day_dir / "manual"
            dest_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), dest_dir / f.name)
        else:
            dest_dir = ctx.day_dir / "manual"
            dest_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), dest_dir / f.name)
            body = f"Manually dropped file `{f.name}` (unrecognized type, filed as-is)."
        write_item(ctx, source, url=pseudo_url, title=f"Manual drop: {f.name}",
                   body=body, published=ctx.date, images=images, typ="manual")
    ctx.log(f"manual-drop: swept {len(files)} file(s)")


# --------------------------- main -------------------------------------------

FETCHERS = {"youtube": fetch_youtube, "rss": fetch_rss, "blog": fetch_rss,
            "github": fetch_github, "x": fetch_social, "instagram": fetch_social}


def main() -> int:
    ap = argparse.ArgumentParser(description="Manara fetch stage (no LLM)")
    ap.add_argument("--scheduled", action="store_true",
                    help="identical behavior; reserved hook for a future scheduled fetch")
    ap.add_argument("--only", default=None,
                    help="fetch only sources whose name contains this text (case-insensitive)")
    ap.add_argument("--worker", action="store_true",
                    help="internal: run the selected sources in-process (the full sweep spawns one per source)")
    args = ap.parse_args()

    date = util.today()
    ctx = RunCtx(date)
    print(f"[manara fetch] {date} ({'scheduled' if args.scheduled else 'button'} run)")

    cfg = yaml.safe_load(util.read_text(util.ROOT / "sources.yaml")) or {}
    sources = cfg.get("sources") or []
    if not sources:
        print("  sources.yaml has no sources; nothing to fetch")

    if args.only:
        sources = [s for s in sources if args.only.lower() in s.get("name", "").lower()]
        print(f"  --only '{args.only}': {len(sources)} source(s) selected")
    ordered = sorted(sources, key=lambda s: s.get("priority", 2))

    def usable(source: dict) -> bool:
        typ = source.get("type", "")
        if typ not in FETCHERS:
            ctx.log(f"{source.get('name', '?')}: unknown type '{typ}'; skipping")
            return False
        return True

    if args.worker or args.only:
        # in-process: used internally per source, and for manual single-source tests
        for source in ordered:
            if not usable(source):
                continue
            print(f"[source] {source['name']} ({source['type']})")
            try:
                FETCHERS[source["type"]](ctx, source)
            except Exception as ex:
                ctx.log(f"FAIL {source['name']}: {ex}")
                ctx.log("  " + traceback.format_exc(limit=2).strip().replace("\n", " | "))
        if args.worker:
            return 0  # the parent sweep writes the log and sweeps manual-drop
    else:
        # full sweep: each source runs in its own bounded subprocess so a slow or
        # stuck source is skipped after SOURCE_TIMEOUT instead of freezing the run
        before = len(util.load_jsonl(util.PULLS))
        self_path = str(Path(__file__).resolve())
        for source in ordered:
            if not usable(source):
                continue
            name = source["name"]
            print(f"[source] {name} ({source['type']})")
            try:
                proc = subprocess.run(
                    [sys.executable, self_path, "--only", name, "--worker"],
                    capture_output=True, text=True, encoding="utf-8",
                    errors="replace", timeout=SOURCE_TIMEOUT)
                for line in (proc.stdout or "").splitlines():
                    s = line.strip()
                    if not s or s.startswith("[manara fetch]") or "source(s) selected" in s:
                        continue
                    print("  " + s)
                    ctx.log_lines.append(s)
                if proc.stderr and proc.stderr.strip():
                    ctx.log(f"{name}: {proc.stderr.strip()[:200]}")
            except subprocess.TimeoutExpired:
                msg = f"FAIL {name}: no response within {SOURCE_TIMEOUT}s, skipped so it cannot stall the run"
                print("  " + msg)
                ctx.log(msg)
        ctx.new_items = len(util.load_jsonl(util.PULLS)) - before
        try:
            sweep_manual_drop(ctx)
        except Exception as ex:
            ctx.log(f"FAIL manual-drop sweep: {ex}")

    log_path = ctx.day_dir / "FETCH-LOG.md"
    entry = f"\n## Run {util.now_iso()}\n" + "\n".join(f"- {l}" for l in ctx.log_lines) + \
            f"\n- **total new items this run: {ctx.new_items}**\n"
    util.write_text(log_path, util.read_text(log_path) + entry)
    print(f"[manara fetch] done: {ctx.new_items} new item(s); log: {log_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
