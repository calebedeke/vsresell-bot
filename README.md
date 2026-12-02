# VS. Resell Website Assistant (demo)

Pitch demo for VS. Resell (73 Ontario St, St. Catharines). This is the same RAG design as
`../winery-bot`, plus **live inventory search** from the store's public Shopify feed.

## Run
```bash
cd ~/projects/vsresell-bot
.venv/bin/python ingest.py                     # after editing knowledge/
.venv/bin/uvicorn server:app --port 8001       # open http://localhost:8001
```

## Deploy (Railway, from GitHub)
`railway.json` sets the start command. In Railway: **New Project → Deploy from GitHub repo** → pick this repo.
Every push to `main` redeploys automatically.
- **Variables tab:** `ANTHROPIC_API_KEY`, `ADMIN_PASSWORD` (customizer login, username `admin`),
  `DATA_DIR=/var/data`, `ALLOWED_ORIGINS=https://vsresell.com,https://www.vsresell.com`.
- **Volume:** attach one mounted at `/var/data` so leads and the saved design survive restarts.
- **Lead alerts (email via Brevo's HTTPS API; Railway blocks SMTP on Hobby):** `BREVO_API_KEY`,
  `ALERT_EMAIL_FROM` (a sender verified in Brevo), `ALERT_EMAIL_TO` (comma-separated).
  Without them, alerts are skipped and leads are still saved.
- **Leads page:** `/leads` (same admin login as the customizer) lists every lead, newest first.
- **Settings → Networking → Generate Domain** for the public URL.
- Each visitor is limited to 15 messages/minute and 150/day (`LIMITS` in `server.py`).

## Files
| File | What it does |
|---|---|
| `knowledge/` | Store info, selling/trading rules and policies, taken from vsresell.com |
| `inventory.py` | Downloads `vsresell.com/products.json` (about 1,070 items), caches it for 10 minutes, and searches by keyword and size |
| `bot.py` | RAG over `knowledge/` plus two tools: `search_inventory` and `submit_request` (sell quote, ISO request, showroom appointment), which writes to `leads.jsonl` |
| `static/index.html` | Pitch page: what the assistant does, plus a list of website fixes |
| `admin/customize.html` | Customizer (password-protected, not under `static/`) at http://localhost:8001/customize: colours, text, font, shape, button style and quick replies, with live preview. Saves to `widget_config.json` |
| `static/widget.js` | Chat bubble. On Shopify it's installed via Online Store → Themes → Edit code → `theme.liquid` |

## Differences from the winery bot
- **Two tools instead of one.** Claude decides when to search stock and when to capture a lead.
- **A tool can fail.** If Shopify is down, the error goes back to Claude as `is_error: true`,
  and it apologizes instead of crashing.
- **Guardrail:** the bot never quotes buy prices. Offers happen in store only.
