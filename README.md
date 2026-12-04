# TV Today Dashboard

A living-room TV dashboard that shows today's calendar events and the next 3 days. Designed for a 10-foot viewing distance — dark background, large text, no scrolling required.

Deployed as a static site via GitHub Pages. Rebuilt automatically every hour.

## Setup

### 1. Create the repository on GitHub
Create a new **public** repository named `tv-today`.

### 2. Add secrets
In **Settings → Secrets and variables → Actions**, add:

| Secret | Value |
|--------|-------|
| `CAL_URLS` | One published Outlook ICS URL per line (copy from Outlook → Calendar → Share → Publish, choose "All details") |
| `HIDE_WORDS` | *(optional)* Comma-separated words; matching events show as "Busy" |

### 3. Enable GitHub Pages
Go to **Settings → Pages** and set Source to **GitHub Actions**.

### 4. Run the workflow
Go to **Actions → Build and Deploy TV Dashboard → Run workflow**.

After it completes, your dashboard is live at:
```
https://<your-github-username>.github.io/tv-today/
```

## Automatic updates
The workflow runs at 7 minutes past every hour. The page also auto-reloads every 10 minutes, so the TV always picks up the latest build.

## Privacy
- ICS URLs are stored only as GitHub Actions secrets and are never committed or printed in logs.
- The generated HTML contains **only event times and titles** — no locations, descriptions, attendees, or meeting links.
- Use the `HIDE_WORDS` secret to redact sensitive titles.
