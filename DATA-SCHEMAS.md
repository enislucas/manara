# MANARA DATA SCHEMAS (the self-learning repository contract)

All JSONL rows share one standard shape: `id`, `ts` (ISO 8601 local time with offset), `agent:"manara"` where the stream crosses agents, `tags` (tier list), `pii` (bool). One JSON object per line, UTF-8, append-only. Writers use a single append helper (util.py) so no stream ever diverges in shape.

## data\pulls.jsonl (writer: fetch.py, one row per fetched item)
```json
{"id":"m-20260708-ab12cd34ef","ts":"2026-07-08T21:40:00+02:00","agent":"manara","source":"AI Explained","type":"youtube","url":"https://...","title":"...","chars":48210,"images":["inbox/2026-07-08/assets/m-20260708-ab12cd34ef-thumb.jpg"],"tags":["open"],"pii":false}
```
- `id`: `m-YYYYMMDD-<sha256(url)[:10]>`; the dedupe key is the pair (url, date) which the id encodes.
- `type`: youtube | rss | blog | github | manual.
- `chars`: length of the extracted markdown body. `images`: repo-relative forward-slash paths.
- Manual-drop items get `type:"manual"` and `url:"manual-drop"` plus the original filename in `title` when no better metadata exists.

## data\brief-items.jsonl (writer: brief.py, one row per ranked item in a shipped brief)
```json
{"id":"bi-20260708-01","ts":"...","agent":"manara","brief_date":"2026-07-08","item_id":"m-20260708-ab12cd34ef","rank":1,"section":"arabic","why_included":"...","applies_to":["My study agent"],"tags":["open"],"pii":false}
```
- Parsed from the brief's ```manara-items``` fence. `section` vocabulary: model | arabic | agents | tooling | security | hardware | business | scene.
- Append-only with one exception: re-shipping a brief for the same date replaces that date's rows, so the stream always reflects shipped briefs as they stand and source scores never double-count.
- `applies_to` values are roster names from my-context.md (bold entries). Empty list allowed only for section "scene".

## data\reads.jsonl (writer: the viewer server, from browser events)
```json
{"id":"r-20260708-214501-3f2a","ts":"...","brief_date":"2026-07-08","event":"open","item_id":null,"dwell_s":null}
```
- `event`: open (brief page loaded) | expand (item unfolded, item_id set) | close (page hidden/unloaded, dwell_s = whole-page seconds, best effort).
- Dwell is measured client-side via the Page Visibility API; missing measurements stay null, never estimated.

## data\feedback.jsonl (writer: the viewer server, on form submit)
```json
{"id":"f-20260708-214955-9c1b","ts":"...","brief_date":"2026-07-08","item_id":"m-20260708-ab12cd34ef","verdict":"wrong-mapping","rating":null,"text":"this belongs to my study agent, not the writing one","tags":["open"],"pii":false}
```
- Per-item rows: `verdict` one of useful | noise | act | wrong-mapping; `rating` null; `text` = the user's optional comment for that item.
- Per-brief row (exactly one per submit): `item_id` null, `verdict` null, `rating` 1..5, `text` = the user's free-text field.
- Tier rule (harvest.py re-screens on parse; the viewer applies the same rule at write time): if `text` matches the sensitive screen (person names beyond public figures, money amounts, phone/email patterns), `tags:["sensitive"]`. Unknown leans sensitive. Sensitive rows never leave this machine.

## data\actions.jsonl (writer: harvest.py and the deep-dive template)
```json
{"id":"a-20260708-215301-77aa","ts":"...","item_id":"m-20260708-ab12cd34ef","action":"deep-dive","note":"ran deep-dive B3, led to gateway provider swap"}
```
- `action`: deep-dive | plan-change | dismissed. `verdict:"act"` feedback auto-creates a pending deep-dive suggestion row (action "deep-dive", note "suggested by feedback") so the corpus links opinion to follow-through.

## data\source-scores.json (writer: harvest.py, recomputed weekly, whole-file rewrite)
```json
{"computed_at":"...","window_days":9999,"sources":{"AI Explained":{"pulls":12,"briefed":8,"useful":5,"act":2,"noise":1,"wrong_mapping":0,"score":0.71}}}
```
- score = (useful + 2*act - noise - wrong_mapping) / max(briefed,1), clamped to [-1,1]. Simple on purpose; a smarter scorer can inherit and replace it later.

## data\lessons.md (writer: harvest.py, append-only numbered ledger)
```
## Lesson 3 (2026-07-15, from m-20260714-...)
The user marked the mapping to the writing agent wrong: model-release news about Arabic TTS belongs to the study agent.
Rule going forward: TTS and ASR items map to the study agent unless the item is explicitly about text generation.
```
- One lesson per wrong-mapping verdict and per correction found in free text. brief.py injects the whole file into every brief prompt.

## briefs\ (human-readable layer)
- `BRIEF-YYYY-MM-DD.md`: the shipped brief, machine fence included (viewer hides it when rendering).
- `FEEDBACK-YYYY-MM-DD.md`: exactly what the user wrote, human-readable, written on submit (verdicts + comments + rating + free text). Appended to if they submit twice the same day.

## The feedback form (viewer, end of every brief)
Per ranked item (B1..Bn), one row of four toggle buttons plus an optional one-line comment:
- `useful` (this earned its place) - `noise` (should not have been in the brief) - `act` (I want to act on this; suggests a deep dive) - `wrong mapping` (the applies-to-your-projects link is wrong).
Per brief, at the bottom: a 1 to 5 rating (five buttons) and one free-text box ("anything you want the next brief to know").
Submit = one POST /feedback with the whole form; the server writes FEEDBACK-YYYY-MM-DD.md and appends feedback.jsonl rows (per-item rows only for items the user actually touched).

## Deterministic gates
- Fetch gate (fetch.py): every item must carry complete frontmatter; malformed items land in FETCH-LOG.md, never in the inbox.
- Brief gate (brief.py, after claude returns): the manara-items fence parses, every B-number in the fence has a matching heading, at least one row has non-empty applies_to, and every inline image path resolves to a real file. Fail = the brief is saved to briefs\failed\ for inspection and the viewer shows the honest error, never a broken brief.
- Harvest gate (harvest.py): unknown verdict values or malformed rows are quarantined to data\quarantine.jsonl, never silently dropped.
