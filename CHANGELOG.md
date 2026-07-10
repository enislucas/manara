# Manara changelog (the wave history)

The version lives in `app.py` (`APP_VERSION`) and shows in the sidebar. Bump it one whole number per feature wave, and add the wave here in plain words. Built July 2026, from zero to the public v7 in four days.

## v7 — the public release (2026-07-11)
- Manara goes public on GitHub. Fresh history; nothing personal ships.
- Privacy by construction: the sensitive-names screen loads from a gitignored `private-names.txt`, cookies and all runtime data (briefs, threads, facts, ledgers) are gitignored, and the app makes zero AI or network calls of its own.
- New docs for strangers: `README.md`, `docs/GUIDE.html` (the lazy five-minute guide), and `GUIDE-SESSION.md` (teaches a Claude session to onboard a new user).
- Seeds in the box: a starter watch-list, one example curiosity, an example `my-context.md`, scored source recommendations.

## v6 — the judgment layer (2026-07-10 to 07-11)
- **Deep dives** ("Video brief + Implementation"): every dropped link or idea becomes its own researched card, a dense box brief plus an honest applies-to-your-projects read. Backlog import turns a saved-links file into cards without ever touching the file.
- **The unified Check**: every button queues its request to `PENDING.md` + `data/requests.jsonl`; one word in Claude Code performs everything queued, that day or any later day.
- **The permanent link ledger**: `LINKS.md` + `data/links-ledger.jsonl`, append-only by construction. A pasted link is never deleted, by anything.
- **Verdicts**: a researched deep dive waits for your approve (stays) or deny (hidden, link kept). Verdicts are logged as training data.
- Readability wave: presentable full-sentence voice, short paragraphs, bullets, bold anchors, command chips, generous spacing, click-a-grade-for-why on source scores.

## v5 — the watchtower grows (2026-07-09 to 07-10)
- Curiosities: standing questions hunted across the whole web on every go, findings logged over time.
- Ctrl+K command palette (glowing-bubble design).
- 24 curated source recommendations with one-click add; all sources honestly scored on credibility, accuracy, relevance, and speed (auto-assessed, no button).
- De-duplication reader (no repeated stories; genuine updates get an "Update:" prefix), sharper mid-chapter video frames with real-vision curation, git auto-save, official-post = maximum corroboration.

## v4 — library + corroboration (2026-07-09)
- The Library: individual saved facts, categorized on two axes at once (project it helps × what it is), with delete.
- Corroboration: same story across sources folds into one item with *(author)* citations and an honest one-origin warning.

## v3 — threads (2026-07-09)
- Threads: your own connections and questions on brief items, answered honestly on "follow up", continuing across sessions. Your words exported as training data.

## v2 — the desktop app (2026-07-08 to 07-09)
- Real pywebview desktop window (Edge WebView2), cyberpunk purple-blue theme, neon-lighthouse logo, sources managed in-app, opens maximized, single-instance, desktop shortcut.

## v1 — the pipeline (2026-07-08)
- fetch (yt-dlp, RSS, trafilatura, no LLM) → brief (one `claude -p` call on the subscription, chain-of-density prompt, three-part frame, confidence tags) → read + feedback loop. Files as the only memory: JSONL + Markdown, no vector DB.
