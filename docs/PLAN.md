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
| 0 | Skeleton, tooling, `/healthz`, Cloud Run | Code done; first deploy pending billing |
| 0.5 | LLM failover chain (2 Gemini keys x 3 models, then Groq) | Done |
| 1 | Ledger engine + alerts, 100% tested | Done |
| 2 | Data model, demo seed, read-only screens | Done |
| 3 | Voice compose: extract, ask-back, confirm, save | Done |
| 4 | Suno (TTS) and WhatsApp statement | Todo |
| 5 | P0.5 polish: earnings, fair-wage meter, alert banners, quality bar | Todo |
| 6 | P1 stretch: language toggle, PIN, dictionary CSV | Todo |
| 7 | P2 for finale: parchi audit, income PDF, organiser view, persistence | Todo |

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

## Phase 5: P0.5 polish and demo hardening

- Earnings screen: week/month toggle, total, daily average, fair-wage meter.
- Alert banners with Suno (amber rate cut, red unreturned rejection).
- Quality bar from DESIGN.md section 7: 360px Gujarati with no overflow, 48px tap targets,
  Lighthouse accessibility >= 95, CSS < 50 KB, no layout shift on swaps.
- Rehearse the 90-second demo (PRODUCT.md section 8) on the live URL.

## Phase 6: P1 stretch (only if Phase 5 is done)

Language toggle in Settings, 4-digit PIN (hashed), craft dictionary CSV export for the
Wispr Flow Personal Dictionary, monthly earnings query.

## Phase 7: P2 for the finale (13 Dec)

Parchi (chit) photo audit with Gemini Vision, "Aamdani Pramaan" monthly income PDF,
organiser anonymised rate dashboard, private send-to-organiser share, UPI line in the
statement, offline draft queue, Litestream backup of SQLite to GCS.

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
11. **Event date is today.** "Kal" (yesterday) is not handled yet.
12. **Questions** ("kitne baaki?") get a "coming soon" notice until Phase 4.

Open question for Phase 5 (demo script): the seed already contains batch 1, so doing
demo steps 2-3 live adds a 4th batch and the spoken total becomes ₹1,180, not ₹640.
Options: say ₹1,180 on stage, or add a "Reset demo" button and a stage seed. Decide
before rehearsal.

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
