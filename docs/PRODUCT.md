# Kaarigar Hisaab: Product Spec

> "Khatabook is for the shop. Kaarigar Hisaab is for the woman the shop forgets to pay."

## 1. Problem
Home-based piece-rate workers do the work, but the contractor (seth, thekedar) keeps the
only record. Losses happen at five points:
1. Rejected pieces not explained, and rejected material often not returned.
2. Small balances silently dropped across batches.
3. Quiet rate cuts between batches (₹3.00 to ₹2.50) without agreement.
4. Lump payments with unverifiable deductions ("advance kaata", "maal kharab tha").
5. Contractors who stop coming with dues outstanding.
SEWA's paper wage card exists but is lost, unsigned or hard to tally.

Scale: about 41.85 million home-based workers in India (2017-18, WIEGO). Pitch as "tens of
millions, a large share paid by the piece"; never claim all as users.

## 2. Users
| User | Role | Value |
| --- | --- | --- |
| Worker (primary) | Logs events by voice, hears balances, shares statements | Her own record; dues she can prove |
| Contractor (no app) | Receives a polite WhatsApp statement | Clear settlement, fewer disputes |
| Counterparty via link (finale) | The contractor or a boutique opens her parchi link on any phone, no install: hears it, agrees or disputes, pays by UPI | One shared, acknowledged hisaab; pay in one tap |
| Karkhana owner (finale) | Runs his workshop by voice: orders from buyers, work out to karigars, money in and out | Margin per order, delivery risk, bills, collections |
| Organiser (phase 2) | Sees anonymised rates and rejection patterns across a cluster | Collective bargaining data |
| Brands, micro-lenders (later) | Consume worker-consented wage/income proof | Supply-chain fair-pay proof, credit history |

Beachhead: Gujarati- and Hindi-speaking embroidery and garment-finishing workers in
Ahmedabad and Surat.

## 3. Core voice events
| Event | Example | Fields |
| --- | --- | --- |
| Material received | "Rameshbhai pase thi 200 piece lidha, 3 rupiya bhaav" | contractor, item, pieces_in, rate_per_piece, date |
| Work returned | "Aaj 180 piece wapas diye" | batch, pieces_returned, date |
| Rejected | "20 reject kiye, maal wapas nahi diya" | batch, pieces, reason, material_returned |
| Payment | "Sethji ne 400 rupiya diye, 100 advance kaata" | contractor, amount, deduction_amount, deduction_reason, date |

Queries: "Rameshbhai ke kitne baaki hai?", "Is mahine kitna kamaya?",
"Kis contractor ka sabse zyada reject hota hai?"

Messy speech: Wispr Flow cleans fillers and self-corrections before text reaches the app.
The extractor must still handle residue ("200 nahi 180") and Hindi/Gujarati number words.

Batch matching: returns, rejections and payments attach to the oldest open batch of that
contractor (FIFO) unless the item or batch is named. Show which batch on the confirm sheet.

## 4. Ledger rules (deterministic, see ARCHITECTURE.md)
- pending = pieces_in - returned - rejected
- earned = accepted (returned) pieces x rate
- due = earned - paid - agreed deductions (per contractor, summed across batches)
- rejection_rate = rejected / (returned + rejected)
- **Rate-cut alert (amber):** new batch rate < previous rate for same contractor + item.
- **Unreturned-rejection flag (red):** any rejection with material_returned = no, or
  contractor rejection rate >= 10%.
- **Fair-wage check:** daily average = earned in period / working days logged, compared
  with Gujarat Zone I minimum wage (1 Oct 2026 to 31 Mar 2027): unskilled ₹524.50/day,
  semi-skilled ₹534.50/day (basic + ₹72.50 special allowance). Store wage tables as
  config with effective dates; label as a benchmark, not a legal claim.

## 5. Features and priorities
| Tier | Scope |
| --- | --- |
| **P0** (30 Nov) | Onboarding (name, language) -> voice composer -> Gemini extract -> confirm sheet + read-back -> save. Home summary. Contractor list + detail (pending, rejection %, due, batch timeline). "Suno" TTS. Polite WhatsApp statement. Seed data (section 7). |
| **P0.5** (30 Nov) | Rate-cut alert. Unreturned-rejection flag. Fair-wage check. Ask-back for missing fields. |
| **P1** (30 Nov stretch) | gu/hi/en UI toggle. Monthly earnings query. 4-digit PIN for shared phones. Craft dictionary export (CSV) for Wispr Flow Personal Dictionary. |
| **P2** (by 13 Dec) | Parchi (chit) photo audit via Gemini Vision. Organiser anonymised rate dashboard. "Aamdani Pramaan" monthly income PDF. Offline draft queue. Send-to-organiser private share. UPI line in statement. |

## 6. WhatsApp statement (polite by default)
Gujarati example opening: "Namaste Rameshbhai, aapna kaam no hisaab moklu chhu."
Contains: batches (date, item, pieces in/returned/rejected, rate), payments, total due.
No accusatory words. Rejection and rate-cut details go only into the private organiser
share (P2).

## 7. Demo seed data (worker "Sunita ben", Ahmedabad, 5 working days)
| Batch | Item | Pieces x rate | Accepted | Rejected / pending | Earned | Paid | Due | Insight |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Aari embroidery | 200 x ₹3.00 | 180 | 20 rejected, not returned | ₹540 | ₹400 | ₹140 | Red flag: 10% rejection, material not returned |
| 2 | Zari border | 150 x ₹4.00 | 150 | 0 | ₹600 | ₹300 | ₹300 | Balance carried forward |
| 3 | Aari embroidery | 100 x ₹2.50 | 80 | 20 pending | ₹200 | ₹0 | ₹200 | Amber: rate cut ₹3.00 -> ₹2.50 (same item) |
| **Total** | | 450 | 410 | 20 / 20 | **₹1,340** | **₹700** | **₹640** | |

Fair-wage line: ₹1,340 / 5 days = ₹268/day, about half of ₹524.50.
Second contractor "Sethji" (agarbatti) with one clean, fully paid batch, to show contrast.

## 8. 90-second demo
1. Hook line on screen; tap the composer with Wispr Flow active.
2. Gujarati entry: new batch 200 x ₹3 -> confirm sheet, read-back, confirm.
3. Messy Hinglish return: "200... nahi 180 wapas diye, 20 reject, maal wapas nahi diya" ->
   red flag on the sheet.
4. Ask "Rameshbhai ke kitne baaki hai?" -> spoken "₹640" + rate-cut and fair-wage insight.
5. Share on WhatsApp -> polite Gujarati statement preview. 5-second "built with Wispr Flow" clip.

## 9. Metrics (pilot targets, not claims)
>= 4 logging days/week; % disputed batches with a record; ₹ dues identified per worker per
month; rate spread within a cluster.

## 10. Claims discipline for the pitch
Only use claims with a source. Do NOT claim: recovered-rupee figures (no data yet), app
store awards, or competitor install/price numbers unless re-verified.
