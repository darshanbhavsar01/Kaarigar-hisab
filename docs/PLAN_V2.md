# Build Plan v2: from solo diary to two-sided voice hisaab

Finale build plan, **1 Dec to 13 Dec 2026**. Phases 0-7 (`docs/PLAN.md`) are done and
deployed; this plan builds on them without breaking the Round 2 demo.

Read with: `PRODUCT.md`, `ARCHITECTURE.md`, `DESIGN.md`. Same rules as before: every
phase ends demo-able, `ruff check .` + `pytest -q` green, one commit, one Cloud Run
redeploy. If time runs out, we stop at the last finished phase.

## Status

| Phase | Scope | Target | Status |
| --- | --- | --- | --- |
| 8.0 | Round 2 submission checklist (public repo, docker-compose, no-key start, video, deck) | 30 Nov | Code done (compose, no-key notices, arm64); repo public, video, deck pending |
| 8.1 | English as a full product language (gu, hi, hinglish, **en**) | 1 Dec | Done |
| 8 | Trust loop: live Digital Parchi `/p/{id}`, agree / dispute, UPI link + QR | 1-3 Dec | Done (not yet redeployed; UPI apps untested) |
| 9 | Voice reliability: Wispr Flow first, Gemini (AI Studio / Vertex AI) for audio fallback | 3-5 Dec | Code done; Vertex setup + redeploy pending (DEPLOYMENT.md) |
| 10 | Multi-action voice dump + spoken dates ("kal", "10 Dec") | 5-7 Dec | Done |
| 11 | Karkhana mode: karigars, buyers, orders, margin, delivery risk, bill PDF | 7-9 Dec | Done |
| 12 | Aaj Ka Munim: morning brief, vasooli queue, business questions | 9-10 Dec | Done |
| 13 | Stretch: paper khata photo import, material issued per batch | 10-11 Dec | Done |
| 14 | Feature freeze: seed, demo script, two-phone rehearsal | 11-13 Dec | |

Cut line: if Phase 11 is not done by the end of **9 Dec**, skip 13 entirely and do only
the morning brief from 12. Never start a phase on 11 Dec or later.

---

## The pitch, sharpened

> "Today the seth keeps the only record. Kaarigar Hisaab makes it a **shared** record:
> she speaks it, he taps 'Haan, theek hai' on WhatsApp, and both sides hold the same
> verified hisaab, with UPI one tap away."

Two sides of **one** relationship, not two separate apps:

| Side | Who | What they get | App install |
| --- | --- | --- | --- |
| Karigar mode (built) | Sunita ben, home worker | Voice diary, dues, alerts, Pramaan, **now verified by the seth** | Yes (web app) |
| Counterparty link (new) | Rameshbhai or a boutique, any phone | Live parchi, Suno, Agree / Fark hai, UPI pay | **No** (just a link) |
| Karkhana mode (new) | Rameshbhai's workshop: karigars out, buyers in | Orders, karigar batches, margin, delivery risk, bills, collections, morning brief | Yes, same app |

The demo universe is one consistent story: **Rameshbhai runs "Ramesh Embroidery Works"**,
gets orders from Meera Boutique, and gives the work out to Sunita ben, Farida and Meena.
In his karkhana book, Sunita's due is **₹640**, the same number her own book shows. That
match is the punchline of the trust loop.

Why this order of phases: the trust loop (8) is deterministic, needs no new AI quota and
is the biggest change judges will see. Voice (9, 10) is the hackathon theme and depends
on Wispr credits, which we request on day 0. Karkhana mode (11) is the biggest build and
reuses everything before it.

---

## Changes to the research plan (and why)

1. **One two-sided story, not a "dual-role" pivot.** Making the karkhana owner the hero
   throws away the strongest line we have ("for the woman the shop forgets to pay").
   Instead, the seth enters through the parchi link with zero install, and karkhana mode
   is the reason he keeps using it. Same Small Business fit, no lost story.
2. **Karkhana mode reuses the ledger engine as-is.** A karigar batch in his book is the
   same maths as a contractor batch in hers (pieces in, returned, rejected, rate, paid,
   due); only labels and money direction change. New maths is limited to orders and
   margins in a new `app/ledger/orders.py`.
3. **Verification is tied to a snapshot.** "Verified" means: the exact numbers in a
   stored snapshot (with a SHA-256 hash) were agreed through a link sent on WhatsApp.
   If a batch changes afterwards, its badge drops to "changed since agreed". Without this,
   "verified" would be meaningless after the next entry.
4. **Honest wording.** The link proves that whoever held the WhatsApp link agreed, not
   KYC. The Pramaan PDF says "acknowledged by the contractor via a shared link on <date>",
   never "verified by the contractor's identity".
5. **"I paid" never writes a payment.** The counterparty's "Maine bhej diya" (with an
   optional UTR) creates a *claim*. She confirms receipt through the normal confirm sheet.
   Rule 3 (nothing saves without her confirmation) stays intact.
6. **No Wispr Flow API.** Wispr gives API access only to companies it approves, so we do
   not plan on it. **Wispr Flow is the only dictation tool users and judges see**: the
   composer is built for Wispr Flow dictation, the hint says "Wispr Flow se boliye", the
   dictionary export feeds Wispr's Personal Dictionary, and the demo uses only Wispr Flow.
   Server-side audio understanding (for devices without Wispr Flow) uses **Gemini**, on
   Vertex AI (GCP project, no API key) first and the AI Studio keys after.
7. **Browsers do not record a format Gemini accepts.** Chrome's `MediaRecorder` gives
   webm/opus and iPhone gives mp4/aac; Gemini takes wav, mp3, aac, ogg or flac. The server
   converts to 16 kHz mono FLAC with PyAV (`av`, ffmpeg bundled in the wheel, no apt
   packages).
8. **Cut or shrink.** Full godown inventory becomes "material issued and returned per
   batch" (it extends our existing unreturned-material story). QR bundle tags are cut.
   GST invoice becomes a plain "Bill" (no GSTIN or tax maths, no "tax invoice" claim).
9. **Claims discipline (PRODUCT.md section 10).** The research table names products and
   numbers we have not verified (e.g. BoutiqueAI, VogueDesk, Soi Dhaga, okuBala.ai,
   Handoff.ai, "5-15% material leakage", the *zhiga dan* term). Keep them out of the pitch
   unless each one is checked with a source. Khatabook, Jobber, Joist and Treinta are real
   and safe to mention as patterns.
10. **Library choices.** `segno` for QR (pure Python, SVG and PNG without Pillow) instead
    of `qrcode`. `av` for audio conversion. No other new dependencies.
11. **Vertex AI on Cloud Run.** The AI Studio free tier allows about 20 requests per model
    per day, which is too little for a finale with more voice and several entries per
    sentence. On Cloud Run, `google-genai` with `vertexai=True` uses the service account
    (no key, billed to GCP credits, much higher quota). AI Studio keys and Groq stay as
    the fallback chain, so local runs and judges' Docker runs still work.
12. **English is a full language.** Judges, urban karkhana owners and boutique buyers read
    English. It becomes a fifth choice on the onboarding cards, in statements, Suno
    (`en-IN` voice), the PDFs and the extractor prompt (Phase 8.1).

---

## Phase 8.0: Round 2 submission (30 Nov, by 11:59 pm, one submission only)

Do not start schema changes on `main` before submitting. Checked against the repo on
30 Nov:

| Requirement | Today | Action |
| --- | --- | --- |
| Public GitHub repo | **Private** | Make it public (history scanned: no keys, no `.env`, no `CLAUDE.md` ever committed). Run the `git ls-files` STOP check first. |
| `docker-compose.yml`, one command | **Missing** | Add it: build `.`, `ports: - "8080:8080"`, `SEED_DEMO_DATA=true`, a named volume for `/srv/data`, `env_file` marked optional so it starts without `.env`. |
| Opens on the port, shows the app | Untested in Docker | `docker compose up` on a clean clone -> onboarding screen on `localhost:8080`. |
| Starts without any keys | Starts, but voice says "Dobara boliye" | Show a clear "AI key not set" notice when no LLM/TTS provider is configured; Suno shows "Voice key not set". Everything else (seed, ledger, share, PDF) works without keys. |
| Works on Apple Silicon | **Risk:** Dockerfile installs the amd64 Litestream `.deb` | Pick the `.deb` by `TARGETARCH` (amd64 / arm64), or set `platform: linux/amd64` in compose. Litestream only runs when `LITESTREAM_BUCKET` is set. |
| `.env.example` | Present | Add a comment that every value is optional. |
| ~300+ lines of own code | ~5,000 lines | Nothing. |
| Demo video, YouTube, <= 3 min | | Record the current `docs/DEMO.md` script with Wispr Flow visible on screen. |
| Pitch deck PDF (text, not pictures) | | Sections below in "Pitch deck content". |
| Live link (optional bonus) | Deployed | Redeploy after the fixes above; set `min-instances 1` during review if credits allow. |

Then:
- `git tag round2` on the submitted commit so it can always be redeployed.
- Ask the organisers for the finale rubric and demo length; tailor Phase 14.
- Update `CLAUDE.md` (local only): the two-sided story, English as a language, Wispr Flow
  as the only user-facing dictation tool, and `docs/PLAN_V2.md` in the reading list.
- Update `PRODUCT.md` section 2 (users) with the counterparty and karkhana owner rows.

**Done when:** a fresh clone starts with `docker compose up` and no `.env`, repo is
public, video and deck are submitted.

---

## Phase 8.1: English as a full language (1 Dec)

English strings already exist (`app/i18n/en.py`) as the fallback. Make `en` a
first-class choice:
- `Worker.language` accepts `en`; onboarding shows four cards (ગુજરાતી / हिंदी / Hinglish /
  English); Settings language switch.
- Statements, private note, Pramaan PDF labels, read-back and Suno in English (`en-IN`
  voice on Cloud TTS; Gemini TTS fallback). Spoken numbers in Indian style ("six hundred
  forty rupees", lakh not hundred thousand) from `services/speech.py`.
- Extractor prompt: English and Indian-English few-shots ("Took 200 pieces from
  Rameshbhai at 3 rupees", "Got 400, he cut 100 for advance"); recorded fixtures.
- Wispr Flow dictionary export works unchanged.
- Tests: every i18n table has the same keys (already a pattern); English statement and
  speech snapshots; no overflow at 360px.

**Done when:** a full demo run works in English: onboarding, voice entry, confirm, Suno,
statement, PDF.

---

## Phase 8: Trust loop (Digital Parchi, agree / dispute, UPI)

**Goal:** she taps Share; WhatsApp sends a short message + link; Rameshbhai opens
`/p/{id}` on any phone with no login, hears it, taps "Haan, theek hai" or "Fark hai";
her app shows a verified badge, and he can pay her by UPI from the same page.

### Data model (new tables, `create_all` adds them)
- `ShareLink`: `id`, `public_id` (random, `secrets.token_urlsafe(16)`, unique index),
  `worker_id`, `contractor_id`, `kind` ("statement" now, "bill" in Phase 11), `lang`,
  `snapshot_json`, `snapshot_hash`, `created_at`, `expires_at` (30 days), `revoked_at?`,
  `first_viewed_at?`, `response?` ("agreed" | "disputed"), `reasons_json?`, `note?`,
  `responded_at?`.
- `PaymentClaim`: `id`, `share_link_id`, `amount`, `utr?`, `created_at`, `status`
  ("open" | "confirmed" | "dismissed"), `payment_id?`.

### Logic (deterministic, tested)
- `app/services/snapshot.py`: `build_snapshot(ledger)` -> frozen dict of batches
  (id, item, date, pieces_in, returned, rejected, rate), payments, totals, due;
  `snapshot_hash()` = SHA-256 of canonical JSON (sorted keys, Decimal as str).
- `app/ledger/verify.py` (pure, 100% coverage): `batch_verification(current, agreed_snapshots)`
  -> per batch `verified` | `changed_since_agreed` | `not_shared`; `verified_total(...)`.
- `app/services/upi.py`: `upi_uri(vpa, payee_name, amount, note, ref)` builds
  `upi://pay?pa=&pn=&am=&cu=INR&tn=&tr=` with URL encoding, `am` always 2 decimals,
  VPA validated with a regex; `qr_svg(uri)` via `segno`. Amount comes only from the
  ledger due, never from the AI.
- `app/services/sharing.py`: create link (only when she taps Share), read by public id
  (404 if expired / revoked), record the first view, record a response once (a second
  response is refused; she can send a fresh link).

### Routes and screens
- `GET /p/{public_id}`: public page (no cookie, `noindex`, no worker phone shown).
  Header "Sunita ben ka hisaab", batches table, totals, big due, **Suno** in the chosen
  language with a language pill, buttons **Haan, theek hai** / **Fark hai**. Dispute shows
  reason chips ("Piece kam hain", "Bhaav alag hai", "Payment nahi gina", "Reject galat") +
  optional short note. If her UPI ID is set and due > 0: **UPI se ₹640 bhejo** (intent link)
  + QR (for a laptop screen) + **Maine bhej diya** (optional UTR).
- `POST /p/{public_id}/respond`, `POST /p/{public_id}/paid`: simple forms, rate limited
  in memory (one instance), CSRF-safe because they change only that link's own row.
- Share preview (`/share/{id}`): the WhatsApp text becomes a short polite summary + the
  link. The old full-text statement stays as a toggle ("Poora hisaab text mein").
- Her side: Home activity row + toast "Rameshbhai ne hisaab maana ✓" / "Rameshbhai ne fark
  bataya: Bhaav alag hai"; contractor detail shows badges per batch; an open
  `PaymentClaim` shows a chip "Rameshbhai: ₹640 bheja (UTR ...) - Mila?" that opens the
  normal payment confirm sheet prefilled.
- Pramaan PDF: adds "Contractor-acknowledged: ₹X of ₹Y" and the agreed date per contractor.

### Edge cases to test
Expired / revoked / unknown link -> friendly 404. Double tap agree -> one response.
Batch changed after agreement -> "changed since agreed". Due <= 0 -> no UPI block. No
UPI ID -> no UPI block, a hint in Settings. Demo reset clears links and claims.

### Caveats
UPI intent links to personal UPI IDs behave differently across apps (some warn or
refuse); the QR scan is the reliable path, so always show both. Test on GPay, PhonePe and
Paytm before the demo.

**Done when:** two browsers (her app, his link) show agree -> badge, dispute -> reason on
her Home, "Maine bhej diya" -> claim -> confirm sheet -> due drops. Redeployed.

**Prompt for Claude:**
> Read CLAUDE.md, docs/PLAN_V2.md (Phase 8) and the existing statements.py, pramaan.py,
> ledger_view.py. Plan Phase 8 first, then build it: ShareLink + PaymentClaim models,
> snapshot + verify (pure, 100% tested), upi.py with segno, the public /p page, her-side
> badges and claim chip, Pramaan line. All strings in the 4 i18n files. Stop and show me
> the plan before writing code.

---

## Phase 9: Voice reliability (Wispr Flow first, Gemini behind it)

**Goal:** Wispr Flow is the dictation tool everyone sees and the demo uses. Behind it, the
AI chain gets enough quota for the finale, and a device without Wispr Flow still works.

### What the user sees (Wispr Flow only)
- The composer stays a plain textarea built for Wispr Flow dictation (desktop, and the
  Wispr Flow phone app where available). The hint chip says "Wispr Flow se boliye" and
  links to a short "How to dictate with Wispr Flow" sheet (install, import our dictionary
  CSV, hotkey).
- The demo and video use only Wispr Flow.
- Fallback for a device without Wispr Flow: a small, secondary "Wispr Flow nahi hai?
  Yahan boliye" link (not a big mic button) that records in the browser. Turned off with
  `IN_APP_MIC=false`, which is what we set for the demo and video.
- `VoiceLog.source`: `wispr` (sentence arrived in the textarea; we cannot detect Wispr
  for sure, so typed text is counted here too and labelled "dictated or typed") |
  `browser_audio`. Plus `stt_ms` for audio.

### Model chain (`app/ai/llm.py` gains a Vertex provider)
1. **Vertex AI Gemini** when `GCP_PROJECT` is set (`google-genai`,
   `vertexai=True`, `location` from `VERTEX_LOCATION`, default `global`, so newer models
   are available). Cloud Run's service account needs `roles/aiplatform.user`; enable
   `aiplatform.googleapis.com`. No key; billed to GCP credits; keep the budget alert.
2. AI Studio Gemini keys (primary, secondary) x models, as today.
3. Groq (text only; Whisper `whisper-large-v3` for audio).
The same chain serves text extraction, vision (parchi, khata import) and TTS ordering.
Judges' Docker runs with no keys still start (Phase 8.0 "key not set" notice).

### Audio fallback path (`app/ai/stt.py`)
- `app/static/js/mic.js`: one small vendored file (~25 lines) for tap-to-record with
  `MediaRecorder`; max 30 s; posts the blob to `/compose/audio`. A deliberate, documented
  exception to "inline scripts under 10 lines", explained in Python terms in its comments.
- `POST /compose/audio` (UploadFile, <= 2 MB, audio/* only) -> PyAV converts to 16 kHz
  mono FLAC -> Gemini (Vertex, then AI Studio) with "transcribe exactly in the spoken
  language and script, do not translate", plus her contractor names and items as hints
  (reuse `services/dictionary.words`) -> Groq Whisper as the last fallback.
- The transcript goes through the **same** `/compose` pipeline. The confirm sheet shows
  "Aapne kaha: ..." and "Badlo" puts it in the box. Audio is never stored.
- Later optimisation only if latency needs it: one Gemini call returning
  `{transcript, actions}` instead of transcribe-then-extract.

### Tests
Fake STT in tests (like the fake extractor); audio conversion unit test with a tiny webm
fixture; Vertex provider unit-tested with a fake client; one `@pytest.mark.live` each.

**Done when:** live URL runs on Vertex (logs show provider), AI Studio keys removed ->
still works; a phone without Wispr Flow can record a Gujarati sentence -> confirm sheet in
under 5 s; with `IN_APP_MIC=false` only the Wispr Flow path is visible.

---

## Phase 10: Multi-action voice dump + spoken dates

**Goal:** one breath creates several entries: "Ramesh ko 200 piece diye 3 rupiya, kal ke
150 wapas aaye, aur 500 rupiya mile" -> one stacked confirm sheet -> **Sab sahi hai**.

- Schema: `ParsedActions { actions: list[ParsedEvent] (max 6), language_detected }`.
  Single-event fixtures keep passing by wrapping (`actions=[event]`). Prompt gets
  multi-action few-shots in gu / hi / hinglish.
- `ParsedEvent` gains `date_said: str | None` (verbatim: "kal", "parso", "10 Dec",
  "somvar"). `app/services/dates.py` resolves it in Python against today (word lists in
  i18n); unknown -> ask one question. This also closes decision 11 in PLAN.md.
- Resolution: each action goes through the existing `compose.resolve`. If any needs a
  question, ask **one** question at a time, labelled "1 / 3". FIFO matching runs across
  the stack in order (a batch created by action 1 can receive the return in action 2).
- Confirm: one sheet with one card per action, each with a remove toggle; the signed
  token holds the list. `events.apply_many` saves all or nothing in one transaction.
  `VoiceLog` stores the whole parsed list and confirms once.
- Read-back: one short sentence per action, numbers from the ledger code.

**Done when:** the three-action sentence above saves correctly with one tap, and the demo
sentences from Phase 3 still work unchanged.

---

## Phase 11: Karkhana mode (the Small Business track)

**Goal:** Rameshbhai runs his workshop by voice: orders in, work out to karigars, money in
and out, margin per order, delivery risk, a bill with a UPI QR.

### Data model
- `Worker.mode`: `"karigar"` | `"karkhana"` (server default `karigar`); chosen at
  onboarding and in Settings. The UI calls him "Malik"; the table name stays `Worker`.
- `Contractor.kind`: `"contractor"` (her book) | `"karigar"` | `"buyer"` (his book).
  Karigar rows use the existing Batch / Return / Rejection / Payment tables unchanged:
  same engine, money direction flips only in labels ("Dena hai" instead of "Baaki").
- `CustomerOrder`: `id`, `worker_id`, `buyer_id`, `item`, `quantity`, `sell_rate`,
  `due_date`, `created_at`, `closed_at?`.
- `Batch.order_id?`: links karigar batches to an order.
- `Payment` rows on a buyer = money received (advance or settlement).
- `OrderCost`: `id`, `order_id`, `description`, `amount`, `date` (material, dhaga,
  transport). Full stock tracking is out of scope.

### Logic (`app/ledger/orders.py`, pure, 100% coverage)
- `ready_pieces(order, batches)` = accepted pieces on linked batches.
- `order_margin(...)` -> revenue (quantity x sell_rate), labour (linked batch earnings,
  plus pending pieces x rate as committed cost), material costs, profit, margin %.
- `delivery_risk(order, today)` -> `on_track` | `at_risk` (due within 2 days and pieces
  short) | `late`.
- `receivables(buyers)`, `payables(karigars)` for the Home hero ("Lena ₹18,000 /
  Dena ₹4,200").
- Karigar reliability: on-time return % and rejection % per karigar (used in Phase 12).

### Voice events (extend the extractor)
`order_created` (buyer, item, quantity, sell_rate, due date), `work_given` (= existing
material_received in his direction, optional order link "ismein se"), `payment_received`
(from a buyer), `order_cost`. One multi-action dump does the research plan's example:
order + advance + two karigar batches -> one stacked confirm with a margin estimate row
(computed by `orders.py`, labelled "andaaza").

### Screens
- Home (karkhana): hero "Lena / Dena", orders at risk strip, recent activity, composer.
- Orders list + order detail: progress bar (ready / with karigars / not given out),
  margin card, linked batches, payments, **Bill bhejo**.
- Karigars and Buyers tabs reuse the contractor list and detail templates.
- `GET /orders/{id}/bill.pdf` (fpdf2 + HarfBuzz from `pramaan.py`): items, advance,
  balance, UPI QR (segno PNG), bilingual labels. Shared via a Phase 8 `ShareLink`
  (`kind="bill"`) so the boutique can agree and pay from the link too.

### Seed (`seed.py`)
"Ramesh Embroidery Works": karigars Sunita ben (due **₹640**, matching her book), Farida,
Meena; buyers Meera Boutique and Sapna Sarees; one order at risk (due in 2 days, 20
pieces still with Sunita), one healthy and profitable order. "Demo dekhiye" offers two
buttons: Sunita ben (karigar) and Rameshbhai (karkhana).

**Done when:** the research plan's order dump works by voice end to end, margins and risk
are right in tests, and the bill PDF opens with a scannable QR.

---

## Phase 12: Aaj Ka Munim (proactive)

- **Morning brief** (`services/brief.py`): deterministic sentences from ledger numbers,
  top of Home with **Suno** that auto-plays once per day. Karkhana example: "Aaj 2 orders
  ki delivery parso hai. Sunita ben ke paas 20 piece baaki hain. Lena ₹18,000, dena
  ₹4,200." Karigar example: "Rameshbhai ke ₹640 baaki hain, 3 din se. Sethji ka hisaab
  saaf hai."
- **Vasooli queue**: overdue buyer balances, karigar work pending > 5 days, unanswered
  parchi links > 3 days. Each row: polite WhatsApp reminder text (no blame words,
  DESIGN.md section 6) + the `/p` link.
- **Questions** (extend `QueryType`): `late_orders`, `profit_month`, `best_karigar`,
  `who_owes_most`. Answers built from `orders.py` numbers, spoken in her language.

**Done when:** brief, queue and the four new questions work in gu / hi / hinglish.

---

## Phase 13: Stretch (only if on time on 9 Dec)

- **Paper khata import**: photo of a register page + optional spoken context -> vision
  extracts rows (reuse `ai/vision.py` with a "register" prompt) -> Phase 10 stacked
  confirm sheet (max 10 rows) -> save. The photo is not stored. Good onboarding story:
  "your old notebook in 30 seconds".
- **Material issued per batch**: `MaterialIssue(batch_id, material, quantity, unit,
  returned_quantity)`; voice "Farida ko 20 meter silk diya"; alert when a batch is closed
  but material is not returned (amber).

Cut entirely: QR bundle tags, full godown inventory, GST.

---

## Phase 14: Freeze and rehearse (11-13 Dec)

- No new features. Bug fixes, quality bar (DESIGN.md section 7) on every new screen,
  axe 0 violations, 360px Gujarati with no overflow.
- `docs/DEMO.md` rewritten for the two-phone story (draft below), timed on the live URL.
- Quota check: count text, STT and TTS calls per rehearsal; pre-warm the TTS cache for
  the brief and the read-backs on judging day; `min-instances 1` during the slot.
- Backup plan: a screen recording of the full demo in case of network failure on stage.

### Finale demo (draft, about 3 minutes; adjust to the rubric)
1. **Hook** (10 s): "The seth keeps the only record. We made it a shared one."
2. **Rameshbhai's side, karkhana mode, in English** (40 s): morning brief plays. He
   dictates with Wispr Flow: order dump (Meera Boutique 50 sarees + advance + 30 to Sunita, 20 to Farida) -> one
   stacked confirm with margin -> **Sab sahi hai**.
3. **Sunita's side** (40 s): Wispr Flow dictation in Gujarati: a messy return with a
   rejection -> red flag. **Hisaab bhejo** on WhatsApp. (All dictation in the demo is
   Wispr Flow; the browser-audio fallback is off.)
4. **Handshake** (30 s): the link opens on Rameshbhai's phone, Suno plays, **Haan, theek
   hai** -> Sunita's screen shows "Rameshbhai ne hisaab maana ✓". He pays by UPI QR ->
   "Maine bhej diya" -> she confirms -> due drops.
5. **Proof** (20 s): Aamdani Pramaan now says "contractor-acknowledged". Order margin and
   the bill PDF to Meera Boutique.
6. **Close** (10 s): "Wispr Flow for the voice, plain code for the money, and both sides
   holding the same hisaab."

---

## Pitch deck content (Round 2 now, refreshed for the finale)

The deck is read as text, so every point is a sentence, not a picture.

1. **Problem and solution.** Home-based piece-rate workers (embroidery, zari, agarbatti,
   papad, garment finishing) do the work while the contractor keeps the only record; money
   leaks at rejections, quiet rate cuts, unexplained deductions and dropped balances.
   Kaarigar Hisaab: she speaks one sentence per event (dictated with Wispr Flow in
   Gujarati, Hindi, Hinglish or English); plain code (never the AI) keeps the per-contractor
   ledger, flags rate cuts and unreturned rejections, reads it back, and sends a polite
   WhatsApp statement. Finale: the contractor agrees to the same hisaab from a link and
   pays by UPI; karkhana owners run orders and karigars by voice.
2. **Who it is for and how many.** About 41.85 million home-based workers in India
   (2017-18, WIEGO), a large share paid by the piece; beachhead Gujarati- and
   Hindi-speaking workers in Ahmedabad and Surat. Second user: small karkhanas and
   contractors who give out work. Only sourced numbers (PRODUCT.md section 10).
3. **What it depends on, and what if it gets costly or stops:**

   | Dependency | Used for | If costly or down |
   | --- | --- | --- |
   | Wispr Flow | Dictation into the app (the user-facing voice tool) | Typing still works; browser-audio fallback via Gemini; the dictionary CSV keeps Wispr accurate on her words |
   | Gemini (Vertex AI, AI Studio) | Turning a sentence into fields; reading parchi photos | Failover across Vertex, two AI Studio keys x 3 models, then Groq; AI only extracts, so any model can be swapped; ask-back when unsure |
   | Groq | Last text fallback, Whisper audio fallback | Optional; the app runs without it |
   | Cloud TTS / Gemini TTS | Suno read-back | Cached by text hash; numbers still on screen; can move to on-device browser speech |
   | Cloud Run + SQLite + Litestream | Hosting, data | Runs in one Docker container anywhere; data streams to Cloud Storage |
   | WhatsApp (wa.me), UPI | Sharing, payment | Plain links, no API fees; the statement text can be copied |
   Cost per entry is one small text call; all maths is free Python. Without any AI key
   the ledger, statements, PDF and alerts all still work.
4. **Launch plan.** Start with one SEWA-style organiser cluster in Ahmedabad (10-20
   workers, onboarded in person in Gujarati, dictionary imported on day one). Each
   statement and parchi link reaches a contractor with no install, which is the growth
   loop to karkhana mode. Organisers get the anonymised rate view for collective
   bargaining. Later: contractor-acknowledged Aamdani Pramaan for micro-lenders. Pilot
   metrics (targets, not claims): >= 4 logging days a week, % of batches acknowledged by
   the contractor, ₹ dues identified per worker per month.

---

## Rules that do not change

- AI extracts fields and transcribes; Python computes every number (margin, due, UPI
  amount, brief). New ledger modules (`verify.py`, `orders.py`) at 100% coverage.
- One question at a time; nothing saves without her (or his) confirm tap.
- Every transcript and parse goes to `VoiceLog`; audio and photos are never stored.
- Nothing leaves the server unless she taps Share; a `/p` link exists only after that.
- Four user languages: Gujarati, Hindi, Hinglish, English. Every new string goes in all of `app/i18n/{en,hi,gu,hinglish}.py`; functions
  under ~40 lines.
- Wispr Flow is the only dictation tool shown to users, in the video and on stage.
- Commit per phase (conventional commits, no AI attribution), redeploy, update Status.

## How to run each phase with Claude

1. New session: "Read CLAUDE.md and docs/PLAN_V2.md. We are on Phase N. Plan it against
   the current code and show me the plan before writing code."
2. Review the plan (data model, files, tests). Correct it, then: "Build it."
3. Ask for: `ruff check .`, `pytest -q`, a browser check at 360px, then the commit.
4. Redeploy (DEPLOYMENT.md), try it on a real phone, update the Status table here.
5. Keep sessions to one phase; start a fresh one for the next phase.
