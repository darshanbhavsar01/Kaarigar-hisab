# 90-second demo script (rehearsed)

Numbers below are what the app shows on the seeded demo, checked in a real browser at
360px. Timings are from the local rehearsal (LLM + TTS on free-tier keys).

## Before you start (each rehearsal)
1. Open the app, tap **Demo dekhiye (Sunita ben)**.
2. Settings -> **Demo dobara shuru karo** (Reset demo). Home shows **Kul baaki ₹640**.
3. Optional: Settings -> ગુજરાતી to show the Gujarati UI.
4. Have Wispr Flow active and the cursor in the composer ("Boliye ya likhiye...").
5. Tap any **Suno** once so the browser allows audio for the rest of the demo.

## Script
| # | Say / do | What appears | ~Time |
| --- | --- | --- | --- |
| 1 | Hook line on screen | Home: Kul baaki ₹640, red flag (Aari embroidery: 20 reject piece ka maal wapas nahi mila), amber rate cut ₹3.00 -> ₹2.50 | - |
| 2 | "Rameshbhai pase thi 200 piece aari embroidery lidha, 3 rupiya bhaav" -> Bhejo | Confirm sheet: Maal liya, Rameshbhai, **200 piece**, **₹3.00 / piece**; read-back plays. Tap **Haan, sahi hai** | 3-5 s |
| 3 | "200... nahi 180 wapas diye, 20 reject, maal wapas nahi diya" -> Bhejo | Sheet: Kaam wapas diya, batch "Aari embroidery, today (200 baaki)", **180 Wapas**, **20 Reject - maal wapas nahi mila**, red banner. Tap **Haan, sahi hai** | 5-8 s |
| 4 | "Rameshbhai ke kitne baaki hai?" -> Bhejo | Answer card: **₹1,180**, red flag + rate cut lines; spoken answer plays | 2-3 s |
| 5 | Rameshbhai -> **Hisaab bhejo** -> ગુજરાતી -> **WhatsApp par bhejo** | Polite Gujarati statement preview ("નમસ્તે Rameshbhai, આપના કામનો હિસાબ મોકલું છું."), opens WhatsApp | <1 s |
| 6 | Optional: Kamai tab | 30 din: ₹1,880, daily average vs ₹524.50 minimum wage (Gujarat Zone I benchmark) | - |

Why ₹1,180 and not ₹640: steps 2-3 add a new batch live (180 x ₹3 = ₹540), so
₹640 + ₹540 = ₹1,180. Say it out loud: "it just added today's ₹540".
Before the live steps the fair-wage line reads **₹268/day, 51.1% of ₹524.50**.

## If something goes wrong
- "Sun nahi paaye. Dobara boliye." -> the AI providers were busy or out of quota; say
  it again (the app has already moved on to the next provider).
- No sound -> tap Suno once (browser autoplay rule), check the laptop volume.
- Wrong numbers on the sheet -> tap **Badlo**, fix the sentence, send again. Nothing
  is saved until "Haan, sahi hai".
- Start over -> Settings -> Demo dobara shuru karo.

## Quota note
Gemini free tier allows about 20 requests per model per key per day. One full
rehearsal uses about 3 text calls and 5-8 speech calls (speech is cached after the
first play). Do not run `pytest -m live` on judging day.
