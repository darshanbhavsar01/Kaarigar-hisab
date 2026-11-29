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
| 1 | Ledger engine + alerts, 100% tested | Todo |
| 2 | Data model, demo seed, read-only screens | Todo |
| 3 | Voice compose: extract, ask-back, confirm, save | Todo |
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

Pure Python, no DB, no AI. Everything uses `Decimal` quantised to 0.01.

- `app/ledger/engine.py`
  - Inputs are small frozen dataclasses (`BatchIn`, `ReturnIn`, `RejectionIn`,
    `PaymentIn`) so the module never imports SQLModel.
  - `pending(batch)`, `earned(batch)`, `rejection_rate(...)`,
    `contractor_due(batches, payments)`, `match_batch_fifo(open_batches, item=None)`.
  - `format_inr(Decimal) -> "₹1,23,456.50"` (Indian grouping) lives in `app/i18n/`.
- `app/ledger/alerts.py`
  - `rate_cut(batches)`: amber when a new batch's rate < previous rate, same contractor + item.
  - `unreturned_rejection(...)`: red when any rejection has `material_returned=False`
    or contractor rejection rate >= 10%.
  - `fair_wage(earned, working_days, on_date)`: compares daily average with the wage
    table in `config.py` (effective-dated; Gujarat Zone I, 1 Oct 2026 to 31 Mar 2027:
    unskilled ₹524.50, semi-skilled ₹534.50). Labelled a benchmark, not a legal claim.
- `tests/test_ledger.py`, `tests/test_alerts.py`: table-driven. Must include:
  - the seed case: Rameshbhai due **₹640** (earned ₹1,340, paid ₹700);
  - fair wage **₹268/day** over 5 days;
  - rate cut ₹3.00 -> ₹2.50 on Aari embroidery;
  - batch 1 red flag (20 rejected, material not returned, 10%).
- Gate: `pytest --cov=app/ledger --cov-fail-under=100`.

## Phase 2: Data model, demo seed, read-only screens

- `app/models.py` (tables from ARCHITECTURE.md), `app/db.py` (engine, session dependency).
- `app/services/ledger_view.py`: loads rows, converts to Phase 1 dataclasses, returns
  view models (`schemas.py`). Routes and templates only render these.
- `app/seed.py`: Sunita ben + Rameshbhai (3 batches) + Sethji (1 clean, paid agarbatti
  batch), loaded on startup when `SEED_DEMO_DATA=true`.
- Screens (follow DESIGN.md exactly): onboarding (language cards, then name), Home
  (Kul baaki hero, alerts strip, recent activity), Contractors list, Contractor detail
  (stats, alerts, batch timeline, payments), bottom nav. Composer shown but inert.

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
5. **Confirm token.** Signed with `SECRET_KEY` via itsdangerous, expires after 10 minutes,
   so nothing is stored server-side until she confirms.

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
