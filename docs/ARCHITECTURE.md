# Architecture

## Stack
- Python 3.12, FastAPI, Uvicorn, Jinja2 templates
- HTMX (interactions), Alpine.js (tiny toggles only), both vendored as static files
- Tailwind CSS via the **standalone CLI binary** (no Node/npm): `tailwindcss -i app/static/css/input.css -o app/static/css/app.css --minify`. Commit the built CSS.
- SQLite + SQLModel; Litestream optional for backup (see DEPLOYMENT.md)
- Gemini via `google-genai` with Pydantic `response_schema` (text + vision)
- Speech: Gemini TTS models on the AI Studio keys (WAV), Google Cloud Text-to-Speech
  (`gu-IN`, `hi-IN`) when billing is on; cached by text hash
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
    verify.py             # which batches a contractor agreed to (verified / changed)
    orders.py             # karkhana: order progress, margin, delivery risk, lena / dena
    materials.py          # karkhana: material out with a batch, unreturned on finished work
    munim.py              # Aaj Ka Munim rules: work out > 5 days, overdue bills, links
                          #   unanswered > 3 days, karigar ranking, 30-day profit
  ai/
    providers.py          # Gemini and Groq clients -> JSON text; quota vs other errors
    llm.py                # failover chain: keys x models, cooldown on 429, total budget
    extract.py            # LLM chain -> ParsedEvent; clarify questions
    prompts.py            # system prompt + few-shot examples (gu/hi/hinglish)
    tts.py                # Gemini TTS / Cloud TTS failover, WAV, memory + disk cache
    vision.py             # parchi photo -> ParchiData; register page -> ParsedActions
                          #   (Gemini vision, longer photo time limits; Groq cannot read images)
    stt.py                # browser audio -> 16 kHz FLAC (PyAV) -> Gemini, then Groq Whisper
  services/
    ledger_view.py        # DB rows -> ledger inputs -> view models (no maths in routes)
    compose.py            # ParsedEvent -> Ask | Ready(PendingEvent) | Notice
    stack.py              # several actions per sentence: resolve in order, in-memory
                          #   simulation so action 2 sees action 1, typed answers
    dates.py              # "kal" / "parso" / "10 Dec" / "somvar" -> date (or ask);
                          #   resolve_due looks forward for delivery days
    karkhana_compose.py   # his sentences: orders, work given, money in, costs, order links
    karkhana_view.py      # his Home (lena / dena), orders, order detail, buyers
    bill.py               # order bill PDF with a UPI QR (not a tax invoice)
    brief.py              # morning brief: sentences from ledger numbers (screen + Suno)
    vasooli.py            # vasooli queue: who to remind, polite WhatsApp text, /p link
    munim_answers.py      # his questions: late orders, profit, best karigar, who owes most
    confirm_view.py       # PendingEvent -> confirm sheet rows + alerts it would trigger
    tokens.py             # signed, expiring draft / pending tokens (itsdangerous)
    speech.py             # spoken sentences from ledger numbers (read-back, Suno)
    queries.py            # answers to due / earnings / top-rejection / who-owes-most
    earnings.py           # rolling 7/30-day earnings + fair-wage comparison
    pin.py                # PIN hashing + wrong-try lockout
    parchi.py             # parchi photo lines vs her ledger
    pramaan.py            # Aamdani Pramaan income PDF + proof code
    organiser.py          # anonymised, k>=3 cluster view for organisers
    dictionary.py         # Wispr Flow dictionary CSV export
    events.py             # apply confirmed ParsedEvent to DB (batch matching FIFO)
    statements.py         # WhatsApp text builder (polite templates, short link message)
    snapshot.py           # frozen numbers of a shared parchi + SHA-256 hash
    sharing.py            # Digital Parchi links: create, view, respond once, UPI claims
    parchi_page.py        # view model for the public /p/{id} page
    trust_view.py         # her side: replies, claim chips, badges, Pramaan acknowledgement
    upi.py                # upi://pay URI + QR (segno), amount only from the ledger due
    ratelimit.py          # in-memory limit for the public forms
  i18n/{en,hi,gu,hinglish}.py  # all UI strings + month names; numbers.py formats ₹ and %
  routers/                # onboarding, pages (home, contractors, earnings, settings,
                          #   dictionary CSV), compose, media (tts, share), pin (unlock),
                          #   parchi_link (public /p pages), trust (send link, claims)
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
| Worker | id, name, phone?, language (gu/hi/hinglish/en), mode (karigar/karkhana), business_name?, pin_hash? (PBKDF2), upi_id?, is_demo, area?, share_with_organiser, is_sample, created_at |
| Contractor | id, worker_id, name, phone?, kind (contractor in her book; karigar or buyer in his), created_at |
| Batch | id, contractor_id, item, pieces_in, rate_per_piece (Decimal), date, order_id? |
| ReturnEntry | id, batch_id, pieces_returned, date |
| Rejection | id, batch_id, pieces, reason?, material_returned (bool), date |
| Payment | id, contractor_id, amount, deduction_amount, deduction_reason?, deduction_agreed, date, order_id? (a buyer's advance or settlement) |
| CustomerOrder | id, worker_id, buyer_id, item, quantity, sell_rate, due_date, created_at, closed_at? |
| OrderCost | id, order_id, description, amount, date |
| MaterialIssue | id, batch_id, material, quantity, unit, returned_quantity, date, settled_at? (rest used) |
| WorkDay | id, worker_id, date (for fair-wage denominator; auto-marked on any event) |
| VoiceLog | id, worker_id, raw_text, parsed_json, event_type, confirmed (bool), source? (wispr = dictated or typed / browser_audio), stt_ms?, created_at |
| IncomeProof | id, worker_id, code, start, end, total, working_days, created_at |
| ShareLink | id, public_id (random, unique), worker_id, contractor_id, kind, lang, snapshot_json, snapshot_hash, created_at, expires_at (30 days), revoked_at?, first_viewed_at?, response? (agreed/disputed), reasons_json?, note?, responded_at?, response_seen_at? |
| PaymentClaim | id, share_link_id, amount, utr?, created_at, status (open/confirmed/dismissed), voice_log_id? |

Money columns use a `DecimalText` type (stored as exact text) so SQLite never rounds
through float. Batch `status` is not stored: open/closed is computed from pending pieces.

## AI extraction contract
The model returns `ParsedActions {actions: list[ParsedEvent] (at most 6, in spoken order),
language_detected}`; a bare single event is wrapped, so older fixtures still validate.
Each `ParsedEvent` (Pydantic, every field optional except `event_type`):
```
event_type: Literal["material_received","work_returned","rejected","payment","query","unknown",
                    karkhana: "order_created","work_given","payment_received","order_cost",
                    "material_issued","material_back"]
contractor_name, item, pieces, rejected_pieces, rate_per_piece, amount,
deduction_amount, deduction_reason, material_returned,
buyer_name, order_ref, due_said, description, material, quantity, unit (karkhana),
query_type (due | earnings_month | top_rejection | who_owes_most; karkhana also
            late_orders | profit_month | best_karigar),
date_said ("kal", "parso", "10 Dec", copied verbatim),
missing_fields: list[str], language_detected, confidence: float
```
`rejected_pieces` lets one sentence carry a return and a rejection ("180 wapas diye, 20
reject"). Numbers are floats in the LLM schema and become `Decimal` via `str()` before
any ledger use. Names and items always come back in Latin script so fuzzy matching works
for Devanagari and Gujarati input. Recorded real outputs live in `tests/fixtures/extract/`
(single events), `tests/fixtures/extract_multi/` (several events, spoken dates),
`tests/fixtures/extract_karkhana/`, `tests/fixtures/extract_munim/` (his questions) and
`tests/fixtures/extract_khata/` (material sentences and a register page photo).
`app/services/dates.py` turns `date_said` into a date in Python (word lists in
`app/i18n/date_words.py`); anything unclear or in the future asks "Kaunsa din?".

Free tier reality: Gemini allows about 20 requests/day per model per key, so the chain
(2 keys x 3 models + Groq) matters. A 429 cools that model down for Gemini's own
`retryDelay` (capped at 1 hour).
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
0. Vertex AI Gemini x each model, when `GCP_PROJECT` is set (service-account auth, no key).
1. Primary Gemini key x each model in `GEMINI_MODELS`
   (default `gemini-2.5-flash`, `gemini-3-flash-preview`, `gemini-3.1-flash-lite`).
2. Secondary Gemini key x the same models.
3. Groq (`GROQ_MODEL`, default `openai/gpt-oss-120b`), JSON mode with the schema in the prompt.

A 429 puts that key+model on cooldown for Gemini's own retry delay (60 s to 1 h).
Timeouts and 5xx also rest it for 60 s (seen live: one model hanging 10 s per request).
Invalid JSON just fails over. Each call has its own timeout (`LLM_TIMEOUT_S`, 6 s,
enforced on our side with a worker thread because Gemini rejects server deadlines under
10 s) and the whole chain stops after `LLM_TOTAL_BUDGET_S` (20 s). Output is
always validated by the same Pydantic schema, whichever provider answered.

The same order serves vision (parchi photos), TTS (Cloud TTS, Vertex Gemini TTS, AI
Studio Gemini TTS) and in-app-mic transcription (`app/ai/stt.py`: Vertex, AI Studio keys,
then Groq Whisper `GROQ_STT_MODEL`). Wispr Flow dictation needs none of this: its text
arrives in the composer box like typing.

## Request flow (HTMX)
1. `POST /compose` (text, optional `draft`) -> `ai.extract` -> `VoiceLog` row ->
   `services.compose.resolve` (Python: fuzzy contractor, FIFO batch, suggested rate) ->
   one of: `partials/compose_ask.html` (one question + chips, carries a signed draft),
   `partials/confirm_sheet.html` (swapped out-of-band into `#sheet-root`, carries a
   signed `PendingEvent`), or `partials/compose_notice.html`.
   A typed answer to a question is re-extracted together with the original sentence.
1a. `POST /compose/audio` (in-app mic, off with `IN_APP_MIC=false`): audio <= 2 MB ->
   `ai.stt` transcript -> the same pipeline as step 1; sheets show "Aapne kaha: ...".
   Audio stays in memory only.
2. `POST /compose/answer` (draft, field, value) -> a tapped chip fills exactly that field.
   Several actions in one sentence form a `Stack`: questions come one at a time
   ("2 / 3"), and the confirm sheet shows one card per action, each with a "keep" tick.
3. `POST /compose/confirm` (token, keep[], agreed[]) -> `services.events.apply_many`
   (all kept actions in one transaction, in order, placeholder ids for records made
   earlier in the same sentence swapped for real ones; every guard re-checked; a double
   tap cannot save twice) -> `HX-Redirect` to the same page with `?saved=1`.
4. `GET /tts?key=...` (signed text + language) -> cached WAV.
5. `GET /contractors/{id}` -> detail with agreed / changed badges per batch;
   `GET /share/{contractor_id}` -> preview of the short link message (and the full text
   as a toggle); `POST /share/{contractor_id}/send` creates the `ShareLink` (the only
   place one is made) and redirects to `wa.me`.
6. Public, no login: `GET /p/{public_id}` shows the frozen snapshot, Suno, agree /
   dispute and (with her UPI ID and money due) a UPI link + QR. `POST /p/{id}/respond`
   records one answer; `POST /p/{id}/paid` opens a `PaymentClaim`. Both are rate limited.
7. `POST /claims/{id}/review` opens the normal payment confirm sheet for a claim; her
   confirm saves the Payment and settles the claim. `POST /claims/{id}/dismiss`.
8. Karkhana mode (`Worker.mode == "karkhana"`): the same composer passes `mode` to the
   extractor (a karkhana prompt section) and resolves through
   `services/karkhana_compose.py`; work given to a karigar is the same `Batch`, linked to
   an order said in the same sentence ("ismein se") or by buyer name, never guessed.
   `GET /orders`, `GET /orders/{id}` (progress, margin, risk), `GET /orders/{id}/bill.pdf`,
   `POST /orders/{id}/send` (a `ShareLink` with `kind="bill"`; the buyer agrees and pays
   from `/p/{id}` like a statement). `/contractors?kind=karigar|buyer` lists his people.
9. Aaj Ka Munim: `GET /` puts the morning brief (`services/brief.py`) at the top of both
   Homes; it plays once a day by itself (a `brief_day` cookie), then only on Suno.
   `GET /vasooli` lists reminders (`services/vasooli.py`); each opens WhatsApp only on
   tap, and an overdue bill with no live link offers "send bill" instead. Questions
   reach `services/queries.py`, which hands his book's questions to
   `services/munim_answers.py`.
10. Paper khata import: `GET /khata` -> `POST /compose/khata` (photo + optional words
    about the page). `ai/vision.read_register` returns the same `ParsedActions` as a
    sentence; at most 10 rows go into one `Stack` (`source="photo"`), so the questions,
    the stacked confirm sheet and `apply_many` are the ones a sentence uses. The photo is
    never stored; `VoiceLog` keeps "[khata photo] ..." and the parsed rows.
11. Material per batch (karkhana): `material_issued` / `material_back` resolve in
    `karkhana_compose.py` to one of his open batches (one made earlier in the same
    sentence first; two candidates -> ask). Finished work with material still out is
    amber on his Home, in the brief and on the karigar's page;
    `POST /materials/{id}/settle` marks the rest as used.

## Testing
- Ledger and alerts: pure unit tests, table-driven, including the seed ₹640 case,
  ₹268/day fair-wage case, rate-cut and unreturned-rejection cases.
- Extraction: contract tests against saved JSON fixtures; one optional live smoke test
  marked `@pytest.mark.live`.
