# 🎙️ WEBCYBER AI VOICE BOT

A Telegram bot for **Text → Voice** and **Audio → Text** in Hindi, English and other languages.

टेक्स्ट को आवाज़ में और ऑडियो को टेक्स्ट में बदलने वाला Telegram बॉट।

## Features

- **Text to voice:** long messages (Telegram's split pieces are rejoined), UTF-8/UTF-16 `.txt` files, ordered chunking and merging, female/male voices, speed, pitch, MP3 / WAV / OGG.
- **Audio to text:** voice notes, video notes and MP3, WAV, M4A, OGG, OPUS, FLAC, AAC and more. Splits at pauses, merges in order, automatic language detection, paragraphs, TXT and SRT.
- **Never silently truncates:** over-limit input is refused with a message, oversized output is split into numbered parts, and a failed chunk fails the whole job.
- **Background queue:** progress bar, cancel button, retries, per-job timeout, resume after restart, automatic temp-file cleanup.
- **Admin panel:** public/private mode, approvals, ban/unban, statistics, broadcast, maintenance, provider switching.
- **Database:** SQLite by default (optionally backed up to a private GitHub repo), PostgreSQL through `DATABASE_URL`.

## Credentials you need

| What | Where to get it | Required? |
|---|---|---|
| `BOT_TOKEN` | @BotFather → `/newbot` | Yes |
| `ADMIN_IDS` | your numeric ID, e.g. from @userinfobot | Yes |
| `STT_API_KEY` | console.groq.com (or OpenAI) | For API transcription; not needed with local faster-whisper |
| `GOOGLE_TTS_API_KEY` | Google Cloud, enable Text-to-Speech API | Only for `TTS_PROVIDER=google` |
| `GEMINI_API_KEY` | aistudio.google.com → Get API key | For emotional voice (`TTS_PROVIDER=gemini`) |
| `OPENAI_TTS_API_KEY` | platform.openai.com | Only for `TTS_PROVIDER=openai` |
| `TELEGRAM_API_ID`, `TELEGRAM_API_HASH` | my.telegram.org | Only for files over 20 MB |

The default voice engine (`edge`) needs no key, but has no emotions. `gemini` reads with emotion that follows the text; its free quota is very small (10 requests a day per model has been observed), so the bot falls back to `edge` when it runs out, and Google may use free-tier content to improve its products.

Songs can be transcribed, but sung words over music are recognised less accurately than speech; check the result.

> ⚠️ **This repository is public.** Put secrets only in `.env` (git-ignored) or your host's environment settings. If a token is ever committed, revoke it in @BotFather.

## Quick start (Linux)

```bash
sudo apt update && sudo apt install -y python3 python3-venv ffmpeg git
git clone https://github.com/Hacker-site/Text_audio-.git && cd Text_audio-
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
nano .env          # set BOT_TOKEN, ADMIN_IDS, STT_API_KEY
python bot.py
```

Python 3.11 or newer is recommended. When the log shows `@yourbot started`, open the bot in Telegram, press **Start**, then send `/admin`. It starts in **private** mode; send `/public` to open it.

### Local (offline) transcription

```bash
pip install -r requirements-local-stt.txt
# in .env:  STT_PROVIDER=faster_whisper   WHISPER_MODEL=small
```

The model downloads on first use. Plan for about 2 GB RAM with `small`; CPU transcription of long audio is slow, so raise `JOB_TIMEOUT` if needed.

## Docker

```bash
cp .env.example .env && nano .env
docker compose up -d --build
docker compose logs -f bot
# with local faster-whisper:
LOCAL_STT=true docker compose up -d --build
```

## Linux VPS with systemd

Create `/etc/systemd/system/voicebot.service` (adjust user and paths), using the virtualenv from Quick start:

```ini
[Unit]
Description=WEBCYBER AI Voice Bot
After=network-online.target
Wants=network-online.target

[Service]
User=voicebot
WorkingDirectory=/opt/Text_audio-
ExecStart=/opt/Text_audio-/.venv/bin/python bot.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now voicebot
journalctl -u voicebot -f
```

## Render (free) with the database in GitHub

1. Create a new **private** GitHub repository, e.g. `voicebot-data`, with "Add a README" ticked. It must be separate from the code repo.
2. GitHub → Settings → Developer settings → **Fine-grained tokens** → Generate. Repository access: **Only select repositories** → `voicebot-data`. Permissions: **Contents: Read and write**. Note the expiry date.
3. Get `BOT_TOKEN` (@BotFather), your numeric ID (@userinfobot) and a free key from console.groq.com.
4. On render.com sign in with GitHub → **New → Blueprint** → this repo. Enter `BOT_TOKEN`, `ADMIN_IDS`, `STT_API_KEY`, `GITHUB_BACKUP_REPO` (`yourname/voicebot-data`), `GITHUB_BACKUP_TOKEN`.
5. When the log shows `started`, send `/start` to the bot.
6. Free services sleep after 15 minutes without web traffic, which stops the bot. Add an HTTP monitor (e.g. uptimerobot.com) for `https://YOUR-APP.onrender.com/health` every 10 minutes.

**Free plan limits** ([Render](https://render.com/articles/do-render-apps-sleep-or-have-cold-starts)): 750 instance hours per month, enough for one always-on service. Render can restart it at any time. Keeping it awake with a monitor is a workaround, not a guarantee; for reliable service use a paid plan.

**Database backup behaviour:** saved every `GITHUB_BACKUP_INTERVAL` seconds (300) when changed and at shutdown. A crash or a redeploy can lose changes from the last few minutes. "My Files" entries and preferences are included; audio and unfinished jobs' files are not. Run one instance only.

For a paid plan, change `render.yaml` to `type: worker`, `plan: starter` and add a disk mounted at `/app/data`.

## Keep-alive check

On Render the bot requests its own `/health` every 5 minutes (`RENDER_EXTERNAL_URL` is set by Render; elsewhere set `KEEPALIVE_URL` if needed). It prevents idle sleep but cannot revive a stopped service.

`.github/workflows/keepalive.yml` requests `/health` about every 5 minutes. Set the repository variable `HEALTH_URL` if your address differs. Optionally add the secret `RENDER_DEPLOY_HOOK` (Render → Settings → Deploy Hook) to redeploy when the bot stays down. GitHub can delay or skip scheduled runs and disables them after 60 days without repository activity.

## Speaking style

**🔊 Voice Settings → 🎭 Style** offers presets; `/style <description>` sets your own (up to 200 characters). It applies to Gemini voices only and is not voice cloning.

## Song mode

Turn on **🎵 Song mode** in the main menu: the TXT holds only the words, one line per phrase, with a blank line at musical breaks, and no SRT.

With `GEMINI_API_KEY` set, Song mode sends the audio to Gemini (`GEMINI_STT_MODEL`) first and uses Whisper only if Gemini fails or its quota is used up. Google may use free-tier content to improve its products. No engine gets every sung word right.

## Termux (testing only; not verified)

```bash
pkg update && pkg install python ffmpeg git rust binutils
git clone https://github.com/Hacker-site/Text_audio-.git && cd Text_audio-
pip install aiogram==3.34.0 edge-tts==7.4.3 aiosqlite==0.22.1 python-dotenv==1.2.5
cp .env.example .env && nano .env && python bot.py
```

Use `STT_PROVIDER=openai`: faster-whisper is not practical on Termux. Some packages may compile from source and take a long time or fail on certain devices.

## Storage and background work

| Component | Needs persistence? | Notes |
|---|---|---|
| `DATA_DIR` (SQLite, job files, models) | **Yes** | Without it you lose users, settings and unfinished jobs on redeploy |
| PostgreSQL (optional) | Yes (managed by host) | Job files and models still live in `DATA_DIR` |
| Bot process | Must run continuously | The job workers run inside it; no separate worker or Redis |
| Local Bot API server (optional) | Yes | Stores downloaded Telegram files |

Run **exactly one instance** per bot token. The queue is in-process and Telegram polling does not allow two consumers.

## Environment variables

See [`.env.example`](.env.example) for every variable.

| Variable | Default | Meaning |
|---|---|---|
| `BOT_TOKEN`, `ADMIN_IDS` | — | Required |
| `BOT_NAME`, `BOT_USERNAME` | project name, empty | Display name; username is only checked against the token |
| `BOT_MODE` | `private` | Initial mode |
| `DATA_DIR`, `DATABASE_URL` | `data`, SQLite inside it | Storage |
| `TTS_PROVIDER`, `TTS_FALLBACK_PROVIDERS` | `edge`, `edge` | `edge`, `gemini`, `google`, `openai` |
| `STT_PROVIDER`, `STT_FALLBACK_PROVIDERS` | `openai` if `STT_API_KEY` is set, else `faster_whisper` | `faster_whisper`, `openai` |
| `STT_API_BASE_URL`, `STT_API_MODEL` | Groq, `whisper-large-v3` | For OpenAI use `https://api.openai.com/v1` and `whisper-1` |
| `MAX_TTS_CHARS`, `MAX_AUDIO_MINUTES` | 200000, 240 | Input limits |
| `MAX_DOWNLOAD_MB`, `MAX_UPLOAD_MB` | 20, 47 | Up to 2000 with a local Bot API server |
| `WORKERS`, `MAX_QUEUE_SIZE`, `MAX_ACTIVE_JOBS_PER_USER` | 2, 100, 2 | Queue |
| `RATE_LIMIT_MESSAGES_PER_MINUTE`, `RATE_LIMIT_JOBS_PER_HOUR` | 30, 20 | Per user |
| `JOB_TIMEOUT`, `REQUEST_TIMEOUT`, `FFMPEG_TIMEOUT`, `RETRIES` | 7200, 180, 1800, 3 | Seconds / attempts |

## Admin commands

Only IDs in `ADMIN_IDS` can use these. Separate several admins with commas. Admins cannot be banned from the bot.

| Command | Action |
|---|---|
| `/admin` | Button control panel |
| `/public`, `/private` | Who can use the bot |
| `/maintenance [on\|off]` | Block non-admins |
| `/status` | Mode, user counts, active users, jobs, providers |
| `/users` | User list |
| `/adduser ID`, `/removeuser ID` | Grant / revoke private-mode access |
| `/ban ID`, `/unban ID` | Block / unblock |
| `/broadcast text` | Message everyone (asks to confirm); can also reply to a message |
| `/settings` | Switch TTS/STT provider, view limits |

In private mode a new user sees **Request access**, and admins get Approve / Ban buttons. In public mode `/removeuser` does not block anyone; use `/ban`.

## Files over 20 MB

**Easy way (works on Render):** create an app at https://my.telegram.org → API development tools, then set `TELEGRAM_API_ID` and `TELEGRAM_API_HASH`. The bot fetches large files directly (default limit 500 MB, `MAX_DOWNLOAD_MB` up to 2000). Big files need matching free disk space. Results sent back are still limited to 50 MB per file.

**Alternative: your own Bot API server** (also raises the upload limit; not tested here):

1. Set `TELEGRAM_API_ID` and `TELEGRAM_API_HASH` in `.env`.
2. Log the bot out of the cloud API once: open `https://api.telegram.org/bot<TOKEN>/logOut`.
3. Add to `.env`: `TELEGRAM_API_URL=http://telegram-bot-api:8081`, `TELEGRAM_API_LOCAL=true`, `MAX_DOWNLOAD_MB=2000`, `MAX_UPLOAD_MB=2000`.
4. `docker compose --profile large-files up -d --build`

Keep free disk space of several times the largest file.

## Project structure

```
bot.py  config.py
admin/       access rules and admin panel
handlers/    Telegram messages and buttons
keyboards/   inline keyboards
services/    tts/  stt/  audio/  storage/
workers/     job queue and processors
database/    SQLite / PostgreSQL
utils/       errors (Hindi+English), chunking, security, logging
tests/
```

To add a provider, subclass `TTSProvider` or `STTProvider` and register it in the matching `manager.py`.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
# optional, against a disposable database:
TEST_POSTGRES_URL=postgresql://user:pass@localhost/testdb pytest
```

Tests use real FFmpeg and fake Telegram/speech services; they do not prove that any live provider works with your account.

## Known limitations

- `edge` is an **unofficial** Microsoft service: no guarantee, no quota promise, it can stop working. For a dependable service use `google` or `openai` and set `TTS_FALLBACK_PROVIDERS`.
- API providers have their own quotas and prices. A long recording can exceed a free tier; the job then fails with a quota message.
- Edge has no Punjabi voice. Automatic voice language is chosen from the script of the whole text, so Marathi text picks Hindi unless you select Marathi.
- Transcription quality depends on the model and audio. If there is no pause near a chunk boundary, a word there can occasionally be lost or repeated (or split, with models that give no timestamps).
- Providers without timestamps produce TXT but no SRT.
- One bot instance only. A broadcast that is interrupted by a restart does not resume.
- Banning a user does not stop a job that is already queued.
- Private chats only; group messages are ignored.

## Troubleshooting

| Problem | Fix |
|---|---|
| `Configuration error` | Check `.env` |
| `ffmpeg is not installed` | Install FFmpeg |
| `Conflict: terminated by other getUpdates` | Stop the other running copy |
| "No speech provider is configured" | Set the API key, or install `requirements-local-stt.txt` |
