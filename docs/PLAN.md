# Build Plan

Phase-by-phase plan for Round 2 (due **30 Nov 2026**) and the finale (**13 Dec 2026**).
Read `PRODUCT.md`, `ARCHITECTURE.md` and `DESIGN.md` first; this file says *in what
order* we build them and *how we split the work*.

Each phase ends with something demo-able, a green `pytest -q` + `ruff check .`, a commit
and a Cloud Run redeploy. If we run out of time, we stop at the last finished phase and
still have a working demo.

## Status

| Phase | Scope | Status |
| --- | --- | --- |
| 0 | Skeleton, tooling, `/health`, Cloud Run | Done (deployed) |
| 0.5 | LLM failover chain (2 Gemini keys x 3 models, then Groq) | Done |
| 1 | Ledger engine + alerts, 100% tested | Done |
| 2 | Data model, demo seed, read-only screens | Done |
| 3 | Voice compose: extract, ask-back, confirm, save | Done |
| 4 | Suno (TTS) and WhatsApp statement | Done |
| 5 | P0.5 polish: earnings, fair-wage meter, alert banners, quality bar | Done |
| 6 | P1 stretch: language toggle, PIN, dictionary CSV | Done |
| 7 | P2 for finale: parchi audit, income PDF, organiser view, persistence | Done (deployed) |

Update the Status column in the same commit that finishes a phase.

---

## Phase 0: Skeleton and first deploy

- `pyproject.toml`, `.venv` on Python 3.12, ruff + pytest configured.
- `app/main.py` (app factory, `/healthz`, placeholder home), `app/config.py`
  (pydantic-settings), `app/i18n/` (en, hi, gu, hinglish).
- `base.html` with design tokens; HTMX 2.0.4 and Alpine 3.14.8 vendored in `app/static/js`;
  Inter + Noto Sans Gujarati/Devanagari self-hosted in `app/static/fonts`.
- Tailwind v4 standalone CLI (not committed; see README) builds `app/static/css/app.css`,
  which **is** committed.
- `Dockerfile`, `.dockerignore`, `.gcloudignore`, `.env.example`.
- Deploy to Cloud Run (`asia-south1`) from a `git archive` export (see DEPLOYMENT.md);
  `GET /healthz` returns `{"status": "ok"}`.

## Phase 1: Ledger engine and alerts (the foundation)

Pure Python, no DB, no AI. Money is `Decimal` quantised to 0.01, rounding half-up.

- `app/ledger/engine.py`
  - Inputs are frozen dataclasses (`BatchIn`, `ReturnIn`, `RejectionIn`, `PaymentIn`)
    so the module never imports SQLModel. They validate themselves and raise
    `LedgerError` for impossible numbers (more pieces back than given, negative money).
  - `returned`, `rejected`, `pending`, `is_open`, `earned(batch, start, end)` (by return
    date), `rejection_rate`, `batch_rejection_rate`, `summarize(batches, payments)`
    -> `ContractorSummary` (earned, paid, agreed/disputed deductions, due, pending...).
  - `check_can_add(batch, pieces)`: call before saving a return/rejection.
  - `match_batch_fifo(batches, item=None)`: oldest open batch, ties broken by id.
  - `latest_rate(batches, contractor_id, item)`: the "suggested" rate for Phase 3.
  - `earnings_between(batches, start, end)`: for the Earnings screen and fair wage.
- `app/ledger/alerts.py`
  - `rate_cuts(batches)` and `rate_cut_for_new(...)` -> `RateCut` (amber).
  - `rejection_alerts(contractor_id, batches)` -> `UnreturnedMaterial` (red, per batch,
    pieces kept) and `HighRejection` (red, per batch and contractor-wide, >= 10%).
  - `contractor_alerts(...)`: all of the above, red first.
  - `fair_wage(earned, working_days, on)` -> `FairWage(daily_average, benchmark, ratio)`
    using `WAGE_TABLE` in `config.py` (effective-dated rows). A benchmark, not a legal claim.
- `app/i18n/numbers.py`: `format_inr` (₹1,23,456.50; whole rupees drop `.00` unless
  `always_paise=True`, used for rates) and `format_percent`.
- Tests: `tests/test_ledger.py`, `tests/test_alerts.py`, `tests/test_numbers.py`, with the
  demo ledger in `tests/demo_case.py`. Pinned: Rameshbhai due **₹640** (earned ₹1,340,
  paid ₹700), **₹268/day** (51.1% of ₹524.50), rate cut ₹3.00 -> ₹2.50, batch 1 red flags.
- Gate: `pytest -q --cov=app.ledger --cov=app.i18n.numbers --cov-fail-under=100`.

## Phase 2: Data model, demo seed, read-only screens

- `app/models.py` (tables from ARCHITECTURE.md), `app/db.py` (engine, session dependency).
- `app/services/ledger_view.py`: loads rows, converts to Phase 1 dataclasses, returns
  view models (`schemas.py`). Routes and templates only render these.
- `app/seed.py`: Sunita ben + Rameshbhai (3 batches) + Sethji (1 clean, paid agarbatti
  batch), loaded on startup when `SEED_DEMO_DATA=true`.
- Screens (follow DESIGN.md exactly): onboarding (language cards, then name), Home
  (Kul baaki hero, alerts strip, recent activity), Contractors list, Contractor detail
  (stats, alerts, batch timeline, payments), bottom nav. Composer shown but inert.

As built:
- Who is using the app: a signed cookie (`kh_worker`, itsdangerous) holds the worker id;
  no cookie -> `/onboarding` (HTMX requests get an `HX-Redirect` header instead).
- "Demo dekhiye (Sunita ben)" on onboarding logs straight into the seeded demo worker.
  The demo worker starts in Hinglish (readable for judges); Settings switches language.
- Seed dates are relative to today: Rameshbhai on 5 working days in the last 10 days,
  Sethji ~40 days ago, so the ₹268/day figure holds on any judging day.
- Home alert strip: max 2, red first, at most one per batch, so the demo shows the
  unreturned-material flag and the rate cut.
- Settings already has the language switch and "change user" (logout).
- Earnings is a placeholder until Phase 5; "Hisaab bhejo" and the composer Send button
  are visibly disabled until Phases 4 and 3.
- Icons: Lucide 0.460.0 SVGs in `app/templates/icons/`, stroke 1.75, via the `icon()` macro
  in `partials/ui.html`. CSS is 17.6 KB.
- Tests: `tests/conftest.py` (in-memory DB, `client`, `demo_client`),
  `test_seed_and_views.py`, `test_pages.py`.

## Phase 3: Voice compose pipeline (the core of the demo)

- `schemas.ParsedEvent` per the AI contract in ARCHITECTURE.md.
- `app/ai/prompts.py`: system prompt + few-shot examples in Gujarati, Hindi, Hinglish,
  covering self-corrections ("200 nahi 180") and number words (bees, pachaas, dedh sau).
- `app/ai/extract.py`: calls `llm.get_chain().generate(...)` (failover chain, already
  built and tested in `app/ai/llm.py`), temperature 0, `response_schema`;
  on any failure the UI says "Dobara boliye".
- Contractor fuzzy match with rapidfuzz in Python; on a tie, ask which one.
- Missing field -> `partials/ask_back.html` (one question + quick-reply chips).
  Known contractor + item without rate -> pre-fill last rate, marked "suggested".
- `POST /compose` -> confirm sheet with a signed token (itsdangerous) holding the
  ParsedEvent and the matched batch. `POST /compose/confirm` -> `services/events.apply`
  -> Home refresh via `hx-swap-oob` + toast. Every call writes a `VoiceLog` row.
- `tests/test_extract_contract.py` against saved JSON fixtures; one `@pytest.mark.live`.

As built:
- Flow: `POST /compose` -> ask-back bubble | confirm sheet | notice; chips post to
  `/compose/answer`; "Haan, sahi hai" posts to `/compose/confirm`, which reloads the same
  page with `?saved=1` (toast + fresh numbers). Simpler and safer than patching several
  page sections out-of-band. The sheet itself is swapped out-of-band into `#sheet-root`
  so it sits above the nav.
- "Badlo" closes the sheet and puts her sentence back in the composer.
- Fake extractor in tests (`app.dependency_overrides[get_extractor]`); recorded real LLM
  outputs in `tests/fixtures/extract/`; `tests/test_compose_live.py` rehearses demo steps
  2 and 3 through the real chain (`pytest -m live -k demo`).
- Also verified in a real browser (Edge via Playwright, local only): ask-back chip,
  sheet, Badlo refill, confirm, toast, messy return with red flag, totals update.

## Phase 4: Suno (listen) and WhatsApp statement

- `app/ai/tts.py`: Cloud TTS `gu-IN` / `hi-IN`, MP3 cached by text hash (memory + `/tmp`),
  `GET /tts?key=...`. Pre-generate seed phrases on startup.
- Read-back sentences come from i18n templates filled with ledger numbers; the AI never
  writes a number she hears.
- `app/services/statements.py`: polite statement (batches, payments, total due), no
  accusatory words. `/share/{contractor_id}` -> WhatsApp-style preview + `wa.me` link.
- Queries: "kitne baaki hai" (due) and "is mahine kitna kamaya" (month earnings) answer
  on screen and by voice.

As built:
- Speech uses **Gemini TTS** models on the AI Studio keys (Cloud TTS needs GCP billing,
  which is off). Order: secondary key first (spreads quota away from text extraction),
  models `gemini-3.8-flash-lite-tts`, `gemini-3.1-flash-tts-preview`,
  `gemini-2.5-flash-preview-tts`; Cloud TTS goes first when `CLOUD_TTS_ENABLED=true`.
  Output is WAV (Gemini returns PCM/WAV; no ffmpeg needed). ~3 s first play, cached by
  text hash in memory + `TTS_CACHE_DIR` (`/tmp/tts_cache` on Cloud Run).
- `/tts?key=` carries a signed `[text, lang]`, so audio works on any instance and the
  text cannot be swapped. No startup pre-generation (it would burn free-tier quota);
  the cache fills on first play.
- Hinglish is spoken from the Devanagari (`hi`) strings; every table has a hidden
  `_lang` key so services can find the speech strings (`speech_strings(t)`).
- `services/speech.py` builds every spoken sentence from ledger numbers ("640 रुपये",
  "2 रुपये 50 पैसे"). The confirm sheet and question answers auto-play once.
- Questions (`services/queries.py`): due (one contractor or total, with its top two
  insights), earnings (last 30 days + fair wage), top rejection. If the model leaves
  `contractor_name` empty, a name she actually said is found in the sentence.
- Statement (`services/statements.py`): gu/hi/hinglish, batches with taken/returned/
  rejected/pending and rate, payments, totals, balance. Agreed deductions shown;
  disputed ones are not mentioned. `/share/{id}` previews it as a WhatsApp bubble with a
  language toggle and a `wa.me` link (phone number if known, else WhatsApp asks).

## Phase 5: P0.5 polish and demo hardening

- Earnings screen: week/month toggle, total, daily average, fair-wage meter.
- Alert banners with Suno (amber rate cut, red unreturned rejection).
- Quality bar from DESIGN.md section 7: 360px Gujarati with no overflow, 48px tap targets,
  Lighthouse accessibility >= 95, CSS < 50 KB, no layout shift on swaps.
- Rehearse the 90-second demo (PRODUCT.md section 8) on the live URL.

As built:
- Earnings: rolling 7 / 30 days (not calendar months), total, working days, daily
  average, fair-wage meter (amber below the benchmark), plain sentence + benchmark note,
  per-contractor breakdown. Suno reads it out.
- Every card with numbers has Suno: Home total, contractor cards, contractor detail,
  alert banners, confirm sheet, question answers, earnings.
- Alerts name their batch ("Aari embroidery (21 Nov): ..."). Home and answers show at
  most two: red first, one per topic (rejections vs rate) before repeats.
- Settings -> "Demo dobara shuru karo" resets the demo ledger (demo worker only).
- Quality bar, checked in Edge at 360px in Gujarati: axe-core WCAG A/AA violations: 0
  on every screen incl. confirm sheet and answer card; no horizontal scroll; tap targets
  >= 48px; CSS 20 KB. Lighthouse itself was not run (no Node); axe is the engine
  Lighthouse's accessibility score uses.
- Demo rehearsed end to end in the browser: see `docs/DEMO.md` for the exact script,
  numbers and timings. Re-run on the live URL once deployed.

## Phase 6: P1 stretch (only if Phase 5 is done)

Language toggle in Settings, 4-digit PIN (hashed), craft dictionary CSV export for the
Wispr Flow Personal Dictionary, monthly earnings query.

As built:
- Language toggle (Phase 2) and the earnings question (Phase 4) were already done.
- **PIN lock** (`services/pin.py`, `routers/pin.py`): Settings -> set a 4-digit PIN
  (typed twice). Stored as PBKDF2-SHA256, 200k iterations, random salt. With a PIN, the
  app asks for it after 30 minutes without use (signed `kh_unlock` cookie, refreshed on
  every request by a small middleware) or right away via "Abhi taala lagao". Unlock
  screen is a big PIN pad that submits itself at 4 digits. 5 wrong tries -> 5-minute
  lockout (in memory; fine for one Cloud Run instance). "PIN bhool gaye?" switches user,
  so a forgotten PIN never exposes her ledger.
- The shared demo worker: logging in via "Demo dekhiye" counts as unlocked, so a PIN one
  visitor sets cannot lock out the next; "Demo dobara shuru karo" clears it.
- **Wispr Flow dictionary** (`services/dictionary.py`): two downloads in Settings,
  following Wispr Flow's bulk-import rules (CSV, no header, RFC 4180 quoting, max 1,000
  entries, entries up to 60 characters):
  `kaarigar-words.csv` (one column: her contractor names and items first, then craft
  and number words like aari, zari, agarbatti, bhaav, dodh, adhi) and
  `kaarigar-corrections.csv` (two columns: "Ramesh bhai" -> "Rameshbhai",
  "Seth ji" -> "Sethji", "agar batti" -> "agarbatti").
  Import in the Wispr Flow desktop app: Dictionary -> Import.
- Checked in Edge at 360px: PIN pad, wrong/right PIN, CSV download; axe violations 0.

## Phase 7: P2 for the finale (13 Dec)

Parchi (chit) photo audit with Gemini Vision, "Aamdani Pramaan" monthly income PDF,
organiser anonymised rate dashboard, private send-to-organiser share, UPI line in the
statement, offline draft queue, Litestream backup of SQLite to GCS.

As built:
- **Parchi audit** (`/parchi`, `ai/vision.py`, `services/parchi.py`): photo (camera on
  phones) -> Gemini vision transcribes lines only (Groq has no vision, so the chain
  skips it for images) -> Python compares each line with her batches: same item, prefer
  the batch whose given/returned pieces match, then rate and pieces. Shows "N fark mile"
  with per-line notes and both totals. The photo is never stored; the parsed JSON goes
  to `VoiceLog` (event_type `parchi`). Verified live: a chit saying Aari 200 x 2.50
  against her 3.00 record is flagged.
- **Aamdani Pramaan** (`/earnings/pramaan.pdf`, `services/pramaan.py`): last-30-day
  income PDF (fpdf2 + HarfBuzz shaping, Noto fonts in `app/assets/fonts`), labels in
  English + her language, per-contractor table, honest note (self-recorded, confirmed
  at the time, not verified by contractors). Each PDF gets a code stored in
  `IncomeProof`; public `/verify/{code}` shows first name, area, period and total.
- **Organiser view** (`/organiser`, `services/organiser.py`): off unless `ORGANISER_CODE`
  is set; code login sets a signed cookie. Counts only workers who opted in (Settings ->
  Sanstha, off by default), names no worker, hides any item/contractor group with fewer
  than 3 workers. Shows rate min/median/max per item and, per contractor, rejection %,
  how many saw a rate cut and how many did not get rejected material back. Four
  anonymous sample workers (`is_sample`) are seeded so the demo has a cluster.
- **Private note to organiser** (`/share/{id}?to=organiser`): totals plus rejection %,
  disputed deductions and every alert, which the polite contractor statement omits.
- **UPI line**: Settings -> UPI ID; the statement adds "UPI se bhejein: ..." when due.
- **Offline draft queue** (composer): a send that fails for lack of network keeps the
  sentence in this phone's localStorage; a "N baaki · Bhejo" chip resends it later.
  It still goes through the confirm sheet. (Works while the page is open; no service
  worker.)
- **Litestream** (`deploy/run.sh`, `deploy/litestream.yml`): with `LITESTREAM_BUCKET`
  set, SQLite is restored from GCS on start and streamed back every second.
- **Migrations**: `db.add_missing_columns()` adds new nullable/defaulted columns to
  existing SQLite files on startup (create_all never alters tables).
- **Health path** is `/health`: the Cloud Run front end answers `/healthz` itself.
- Checked in Edge at 360px: axe violations 0 on home, parchi result, settings, private
  note, verify, organiser; offline -> online resend works.
- Live URL: https://kaarigar-hisaab-481725276131.asia-south1.run.app

---

## Decisions taken (gaps in the specs)

1. **Deductions.** A payment's deduction reduces the due only if she confirms it as
   agreed. The confirm sheet shows a "Kataui manzoor hai?" (deduction agreed?) toggle,
   defaulting to yes. Unagreed deductions are stored with `deduction_agreed=False`,
   do not reduce the due, and appear as "disputed" on contractor detail.
   Adds `deduction_agreed: bool` to `Payment`.
2. **Fair-wage window.** The ₹268/day demo figure is Rameshbhai's ₹1,340 over 5 days.
   Seed Sethji's batch and payment in the **previous** month so this month's figure stays
   ₹268/day; earnings views default to "this month".
3. **Languages.** Worker language is `gu`, `hi` or `hinglish`. UI strings live in
   `app/i18n/{en,hi,gu,hinglish}.py` (en kept for judges and as the fallback). Hinglish
   is Hindi in Latin script ("Haan, sahi hai"). Spoken Hinglish read-back uses the
   `hi-IN` voice with the Devanagari (`hi`) template so pronunciation is correct.
4. **Tailwind v4.** Tokens live in `app/static/css/input.css` under `@theme` (v4 has no
   JS config file). Utilities are named after tokens: `bg-brand`, `text-text-muted`,
   `rounded-card`, `text-display`.
5. **Rejection red flag granularity.** Besides the spec's contractor-wide >= 10% rule,
   a single batch at >= 10% also raises `HighRejection` (with its `batch_id`). This is
   what makes demo batch 1 red: contractor-wide it is only 4.7%.
6. **Over-payment.** If paid + agreed deductions exceed earnings, `due` goes negative
   (an advance she owes back); the UI shows it as "advance", never hides it.
7. **Confirm token.** Signed with `SECRET_KEY` via itsdangerous, expires after 15 minutes,
   so nothing is stored server-side until she confirms.
8. **FIFO with room.** A return/rejection attaches to the oldest open batch (of the named
   item, if any) *that has enough pending pieces*. So "180 wapas diye" after taking a new
   200-piece batch goes to that batch, not to an older one with 20 left. Shown on the sheet.
9. **No contractor named on a return.** If exactly one contractor has open work, use it
   (shown on the sheet); otherwise ask with chips. Receipts and payments always ask.
10. **Item is required for a new batch.** If not said, ask "Kaunsa kaam?" with her items.
    Spoken items snap to her existing spelling (fuzzy >= 85) so rates can be suggested.
11. **Event date.** Closed in Phase 10: spoken days ("kal", "parso", "10 Dec", "somvar") resolve in `app/services/dates.py`; unclear days ask one question.
12. **Questions** ("kitne baaki?") get a "coming soon" notice until Phase 4.

13. **Demo total.** The seed keeps PRODUCT.md's numbers (₹640, ₹268/day). The live steps
    add a batch, so the spoken answer is ₹1,180 ("₹640 + today's ₹540"). A "Reset demo"
    button restores ₹640 before each run. A special stage seed was rejected: it would
    lose either the rate-cut alert or the ₹268/day figure.
14. **Speech provider.** Gemini TTS until billing is on; WAV instead of MP3.
15. **Earnings windows** are rolling 7 / 30 days, so "is mahine kitna kamaya" answers
    for the last 30 days.

## Working together

- Branch per phase or feature: `feat/phase-1-ledger`, `feat/compose-ui`. Open a PR into
  `main`; the other person reviews.
- Phases 1 and 2 can run in parallel: one person on `app/ledger/` + tests, the other on
  `models.py`, `seed.py` and templates. Agree on the Phase 1 dataclasses first.
- Phase 3 can split into backend (`ai/`, `services/events.py`) and UI (confirm sheet,
  ask-back, composer).
- Before every commit: `ruff format . && ruff check . && pytest -q`.
- Commit messages: conventional commits (`feat(ledger): ...`, `fix(ui): ...`).
- Never commit `.env`, keys, the SQLite file or the Tailwind binary.
