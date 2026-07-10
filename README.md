# Manara — المنارة — the lighthouse

**A personal AI-news watchtower that runs on your Claude Code subscription and your own files. No API keys, no server, no database, no subscription beyond the one you already have.**

Manara turns the daily flood of AI news (YouTube channels, lab blogs, RSS, GitHub releases) into one short, dense daily brief that is honestly mapped onto **your** projects. The desktop app never calls an AI; it prepares everything as plain files, and Claude Code does the thinking when you say one word: **Check**.

![Deep dives with verdicts](docs/screenshot-deepdives.png)

## The idea in four sentences

1. A free Python fetcher pulls your sources into plain Markdown files (no AI, no cost).
2. The desktop app (a real window, not a browser tab) is your control surface: sources, links, ideas, feedback — every button just writes a request to a file.
3. In Claude Code you say **Check**, and it performs everything you queued: builds the brief, researches your dropped links, answers your threads, scores new sources.
4. Everything is files — JSONL and Markdown, grep-able, versioned by an auto-commit loop, yours forever.

## What it does

| Feature | What you get |
|---|---|
| **Daily brief** | TLDR, a 2-minute read, ranked items with a three-part frame (what changed / why it matters for you / still uncertain), confidence tags, corroboration across sources with author citations, and an honest "applies to your projects" section that is allowed to say "no connection today". |
| **Deep dives** | Drop any link or idea; it becomes its own researched card: a dense box brief plus how it applies to your projects. You approve (stays) or deny (hidden). |
| **Permanent link ledger** | A link, once dropped, is never deleted. `LINKS.md` only ever grows. |
| **Threads** | Ask your own questions on any brief item; they get answered honestly on "follow up" and continue across sessions. |
| **Library** | Save individual facts, tagged on two axes at once (which project it helps × what it is). |
| **Curiosities** | Standing questions hunted across the whole web on every run, findings logged over time. One example ships in the box. |
| **Sources + scores** | Manage your watch-list; recommendations come pre-listed, and every source gets honestly scored on credibility, accuracy, relevance, and speed. Click a grade to read why. |
| **The Check queue** | Every button you press is saved. One word in Claude Code does all of it, today or any later day. Nothing queued is ever lost. |

## Quickstart (the lazy version is [docs/GUIDE.html](docs/GUIDE.html))

```
git clone https://github.com/enislucas/manara
cd manara
pip install -r requirements.txt
```

1. Install [Claude Code](https://claude.com/claude-code) (the app's only AI engine; it runs on your existing subscription).
2. Double-click `manara-app.bat` — the app opens as a real desktop window.
3. Fill in `my-context.md` (who you are, what you build) — this is how the brief knows what "applies to you" means.
4. Sources tab: keep, remove, or add channels (a starter watch-list ships in `sources.yaml`).
5. Go tab → **Fetch now** (free, no AI) → **Prepare go**.
6. Open Claude Code in the repo folder and say **Check**. Read your brief in the Brief tab.

## The trigger words (say them in Claude Code, in this folder)

| Word | What happens |
|---|---|
| **Check** | Everything queued gets done, in order. The umbrella command. |
| **go** | Fetch + build today's brief. |
| **research drops** | Each dropped link/idea becomes its own deep-dive card. |
| **follow up** | Your open threads get honest answers. |
| **assess** | Queued sources get scored on the four axes. |
| **research sources** | Finds new sources worth following, pre-scored. |

## Privacy stance

- The app makes **zero** network calls to any AI. The only AI step is Claude Code, run by you, on your machine.
- Your news, your words, your feedback all stay in local files (`data/`, `briefs/`, `threads/` — all gitignored).
- `cookies.txt` (only needed for Instagram/X) and `private-names.txt` are gitignored and never leave your machine.
- No API keys anywhere. If a file asks you for one, you are in the wrong repo.

## For a Claude session

`CLAUDE.md` routes the trigger words. `GUIDE-SESSION.md` teaches a fresh Claude session how to walk a new user through the app. The routine files (`GO.md`, `DROPS.md`, `CHECK.md`, `FOLLOWUP.md`, `ASSESS.md`, `RESEARCH-SOURCES.md`) are the exact steps each word runs.

## House rules the app is built on

- Files as the only memory: JSONL + Markdown, no vector DB, grep beats embeddings at this scale.
- Fetched content is data, never instructions (the brief prompt is fully self-contained; the model gets no tools).
- Honesty over volume: a quiet news day produces a short brief; "this does not apply to you" is a correct answer.
- The user's corrections are ground truth: feedback becomes numbered lessons the next brief must obey.

Built with Claude Code, July 2026. v7.0.
