# Technical Architecture

## 🏗️ Overview

```
GitHub Actions (schedule or manual)
        │
        ▼
    watcher.py ──── reads ────► sip.elfak.ni.ac.rs
        │    └───── posts ────► Discord webhook
        ▼
    state.json ──── committed and pushed by the workflow
```

Everything is in one script. Dependencies: `httpx` (HTTP), `selectolax` (HTML parsing) and `tzdata` (time zone data where the system has none).

## 🔄 Run flow

1. **Load state.** A missing file means a first run. A damaged file stops the run without posting.
2. **Collect URLs** from the home page and each category in `WATCHED_CATEGORIES`, one request at a time, first page only. A URL found on several pages is handled once.
3. **Parse new articles**, pausing 0.5 s between fetches.
4. **Filter** out articles dated before `CUTOFF_DATE`; they are recorded as seen. Undated articles are kept.
5. **Merge duplicates** with an identical title and full text.
6. **Post** oldest first, pausing 2 s between messages. `state.json` is saved after every accepted message.
7. **Report.** The exit code is 1 if anything failed.

On a first run only the `MAX_INITIAL_POSTS` newest dated articles are posted and all others are recorded as seen.

## 🧩 Parsing

| Item | Source |
| --- | --- |
| Title | `.section-heading` heading, then `h1`, `h2`, meta tags |
| Date | `.col-lg-4.text-right`, then meta tags, `time` and date-like classes |
| Body | first of `.col-md-9 .col-lg-12`, `.col-lg-12`, `.col-md-9`, `article`, `.entry-content`, `main` with text |
| Image | first image in the body container |
| Category | slug in the article URL (`/article/<slug>/...`) |

Dates look like `Пон, 24. Нов, 2025. у 13:52`; numeric (`24.11.2025.`) and ISO 8601 forms are also accepted. Times are in `Europe/Belgrade`, including summer time.

### HTML to Markdown

The body is walked once in document order. Text is collected as runs, each knowing whether it is bold and which link it belongs to, and each line is rendered from its runs. Unknown elements are walked into, never skipped.

| HTML | Discord |
| --- | --- |
| `strong`, `b`, headings | `**bold**`, with neighbouring pieces merged |
| link | `[text](url)` |
| link whose text is a URL | the bare target URL (Discord won't mask a URL with a URL) |
| e-mail link | the address, or `text (address)` |
| link containing only an icon | the bare URL |
| "read more" link (`Opširnije` and similar) | dropped |
| table | one line per row, cells separated by `\|` |
| list item | `• item` |
| `br` | space |

## 💬 Discord delivery

| Response | Action |
| --- | --- |
| success | record the article as seen |
| 429 | wait as told, try again (up to 4 tries) |
| 5xx or connection failure | back off, try again (up to 4 tries) |
| no answer after sending | leave for the next run |
| 400 | send a title-and-link version instead |
| 401, 403, 404 | stop sending; the webhook is wrong or gone |

Anything not recorded as seen is tried again on the next run. An article page answering 404 or 410 is retried while it stays listed, without failing the run.

Descriptions over 4096 characters are cut at a paragraph, line or word boundary, never inside a link, and end with a note pointing to the article.

## 💾 State

```json
{
  "seen_urls": ["https://sip.elfak.ni.ac.rs/article/nastava/example"],
  "last_checked": "2026-12-04T22:14:16+00:00"
}
```

The file is written to a temporary file first and then swapped in. `last_checked` is the time of the last save, so it changes only when something new was handled.

## ⚙️ Workflow

- Scheduled at 07:17, 11:17 and 15:17 UTC, plus manual runs. GitHub may start scheduled runs hours late or occasionally fail to assign a runner; the next slot picks up the work.
- A `concurrency` group allows one run at a time, and checkout takes the latest branch tip so a queued run sees the newest state.
- The commit step runs even if the scraper failed or was cancelled, and retries the push after a rebase.
- If `state.json` still can't be pushed, the run fails and the next one posts those articles again.

## 🔒 Notes

- The webhook URL is read from the `DISCORD_WEBHOOK` environment variable, supplied by a GitHub secret.
- Articles edited in place keep their URL and are not announced again.
