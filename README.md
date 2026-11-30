# Kaarigar Hisaab

**A voice-first hisaab (ledger) for home-based piece-rate workers, and for the small
workshops that give them work.** She speaks one sentence per event, in Gujarati, Hindi,
Hinglish or English. The app keeps the ledger, catches quiet rate cuts and unreturned
material, reads everything back aloud, and sends a polite statement the contractor can
agree to and pay from a link.

Built for the Wispr Flow x Scaler hackathon *"India Runs on Voice"* (Small business track).

**Live demo:** https://kaarigar-hisaab-481725276131.asia-south1.run.app
Tap **Demo dekhiye (Sunita ben)** for the worker's book, or **Demo dekhiye (Rameshbhai ka
karkhana)** for the workshop's. No sign-up needed.

---

## The problem

India has about 41.85 million home-based workers (2017-18, WIEGO), and many are paid by
the piece: embroidery, zari, agarbatti, papad, kite making, garment finishing. The work
is hers, but the contractor (the *seth*) usually keeps the only record. Money leaks at the
edges: rejected pieces whose material is never returned, a rate that drops from ₹3.00 to
₹2.50 without a word, an "advance" deducted twice, a balance that is simply forgotten.

## What it does

| For the worker (her book) | For the workshop (his book, "karkhana mode") |
| --- | --- |
| "Rameshbhai pase thi 200 piece aari lidha, 3 rupiya bhaav" becomes a confirmed entry | "Meera Boutique se 50 saree ka order, 600 rupiya piece, 15 Dec tak. 5000 advance mila. Ismein se 30 Sunita ko diye" becomes four linked entries on one sheet |
| Dues per contractor, computed in plain Python | Orders with progress, margin (estimate) and delivery risk |
| Red and amber flags: rate cuts, rejected material not returned, high rejection | Lena / Dena (to receive / to pay) on Home |
| A polite WhatsApp statement, plus a live link the contractor can agree to | Bill PDF with a UPI QR, and a bill link the buyer can agree to and pay from |
| Aamdani Pramaan: an income proof PDF a lender can verify | Material given per batch (silk, zari thread), flagged when work is done but material is not back |
| Parchi check: a photo of the contractor's chit compared with her own record | Business questions: late orders, profit this month, best karigar, who owes most |

**Both books also have:**
- **Aaj ka munim**: a short morning brief, spoken once a day.
- **Vasooli**: a queue of polite reminders, sent only when you tap.
- **Old register from a photo**: up to 10 rows of a paper khata page become entries.
- Questions by voice: "kitne baaki?", "kitna kamaya?", "sabse zyada kiske baaki?".

## Principles (enforced in code)

1. **AI never touches money or counts.** The language model only turns a sentence (or a
   photo) into fields. Every due, margin, rejection share and UPI amount is computed by
   `app/ledger/` with `Decimal`. Those modules have no I/O and are 100% covered by tests.
2. **Never guess.** A missing number, an unclear name or an unclear date gets one short
   question with tap-able chips ("Kitne piece?"), never a guess.
3. **Nothing saves without confirmation.** Every entry shows a confirm sheet with big
   numbers and a spoken read-back; only "Haan, sahi hai" writes to the database.
4. **Full audit trail.** Every transcript and parse is kept in `VoiceLog`; audio and
   photos are never stored.
5. **Private by default.** Nothing leaves the server until she taps Share. A public
   `/p/...` link exists only after that.

---

## Architecture

```mermaid
flowchart LR
    subgraph Phone["Her phone (any browser)"]
        W["Wispr Flow dictation<br/>(or typing) in the text box"]
        UI["HTMX pages<br/>(server-rendered, no JS framework)"]
        CAM["Camera: parchi or<br/>register page"]
    end

    subgraph Run["Cloud Run: one FastAPI container"]
        R["Routers<br/>(HTTP only)"]
        S["Services<br/>compose, stack, karkhana,<br/>brief, vasooli, sharing"]
        L["app/ledger<br/>pure Decimal maths<br/>100% tested"]
        DB[("SQLite")]
    end

    subgraph AI["AI (fields and speech only)"]
        LLM["Failover chain:<br/>Vertex AI Gemini, then<br/>AI Studio keys, then Groq"]
        TTS["Cloud TTS / Gemini TTS<br/>(cached by text hash)"]
    end

    GCS[("Cloud Storage<br/>Litestream backup")]
    OTHER["Contractor or buyer<br/>opens /p/... link:<br/>agree, dispute, UPI pay"]

    W --> UI --> R --> S
    CAM --> UI
    S -- "sentence or photo" --> LLM
    LLM -- "ParsedActions (fields)" --> S
    S --> L
    L -- "dues, margins, alerts" --> S
    S <--> DB
    DB -. "continuous replication" .-> GCS
    S -- "read-back text" --> TTS
    S -- "WhatsApp link (on tap)" --> OTHER
    OTHER -- "agreed / paid claim" --> R
```

### One sentence, end to end

```mermaid
sequenceDiagram
    actor She as Worker
    participant App as FastAPI (routes + services)
    participant AI as LLM chain
    participant Ledger as app/ledger (pure Python)
    participant DB as SQLite

    She->>App: "200 nahi 180 wapas diye, 20 reject, maal wapas nahi diya"
    App->>AI: sentence + her contractor names and items
    AI-->>App: {"actions":[{"event_type":"work_returned","pieces":180,"rejected_pieces":20,"material_returned":false}]}
    App->>DB: VoiceLog (transcript + parse, not yet confirmed)
    App->>Ledger: which batch (FIFO)? what would the dues and alerts be?
    alt something is missing or unclear
        App-->>She: one question with chips ("Kaunse seth?")
        She->>App: taps a chip
    end
    App-->>She: confirm sheet: big numbers, red flag, spoken read-back
    She->>App: "Haan, sahi hai"
    App->>Ledger: re-check every guard (no over-return, no future date)
    App->>DB: save all actions of the sentence, all or nothing
```

### How the pieces fit

- **Voice in.** Wispr Flow dictates straight into an ordinary text box, so the server
  only ever receives text. Phones without Wispr Flow can use a small in-app recorder;
  its audio is transcribed by Gemini or Groq Whisper and then goes through the same path.
- **Extraction.** `app/ai/extract.py` asks the model for `ParsedActions`: up to 6 events
  per sentence, each with only what was said, and spoken days copied word for word
  ("kal", "10 Dec"). Pydantic validates the reply. A failed or invalid reply moves on to
  the next provider: Vertex AI, then two AI Studio keys across three Gemini models, then
  Groq.
- **Resolution.** `app/services/compose.py` (her book) and `karkhana_compose.py` (his) turn
  fields into ready events. They fuzzy-match names, pick the batch first in, suggest the
  last rate, and resolve dates in `dates.py`. `stack.py` resolves several actions in
  order against an in-memory copy of the ledger, so "200 liye, kal 150 wapas" works in
  one breath.
- **Ledger.** `app/ledger/engine.py` (dues, pending, earnings), `alerts.py` (rate cuts,
  unreturned material), `orders.py` (margin, delivery risk), `materials.py`, `munim.py`,
  `verify.py` (agreed snapshots). These are plain functions over frozen dataclasses.
- **Trust loop.** Sending a statement freezes a snapshot and its SHA-256 hash in a
  `ShareLink`. The other side opens `/p/{id}` with no login and can listen to it,
  agree, mark a difference, or pay by UPI. "I paid" only creates a claim; she confirms
  receipt on her normal confirm sheet.
- **Speech out.** Read-backs are built from ledger numbers and strings in
  `app/i18n/{gu,hi,hinglish,en}.py`, so the voice never says a number the code did not
  compute.

### Stack

| Layer | Choice |
| --- | --- |
| Web | FastAPI, Jinja2, HTMX 2, Alpine.js (small toggles only), Tailwind v4 (standalone CLI, no Node) |
| Data | SQLModel on SQLite, `Decimal` money stored as text, Litestream to Cloud Storage |
| AI | Google Gen AI SDK (Vertex AI and AI Studio), Groq (text and Whisper), Cloud Text-to-Speech |
| PDFs and QR | fpdf2 with HarfBuzz shaping for Gujarati and Hindi, segno |
| Hosting | One Cloud Run service, one container, scales to zero |
| Quality | pytest (over 400 tests; ledger modules at 100% coverage), ruff |

### Project layout

```
app/
  ledger/      pure money and count logic (engine, alerts, orders, materials, munim, verify)
  services/    everything between HTTP and the ledger (compose, stack, events, views,
               brief, vasooli, sharing, statements, PDFs, speech)
  ai/          extraction, LLM failover chain, providers, speech-to-text, TTS, vision
  routers/     HTTP only: read the request, call a service, render a template
  templates/   Jinja pages and partials (HTMX)
  i18n/        every user-facing string, in gu / hi / hinglish / en
  models.py    SQLModel tables
tests/         unit, flow and recorded-model tests (fixtures from real model replies)
deploy/        container start script and Litestream config
```

---

## Run it

### With Docker (one command, no keys needed)

```bash
docker compose up --build
```

Open http://localhost:8080 and tap a demo button. With no keys at all, the following
still work: the ledgers, dues, alerts, statements, bills, the income-proof PDF, the
brief and the vasooli queue. Voice entry needs a Gemini or Groq key; Suno needs Gemini
or Cloud TTS. To add keys, copy `.env.example` to `.env`, fill in what you have and run
the command again. Works on amd64 and Apple Silicon.

### Local (Python 3.12, no Node)

```bash
python3.12 -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
uvicorn app.main:app --reload
```

Open http://localhost:8000 (health check: `/healthz`). The database is
`data/kaarigar.db`; Settings -> "Demo dobara shuru karo" resets only the demo book.

### Configuration

All settings are environment variables, and all are optional (see `.env.example`):

| Variable | What it does |
| --- | --- |
| `GCP_PROJECT`, `VERTEX_LOCATION` | Use Vertex AI Gemini first (service account, no key) |
| `GEMINI_API_KEY_PRIMARY`, `GEMINI_API_KEY_SECONDARY`, `GEMINI_MODELS` | AI Studio keys and the model order to fail over across |
| `GROQ_API_KEY` | Last text fallback and Whisper for the in-app recorder |
| `CLOUD_TTS_ENABLED`, `TTS_MODELS` | Spoken read-back: Cloud TTS first, Gemini TTS fallback |
| `IN_APP_MIC` | Show the "no Wispr Flow? speak here" recorder |
| `LITESTREAM_BUCKET` | Replicate SQLite to this Cloud Storage bucket |
| `ORGANISER_CODE` | Turns on the anonymised organiser view |
| `SECRET_KEY` | Signs sessions and confirm tokens |

### CSS

Styles are built with the Tailwind v4.1.11 standalone binary (download it into the repo
root; it is git-ignored). The built `app/static/css/app.css` is committed.

```bash
./tailwindcss -i app/static/css/input.css -o app/static/css/app.css --minify
```

### Checks

```bash
ruff format . && ruff check . && pytest -q        # live-model tests: pytest -m live
```

### Deploy to Cloud Run

```bash
git archive HEAD | tar -x -C /tmp/kh-deploy      # deploy only committed files
gcloud run deploy kaarigar-hisaab --source /tmp/kh-deploy --region asia-south1 \
  --memory 512Mi --cpu 1 --min-instances 0 --max-instances 1 --no-cpu-throttling \
  --allow-unauthenticated \
  --set-secrets GEMINI_API_KEY_PRIMARY=...,GROQ_API_KEY=...,SECRET_KEY=... \
  --set-env-vars GCP_PROJECT=<project>,CLOUD_TTS_ENABLED=true,LITESTREAM_BUCKET=<bucket>
```

- `--max-instances 1` keeps a single SQLite writer.
- Litestream restores the database on start and streams every change to the bucket. It
  needs CPU between requests, hence `--no-cpu-throttling`.
- Use `GET /health` as the health check on `run.app`.

---

## Privacy and safety

- Audio and photos are processed in memory and never stored. Transcripts and parses are
  kept for her own audit trail.
- Shared statements are polite and factual by design: no blame words, and deductions she
  did not agree to are left out.
- Public links are unguessable, expire after 30 days, are rate limited, and carry a
  snapshot hash, so "agreed" always means agreed to exactly those numbers.
- The organiser view shows only aggregates, and hides any group smaller than three
  workers.
