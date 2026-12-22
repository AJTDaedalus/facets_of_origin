# DM suite

A self-hosted D&D 5e (2014) campaign suite and online tabletop. The plan is in `docs/BRIEF_dm_suite.md`
and `docs/DESIGN_dm_suite.md`. Phase 0 (this) gives accounts, campaigns, invites, chat and dice that
survive restarts.

## Run it at home

```bash
cd software
pip install -r requirements.txt
(cd dmsuite/web && npm ci && npm run build)      # builds the browser app into dmsuite/server/static/
python -m dmsuite serve                           # http://127.0.0.1:8100
```

On Windows, in PowerShell:

```powershell
cd software
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cd dmsuite\web; npm ci; npm run build; cd ..\..
python -m dmsuite serve
```

The importer needs `pdftotext` (Poppler) on the PATH, and map lettering uses the DejaVu Serif fonts when they're
installed. Write paths in `.env` with forward slashes (`E:/campaigns`). Windows has no Unix file permissions,
so the database and the backups are as private as the folder you keep them in.

Settings come from `DMSUITE_*` environment variables or a `.env` file in `software/`:

```ini
DMSUITE_DATA_DIR=/home/you/.local/share/dmsuite   # the database lives here; back this folder up
DMSUITE_CAMPAIGN_ROOTS=["/path/to/your/campaigns"] # folders holding campaign packs (JSON list)
DMSUITE_EXTERNAL_URL=https://table.example.com     # the public address, used in invite links
DMSUITE_PORT=8100
DMSUITE_BACKUP_DIR=/path/to/backups                # daily backups; by default dmsuite-backups beside the data folder, empty for none
DMSUITE_RENDER_TIMEOUT=600                         # seconds a map render from the app may take
DMSUITE_RENDER_MEMORY_MB=4096                      # memory limit for a render (0 for none)
```

Campaign packs are private. The server refuses a campaign root inside this public repository, apart
from the bundled demo, and refuses any pack marked `private: true` that sits inside the repository.
A pack is a folder with a `campaign.yaml`:

```yaml
title: My Campaign
slug: my-campaign
system: dnd5e-2014
private: true
book: book            # the setting book's Markdown, read in place
```

The first person to open the site sets up the DM account, which can open campaigns. Everyone else joins
through an invite link made on the campaign page, as a player, a spectator or a co-DM.

## Let remote players in (Cloudflare Tunnel)

The server only listens on 127.0.0.1. A Cloudflare Tunnel gives it a public HTTPS address without
opening a port on your router:

```bash
cloudflared tunnel login
cloudflared tunnel create dmsuite
cloudflared tunnel route dns dmsuite table.example.com
cloudflared tunnel run --url http://127.0.0.1:8100 dmsuite
```

Set `DMSUITE_EXTERNAL_URL` to that address so invite links point at it. For a quick test without a
domain, `cloudflared tunnel --url http://127.0.0.1:8100` prints a temporary `trycloudflare.com` address.

## Check it

```bash
cd software && python -m dmsuite check      # frontend checks and build, pytest, and the browser flow
python -m dmsuite check --jobs 6                 # the same tests, six files at a time
python -m dmsuite check --jobs 6 --no-timing     # without the time limits, on a busy machine
```

## Ambient audio

Put tracks under the campaign folder's `audio/` (MP3, Ogg, Opus, WAV, M4A, AAC or FLAC, up to 50 MB each).
Players never see a track's file name, but the file itself reaches their browser, so if a track's title
tag gives something away, clear the tag before the session.
