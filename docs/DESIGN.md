# Design System and Screen Specs

Goal: enterprise-grade calm and clarity (think Stripe/Linear polish), designed for a
low-literacy, hands-busy user on a budget Android phone. Every screen answers one
question and offers one primary action.

## 1. Principles
1. **Numbers are the hero.** Amounts and piece counts are the largest thing on screen.
2. **Icon + word, always.** Never icon-only, never text-only for actions.
3. **Listen everywhere.** Every card with numbers has a "Suno" (listen) button.
4. **One primary action per screen.** Secondary actions are quiet (ghost buttons).
5. **Calm, not alarming.** Alerts are informative; red is reserved for money at risk.
6. **Respectful copy.** Short, warm, second person; no blame words in shared text.

## 2. Tokens (define as CSS variables in `input.css`, map in Tailwind config)
Color (light theme only for v1):
| Token | Value | Use |
| --- | --- | --- |
| --bg | #F7F7F5 | App background (warm neutral) |
| --surface | #FFFFFF | Cards, sheets |
| --border | #E6E4DF | 1px card borders (prefer borders over shadows) |
| --text | #1C1B1A | Primary text |
| --text-muted | #6B6862 | Labels, meta |
| --brand | #3730A3 | Primary buttons, links, focus (indigo 800) |
| --brand-soft | #EEF0FF | Selected states, brand tints |
| --success | #15803D / soft #EAF7EE | Paid, settled |
| --warning | #B45309 / soft #FFF6E5 | Rate cut, suggested values |
| --danger | #B91C1C / soft #FDECEC | Money at risk, unreturned rejection |
All text/background pairs must meet WCAG AA (4.5:1; 3:1 for >= 24px numbers).

Typography (self-host fonts in `static/fonts`, `font-display: swap`):
- Latin + numbers: **Inter** (variable); enable `font-variant-numeric: tabular-nums` for amounts.
- Gujarati: **Noto Sans Gujarati**; Hindi: **Noto Sans Devanagari**.
- Scale: display 36/40 semibold (hero amounts), h1 24/32, h2 20/28, body 17/26
  (larger than usual for readability), label 15/22 medium, caption 13/18.
- Digits: Latin digits with Indian grouping (₹1,340) everywhere for legibility;
  spoken output uses the selected language.

Spacing and shape: 4px base grid (use 8/12/16/24/32); card radius 16px, buttons 12px,
chips full; card padding 16-20px; min touch target 48x48px; 12px gap between tap targets.
Elevation: borders by default; one soft shadow only for bottom sheets and the composer.
Motion: 150-200ms ease-out for sheet and toast; respect `prefers-reduced-motion`.
Icons: Lucide (static SVGs vendored as Jinja partials), 1.75px stroke, 24px.

## 3. Layout
- Mobile-first, designed at 360x800. On desktop, center the app at max-width 480px on the
  --bg canvas (judges will view on laptops).
- Persistent **bottom navigation** (4 items): Home (Ghar), Contractors (Seth), Earnings
  (Kamai), Settings.
- Persistent **voice composer** docked above the nav on Home and Contractor detail:
  a large rounded textarea ("Boliye ya likhiye..." / "Speak or type..."), a mic hint chip
  ("Wispr Flow se boliye"), and a Send button (brand, 48px). Textarea is a plain standard
  field so Wispr Flow can dictate into it.

## 4. Components
- **Confirm sheet** (bottom sheet, the most important component): event title with icon;
  2-3 giant number rows (e.g. "200 piece", "₹3.00 / piece", "Rameshbhai"); matched batch
  line; any alert banner; "Suno" auto-plays once; primary "Haan, sahi hai" (confirm) and
  secondary "Badlo" (edit) which reopens the composer with the text.
- **Ask-back bubble:** small card above the composer with the one question and 3-4 quick
  reply chips when possible (e.g. common rates).
- **Contractor card:** name + item tags; three stats in a row: Pending pieces, Rejection %,
  Due (largest, colored by state); status pill (Settled / Due / At risk).
- **Batch timeline row:** date, item, pieces in -> returned -> rejected as a segmented bar,
  rate, alert icon if any.
- **Alert banner:** soft background + icon + one sentence + "Suno"; amber for rate cut,
  red for unreturned rejection, neutral for info.
- **Fair-wage meter:** horizontal bar of her daily average against the ₹524.50 benchmark,
  with the plain sentence underneath.
- **Toast:** bottom, above composer, 3 s, for "Save ho gaya".
- **Empty states:** illustration-free; one sentence + example phrase she can say.
- **Skeletons** for HTMX loads over 300 ms (`hx-indicator`).

## 5. Screens
1. **Onboarding (2 steps):** language picker as three large cards showing the language
   in its own script (ગુજરાતી / हिंदी / Hinglish); then name. Optional PIN later.
2. **Home:** greeting + today's date; hero card "Kul baaki" (total due, all contractors)
   with Suno; alerts strip (max 2); recent activity list (last 5 events); composer.
3. **Contractors:** search, list of contractor cards sorted by due desc.
4. **Contractor detail:** header stats, alerts, batch timeline, payments list, actions:
   Share statement (primary), Suno.
5. **Earnings:** week/month toggle, total earned, daily average, fair-wage meter, per
   contractor breakdown.
6. **Share preview:** statement as a WhatsApp-like bubble, language toggle, "WhatsApp par
   bhejo" primary button (wa.me link).
7. **Settings:** language, PIN, dictionary export, about.

## 6. Copy guidelines
- Max ~8 words per label; verbs first ("Hisaab bhejo").
- Same terms everywhere: piece, bhaav (rate), wapas (returned), reject, baaki (due), mila (paid).
- Shared statements: polite, neutral, factual. Never "cheating", "theft", "galat".

## 7. Quality bar (check before each demo)
No layout shift on HTMX swaps; no text overflow in Gujarati at 360px; all tap targets
>= 48px; Lighthouse accessibility >= 95; first load < 1.5 s on throttled 4G (CSS < 50 KB,
no client framework).
