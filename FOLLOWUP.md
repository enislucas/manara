# FOLLOWUP.md — what Claude Code does when the user says "follow up"

This routine answers the threads the user raised in the app (their own connections and questions about brief items). It runs on the user's Claude Code subscription and is the only step that uses the AI. It is triggered when a fresh `FOLLOWUP-REQUEST.md` exists in this folder (the app's "Prepare follow-up" wrote it) and the user says follow up. Work only inside this repo folder plus reading the user's context files. Keep all wording plain.

## Steps

1. **List the open threads.** Run `python threads.py list` (shows every thread with status open or continued). If there are none, tell the user there is nothing waiting.

2. **Go through them one by one.** For each open or continued thread, open its file in `threads\<id>.md` and:
   - Read the frozen Source block (the item is snapshotted there, so you do not need the live brief) and read the whole thread so far.
   - Load the user's context: `data\project-map.md` and `my-context.md`. If the thread names a specific file, read that file too.
   - Engage the thought honestly. This is the important part: you are answering THE USER'S idea, so do not just agree.
     - If the connection is right, build on it and say exactly where it lands (cite a specific file and heading from the project map).
     - If it is partly right, say which part holds and which does not.
     - If it does not hold, say so plainly and why. Honesty over agreement is the house rule; a flattering answer trains a useless agent.
     - If it is a question, answer it grounded in the frozen item and the user's files, and flag what is uncertain.
   - Decide a verdict: `holds-up`, `partial`, or `does-not-hold`.
   - Write the answer back into the thread by piping it to the CLI (this stamps authorship and sets status to answered):
     ```
     python threads.py answer <thread-id> --model <the model you are> --verdict <holds-up|partial|does-not-hold>
     ```
     Send the answer text on stdin. Keep it plain and specific: numbers and file names, not vibes. End with one concrete smallest-next-step when there is a real one (for example, a one-line note to add to a specific file), and say "no action needed" when there is not.

3. **If the outcome is a change to the user's plans**, do not edit their files. Write it as a short proposal into `proposals\` (create the folder) naming the one edit, for the user's sign-off.

4. **Refresh the exports and index.** Run `python threadexport.py` (rebuilds the training data made only of the user's own words) and `python threads.py index`.

5. **Archive the request.** Move `FOLLOWUP-REQUEST.md` into `data\followup-log\` with the date.

6. **Tell the user** in one or two plain lines how many threads you answered and whether any need their eye. They read the answers in the app's Threads tab and can reply to continue any of them; a reply sets the thread back to waiting, and the next follow-up re-engages it.

## Rules
- The only AI work is your answers. `threads.py` and `threadexport.py` are plain Python.
- Answer the idea, do not flatter it. The verdict must be honest.
- The frozen Source block is the truth for the item, even if the live brief has since regenerated.
- No spending, no accounts, no outbound anything. Proposals go to the user; they sign off.
