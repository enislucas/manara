# Fetching Instagram and X (one-time setup, about 3 minutes)

Instagram and X (Twitter) now hide most posts from anyone who is not logged in, so a fetcher has to present your login. yt-dlp can do this, but it needs your browser cookies in a file. Reading them straight out of a running Edge or Chrome does not work anymore, because the browser encrypts its cookie store. The reliable way is to export a `cookies.txt` once. After that, Instagram and X behave like any other source.

## Steps

- [ ] 1. Install a cookies-export extension in the browser where you are logged into Instagram and X. A common free one is "Get cookies.txt LOCALLY" (Chrome and Edge). Any extension that exports in the Netscape cookies.txt format works.

  ✅ You should see: the extension icon appear near your address bar.

- [ ] 2. Open `instagram.com` (logged in), click the extension, and export. Do the same on `x.com`. If the extension can export all sites at once, that is fine too.

  ✅ You should see: a downloaded file, usually named `cookies.txt` or similar.

- [ ] 3. Save the file as `cookies.txt` in the repo root (the same folder as this file). If you exported two files, paste both accounts' cookies into one `cookies.txt`.

  ✅ You should see: `cookies.txt` sitting next to this file. `config.yaml` already points `cookies_file` at it.

- [ ] 4. Add your accounts as normal sources in the app's Sources tab, choosing type `x` or `instagram`:

  ```
    - name: Some AI account
      type: x
      url: https://x.com/theirhandle
    - name: Some reels account
      type: instagram
      url: https://www.instagram.com/theirhandle/
  ```

  ✅ You should see: them listed in Sources. On the next fetch, Manara pulls their newest posts (text and thumbnail) into the inbox.

## Honest limits

- **Cookies expire.** When Instagram or X starts returning nothing again, re-export `cookies.txt`. That is the whole maintenance.
- **Instagram profile listing is fragile.** yt-dlp's Instagram profile extractor breaks from time to time. If a whole account will not list, add specific post links instead (the Add tab, paste a reel or post URL); single posts are more reliable than whole-profile listing.
- **X profile listing** is generally steadier than Instagram, but a single post link always works best.
- **Nothing leaves your machine.** The cookies file stays local; it is only handed to yt-dlp on your PC. Treat it like a password (it is a login), so do not share the folder's `cookies.txt`. It is already kept out of git.
- If you would rather not set this up, Instagram and X still work the manual way: drop a screenshot or the link text into `manual-drop\` and it rides into the next brief.
