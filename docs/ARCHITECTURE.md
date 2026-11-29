# Architecture

## Stack
- Python 3.12, FastAPI, Uvicorn, Jinja2 templates
- HTMX (interactions), Alpine.js (tiny toggles only), both vendored as static files
- Tailwind CSS via the **standalone CLI binary** (no Node/npm): `tailwindcss -i app/static/css/input.css -o app/static/css/app.css --minify`. Commit the built CSS.
- SQLite + SQLModel; Litestream optional for backup (see DEPLOYMENT.md)
- Gemini via `google-genai` with Pydantic `response_schema` (text + vision)
- Google Cloud Text-to-Speech (`gu-IN`, `hi-IN`), MP3 cached by text hash
- pytest, ruff; Docker; Cloud Run

## Folder layout
```
app/
  main.py                 # app factory, routers, startup seed, health check
  config.py               # pydantic-settings: env vars, wage tables, thresholds
  db.py                   # engine, session dependency (DbSession)
  web.py                  # templates + filters (inr, pct, fdate), worker cookie, render()
  models.py               # SQLModel tables
  schemas.py              # view models (HomeView, ContractorCard, ...); ParsedEvent in Phase 3
  ledger/
    engine.py             # pure functions: pending, earned, due, rejection_rate
    alerts.py             # rate_cut, unreturned_rejection, fair_wage
  ai/
    providers.py          # Gemini and Groq clients -> JSON text; quota vs other errors
    llm.py                # failover chain: keys x models, cooldown on 429, total budget
    extract.py            # LLM chain -> ParsedEvent; clarify questions
    prompts.py            # system prompt + few-shot examples (gu/hi/hinglish)
    tts.py                # Cloud TTS with cache
  services/
    ledger_view.py        # DB rows -> ledger inputs -> view models (no maths in routes)
    events.py             # apply confirmed ParsedEvent to DB (batch matching FIFO)
    statements.py         # WhatsApp text builder (polite templates)
  i18n/{en,hi,gu,hinglish}.py  # all UI strings + month names; numbers.py formats ₹ and %
  routers/                # onboarding.py, pages.py (home, contractors, earnings, settings); compose, share later
  templates/
    base.html
    pages/                # full pages
    partials/             # HTMX fragments (confirm_sheet, contractor_card, toast, ...)
    icons/                # inline SVG partials
  static/{css,js,fonts,img}
  seed.py
tests/
  test_ledger.py          # includes the ₹640 demo case
  test_alerts.py
  test_extract_contract.py  # schema validation with recorded Gemini outputs (no live calls)
Dockerfile
.gitignore
pyproject.toml
README.md
```

## Data model (SQLModel)
| Table | Fields |
| --- | --- |
| Worker | id, name, phone?, language (gu/hi/hinglish), pin_hash?, upi_id?, is_demo, created_at |
| Contractor | id, worker_id, name, phone?, created_at |
| Batch | id, contractor_id, item, pieces_in, rate_per_piece (Decimal), date, status (open/closed) |
| ReturnEntry | id, batch_id, pieces_returned, date |
| Rejection | id, batch_id, pieces, reason?, material_returned (bool), date |
| Payment | id, contractor_id, amount, deduction_amount, deduction_reason?, deduction_agreed, date |
| WorkDay | id, worker_id, date (for fair-wage denominator; auto-marked on any event) |
| VoiceLog | id, worker_id, raw_text, parsed_json, event_type, confirmed (bool), created_at |

Money columns use a `DecimalText` type (stored as exact text) so SQLite never rounds
through float. Batch `status` is not stored: open/closed is computed from pending pieces.

## AI extraction contract
`ParsedEvent` (Pydantic, every field optional except `event_type`):
```
event_type: Literal["material_received","work_returned","rejected","payment","query","unknown"]
contractor_name, item, pieces, rate_per_piece, amount, deduction_amount,
deduction_reason, material_returned, query_type, missing_fields: list[str],
language_detected, confidence: float
```
Rules for the prompt:
- Extract only what was said. Never compute totals. Never invent numbers.
- Resolve self-corrections to the last stated value ("200 nahi 180" -> 180).
- Understand Hindi/Gujarati number words (das, bees, pachaas, sau, dodh/dedh, adhi...).
- Put anything ambiguous in `missing_fields`.
- Temperature 0; use a fast Flash model; on failure show "Dobara boliye" (say again).
Contractor names are fuzzy-matched in Python (rapidfuzz) against existing contractors; on a
tie, ask which one.

## LLM failover (`app/ai/llm.py`)
Every extraction goes through one chain, tried in order:
1. Primary Gemini key x each model in `GEMINI_MODELS`
   (default `gemini-2.5-flash`, `gemini-3-flash-preview`, `gemini-3.1-flash-lite`).
2. Secondary Gemini key x the same models.
3. Groq (`GROQ_MODEL`, default `openai/gpt-oss-120b`), JSON mode with the schema in the prompt.

A 429 puts that key+model on a 60 s cooldown. Timeouts, 5xx and invalid JSON fail over
to the next entry without cooldown. Each call has its own timeout (8 s; Gemini enforces a
10 s minimum) and the whole chain stops after `LLM_TOTAL_BUDGET_S` (20 s). Output is
always validated by the same Pydantic schema, whichever provider answered.

## Request flow (HTMX)
1. `POST /compose` (textarea text) -> extract -> validate -> if missing fields return
   `partials/ask_back.html`; else return `partials/confirm_sheet.html` with a signed token
   holding the ParsedEvent.
2. `POST /compose/confirm` (token) -> `services.events.apply` -> return updated home
   summary via `hx-swap-oob` + toast.
3. `GET /tts?key=...` -> cached MP3.
4. `GET /contractors/{id}` -> detail; `GET /share/{contractor_id}` -> statement preview +
   `wa.me` link.

## Testing
- Ledger and alerts: pure unit tests, table-driven, including the seed ₹640 case,
  ₹268/day fair-wage case, rate-cut and unreturned-rejection cases.
- Extraction: contract tests against saved JSON fixtures; one optional live smoke test
  marked `@pytest.mark.live`.
