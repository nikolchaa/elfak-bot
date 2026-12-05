# Quick Start Guide

## 🚀 5-Minute Setup

### Step 1: Get your Discord webhook

1. Open your Discord server
2. Go to **Server Settings** → **Integrations** → **Webhooks**
3. Click **New Webhook**
4. Choose the channel where you want notifications
5. Click **Copy Webhook URL**

### Step 2: Add the webhook to GitHub Secrets

1. Go to your GitHub repository
2. Click **Settings**
3. In the left sidebar: **Secrets and variables** → **Actions**
4. Click **New repository secret**
5. Name: `DISCORD_WEBHOOK`
6. Value: paste your webhook URL
7. Click **Add secret**

### Step 3: Decide where to start

The repository includes a `state.json` listing articles that were already handled. Keep it to continue from there, or delete it to start fresh.

### Step 4: Enable GitHub Actions

1. Go to the **Actions** tab in your repository
2. If prompted, enable workflows
3. You should see the **SIP Elfak Watcher** workflow

### Step 5: Test it

Either wait for the next scheduled run (07:17, 11:17 or 15:17 UTC, often later), or open **SIP Elfak Watcher** and click **Run workflow**.

## ✅ What to expect

**Without a state file**, the bot posts the 3 newest articles and records all the others as seen. Every listing page has to load for this first run; otherwise nothing is posted or saved.

**After that**, each run posts the new articles, oldest first, and commits `state.json`. A run with nothing new posts and commits nothing.

## 🧪 Local testing (optional)

Use a test channel: the run really posts, and it updates your local `state.json`.

```bash
pip install -r requirements.txt

# Linux/Mac
export DISCORD_WEBHOOK="your-webhook-url"

# Windows PowerShell
$env:DISCORD_WEBHOOK = "your-webhook-url"

python watcher.py
```

## 🔧 Customize

Watch more categories by adding their slug (from `/category/<slug>`) in `watcher.py`:

```python
WATCHED_CATEGORIES = [
    "nastava", "kalendar", "polaganje-ispita",
    # ...
    "rezultati",
]
```

Adding a category makes its listed articles from 1 December 2025 onwards count as new, so they will all be posted on the next run.

Change the schedule in [.github/workflows/sip.yml](.github/workflows/sip.yml):

```yaml
schedule:
  - cron: "17 7,11,15 * * *" # 07:17, 11:17 and 15:17 UTC
```

## ❓ Troubleshooting

**No Discord notifications**

- Check that the `DISCORD_WEBHOOK` secret is set correctly
- Check the end of the run's log; every problem is listed there

**Duplicate notifications**

- Check that the "Commit and push state changes" step succeeded
- If Discord didn't answer in time, the message may have arrived and will be sent again

**Missing new posts**

- The site may have changed its structure
- Check the run's log in GitHub Actions

See [README.md](README.md) for more.
