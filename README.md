# 🤖 SIP Elfak Bot

Scraper and Discord notifier for [SIP Elfak](https://sip.elfak.ni.ac.rs/). A scheduled GitHub Action looks for new announcements and posts each one to a Discord channel through a webhook.

## 🎯 Features

- **Rich Discord embeds** with the article text, bold, lists, clickable links and table rows
- **Tracks what was posted** in `state.json`, committed back to the repo
- **Retries**: an article that couldn't be fetched or posted is tried again on the next run
- **Visible failures**: the run fails if a page or a post fails, or if a listing page has no article links
- **Quiet first run**: without a state file only the 3 newest articles are posted

## 📋 Requirements

- Python 3.11+
- Discord webhook URL
- GitHub repository with Actions enabled

## 🚀 Setup

See [QUICKSTART.md](QUICKSTART.md). In short: add your webhook URL as a repository secret named `DISCORD_WEBHOOK`, then enable Actions.

The workflow in [.github/workflows/sip.yml](.github/workflows/sip.yml) is scheduled for 07:17, 11:17 and 15:17 UTC and can also be started from the Actions tab. GitHub often starts scheduled runs late, sometimes by hours.

## 🧪 Running locally

A run posts to whatever webhook you give it and updates `state.json`, so use a test channel.

```bash
pip install -r requirements.txt
export DISCORD_WEBHOOK="your-webhook-url-here"
python watcher.py
```

On Windows (PowerShell):

```powershell
pip install -r requirements.txt
$env:DISCORD_WEBHOOK = "your-webhook-url-here"
python watcher.py
```

## 🛡️ How it works

1. Reads the home page and 11 category pages (first page of each) and collects `/article/` links
2. Skips URLs already listed in `state.json`
3. Fetches each new article and extracts its title, date, image and body
4. Drops articles dated before 1 December 2025
5. Merges articles whose title and full text are identical
6. Posts the rest oldest first, recording each one as soon as Discord accepts it

The category shown in Discord comes from the article's URL. Details are in [ARCHITECTURE.md](ARCHITECTURE.md), and the message format is in [DISCORD_EXAMPLE.md](DISCORD_EXAMPLE.md).

## 🔧 Configuration

Constants at the top of `watcher.py`:

| Constant | Meaning |
| --- | --- |
| `WATCHED_CATEGORIES` | Category listings scanned besides the home page |
| `CATEGORY_NAMES` | Names shown in Discord for each category |
| `CUTOFF_DATE` | Older articles are never posted |
| `MAX_INITIAL_POSTS` | Articles posted when there is no state yet |
| `RATE_LIMIT_SLEEP` | Pause between article fetches |
| `DISCORD_SEND_DELAY` | Pause between Discord posts |
| `DISCORD_MAX_ATTEMPTS` | Tries per message on rate limits and server errors |

## 📁 Files

- **`watcher.py`** - Main scraper script
- **`requirements.txt`** - Python dependencies
- **`state.json`** - URLs already handled (updated by the workflow)
- **`.github/workflows/sip.yml`** - GitHub Actions workflow

## 🐛 Troubleshooting

- **A run is red.** The end of its log lists each problem. Posts that succeeded are still recorded.
- **"Cannot read state.json".** The file is damaged, and the bot stops so it doesn't repost old articles. Restore it from git history.
- **A long article is cut off.** Discord limits an embed to 4096 characters. Very large tables (exam timetables, course link lists) end with a note pointing to the article.
- **An edited article wasn't posted again.** Articles are tracked by URL, so edits in place are not announced.
- **Missing articles.** Only articles dated from 1 December 2025 onwards are posted, and only the first page of each listing is read.

## 📝 License

See [LICENSE](LICENSE) file.

## 🙏 Credits

Built with:

- [httpx](https://www.python-httpx.org/) - Async HTTP client
- [selectolax](https://github.com/rushter/selectolax) - Fast HTML parser
- GitHub Actions for automation
