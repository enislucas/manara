# ASSESS.md — assess a source when the user says "assess"

Triggered when `ASSESS-REQUEST.md` exists in this folder (the user pressed "assess" on a recommendation) and they say **assess** in Claude Code. This is an AI step; it runs on the user's subscription. Work only inside this repo folder. Keep wording plain.

## Steps

1. Read `ASSESS-REQUEST.md`. Each line is `- name | type | url`.

2. For each queued source, fetch a small sample so you judge from real output, not reputation:
   ```
   python addlink.py <url>
   ```
   (For a channel or feed this pulls its newest items into today's inbox. That is the sample. It does not add it to sources.yaml.) Read the sample items in `inbox\<date>\`.

3. Judge the source on four dimensions, grounded in the sample and in `my-context.md`. Each is `high`, `medium`, or `low`:
   - **credibility**: reliable and non-hype, or a clickbait/farm source? Popularity is not credibility.
   - **accuracy**: does it get numbers and names right, and cite primary sources?
   - **relevance**: how much does it actually touch the user's projects as described in `my-context.md`?
   - **speed**: how fast does it convey the signal, high density and low fluff, or padded?
   Be honest. A popular hype channel gets low credibility. Say plainly if the sample was too thin to judge.

4. Write one row per source to the assessments file (this is what the app shows on the card). The `why` object is required: one concrete sentence per axis explaining why that grade was earned (the user reads it when they click the grade chip). Full sentences, capital first letter, period at the end, no em dashes:
   ```
   python -c "import util; util.append_jsonl(util.DATA/'source-assessments.jsonl', {'ts': util.now_iso(), 'url': '<url>', 'name': '<name>', 'credibility': 'high|medium|low', 'accuracy': '...', 'relevance': '...', 'speed': '...', 'verdict': 'keep|maybe|skip', 'note': '<one honest line>', 'why': {'credibility': '<why that grade>', 'accuracy': '<why>', 'relevance': '<why>', 'speed': '<why>'}})"
   ```

5. Archive the request: move `ASSESS-REQUEST.md` into `data\assess-log\` with the date.

6. Tell the user in one or two lines which sources you would keep, maybe, or skip. They see the four scores on the recommendation cards in the Sources tab and can add the good ones with one click.

## Rules
- Judge from the fetched sample plus the user's project map, not from fame.
- Honest scores only; a low score is useful. No spending, no accounts.
