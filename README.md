# Kaarigar Hisaab

A voice-first wage, piece-rate and material diary for home-based women workers
(embroidery, zari, agarbatti, papad, kite making, garment finishing). She speaks one
sentence per event; the app keeps a per-contractor ledger, computes dues with
deterministic code, flags quiet rate cuts and unreturned rejections, reads everything
back in Gujarati or Hindi, and produces a polite WhatsApp statement.

Live: https://kaarigar-hisaab-481725276131.asia-south1.run.app

## Docs

- [docs/PLAN.md](docs/PLAN.md): build phases, status, decisions, how we split work
- [docs/DEMO.md](docs/DEMO.md): the rehearsed 90-second demo script with expected numbers
- [docs/PRODUCT.md](docs/PRODUCT.md): users, flows, features, demo data
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): stack, data model, AI contract
- [docs/DESIGN.md](docs/DESIGN.md): design system and screens
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md): Cloud Run setup

## Run with Docker (one command)

```bash
docker compose up --build
```

Open http://localhost:8080 and tap **Demo dekhiye (Sunita ben)**. No `.env` and no API
keys are needed: the demo ledger, dues, alerts, WhatsApp statement and Aamdani Pramaan PDF
all work. Without keys the app says "AI key not set" for voice entry and "Voice key not
set" for Suno. To turn those on, copy `.env.example` to `.env`, add a Gemini key (and
optionally a Groq key), and run the command again. Data lives in the `kaarigar-data`
Docker volume; `docker compose down -v` starts fresh. Works on amd64 and Apple Silicon.

## Local setup

Requires Python 3.12. No Node or npm.

```bash
python3.12 -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env          # add Gemini keys (primary, secondary) and Groq key
uvicorn app.main:app --reload
```

Open http://localhost:8000. Health check: http://localhost:8000/healthz.

On the first screen, tap **Demo dekhiye (Sunita ben)** to open the seeded demo ledger
(Rameshbhai due ₹640), or **Demo dekhiye (Rameshbhai ka karkhana)** for the same story
from the workshop's side (orders, karigars, buyers; Sunita's due is the same ₹640), or
pick a language, enter a name and choose "I do the work" / "I run a karkhana".
Both Homes open with **Aaj ka munim**, a short spoken brief, and a link to the vasooli
queue (polite WhatsApp reminders, sent only when you tap). **Purana khata photo se**
reads a photo of a register page into up to 10 entries on the usual confirm sheet.
The local database is `data/kaarigar.db`; delete it to start fresh, or use
Settings -> "Demo dobara shuru karo" to reset only the demo ledger.

Settings also has the PIN lock for shared phones and the Wispr Flow dictionary
downloads (import them in Wispr Flow desktop: Dictionary -> Import).

## CSS (Tailwind standalone CLI)

Download the Tailwind **v4.1.11** standalone binary for your OS from
https://github.com/tailwindlabs/tailwindcss/releases/tag/v4.1.11 into the repo root,
named `tailwindcss` (or `tailwindcss.exe` on Windows). It is git-ignored.

```bash
./tailwindcss -i app/static/css/input.css -o app/static/css/app.css --minify
# while editing templates:
./tailwindcss -i app/static/css/input.css -o app/static/css/app.css --watch
```

Commit the rebuilt `app/static/css/app.css`.

## Checks

```bash
ruff format . && ruff check . && pytest -q
```

## Deploy

See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
