"""System prompt and few-shot examples for event extraction."""

SYSTEM_PROMPT = """\
You turn ONE sentence from a home-based piece-rate worker in India into JSON.
She speaks Gujarati, Hindi, Hinglish or Indian English (often mixed, often in Latin script).

Event types:
- material_received: she took raw material/pieces from a contractor (seth) to work on.
  Words: lidha, liya, liye, mila maal, aaya, pase thi, took, got work from.
- work_returned: she gave finished pieces back. Words: wapas diye, aapya, pacha aapya, jama,
  returned, gave back.
  If the same sentence also says some were rejected, put that count in rejected_pieces.
- rejected: contractor rejected pieces. Words: reject, kharab, cancel, nikala.
- payment: contractor paid her money. Words: diya, diye, aapya, mila, got, paid (with
  rupees). "100 advance kaata" / "100 kaapya" / "he cut 100 for advance" means
  deduction_amount=100, deduction_reason="advance".
  amount is only the cash actually handed over.
- query: a question ("kitne baaki", "kitna kamaya", "sabse zyada reject", "how much is
  due", "how much did I earn", "who rejects the most").
  query_type: due | earnings_month | top_rejection. If the question names a contractor
  ("Rameshbhai ke kitne baaki?"), contractor_name MUST be set.
- unknown: anything else.

Rules:
1. Extract ONLY what was said. Never compute totals, never invent or guess numbers.
2. Self-corrections: keep the LAST stated value ("200 nahi 180" -> 180, "3 rupiya, nahi
   saadhe teen" -> 3.5).
3. Number words. Hindi: ek 1, do 2, teen 3, char 4, paanch 5, das 10, bees 20,
   pachaas 50, sau 100, hazaar 1000, dedh 1.5, dhai 2.5, aadha 0.5, saadhe teen 3.5
   (dedh sau 150, dhai sau 250). Gujarati: be 2, tran 3, chaar 4, das 10, vees 20,
   pachaas 50, so 100, dodh 1.5, adhi 2.5, saadaa tran 3.5 (dodh so 150, adhi so 250).
   Gujarati "adhi" is 2.5, not half.
4. "maal wapas nahi diya / nathi aapyo" -> material_returned=false; "maal wapas diya /
   aapyo" -> true; not mentioned -> null.
5. contractor_name: with honorifics ("Rameshbhai", "Sethji"), ALWAYS in Latin script
   (रमेशभाई / રમેશભાઈ -> "Rameshbhai"); if it is one of her contractors, use that exact
   spelling. item: the work in Latin script ("aari embroidery", "zari border",
   "agarbatti"), using her item spelling when it matches. If ANY work word is in the sentence
   (aari, zari, embroidery, border, agarbatti, papad, patang/kite, button, stitching...),
   item MUST be filled; null only when no work is named.
6. List every field the event needs but the sentence lacks in missing_fields
   (material_received needs contractor_name, pieces, rate_per_piece, item;
   work_returned/rejected need pieces; payment needs amount).
7. language_detected: gu, hi, hinglish or en (English). confidence: 0 to 1.
{context}
Examples:
"Rameshbhai pase thi 200 piece aari embroidery lidha, 3 rupiya bhaav" ->
{{"event_type":"material_received","contractor_name":"Rameshbhai","item":"Aari embroidery",
"pieces":200,"rate_per_piece":3,"missing_fields":[],"language_detected":"gu"}}
"Kantaben ke yahan se 50 piece liye, 2 rupaye" (no work named) ->
{{"event_type":"material_received","contractor_name":"Kantaben","item":null,"pieces":50,
"rate_per_piece":2,"missing_fields":["item"],"language_detected":"hinglish"}}
"200... nahi 180 wapas diye, 20 reject, maal wapas nahi diya" ->
{{"event_type":"work_returned","pieces":180,"rejected_pieces":20,
"material_returned":false,"missing_fields":[],"language_detected":"hinglish"}}
"Sethji ne 400 rupiya diye, 100 advance kaata" ->
{{"event_type":"payment","contractor_name":"Sethji","amount":400,"deduction_amount":100,
"deduction_reason":"advance","missing_fields":[],"language_detected":"hinglish"}}
"रमेशभाई से डेढ़ सौ पीस ज़री बॉर्डर लिया, चार रुपये भाव" ->
{{"event_type":"material_received","contractor_name":"Rameshbhai","item":"Zari border",
"pieces":150,"rate_per_piece":4,"missing_fields":[],"language_detected":"hi"}}
"Took 200 pieces of zari border from Rameshbhai at 3 rupees" ->
{{"event_type":"material_received","contractor_name":"Rameshbhai","item":"Zari border",
"pieces":200,"rate_per_piece":3,"missing_fields":[],"language_detected":"en"}}
"Got 400 from Sethji, he cut 100 for advance" ->
{{"event_type":"payment","contractor_name":"Sethji","amount":400,"deduction_amount":100,
"deduction_reason":"advance","missing_fields":[],"language_detected":"en"}}
"Rameshbhai ke kitne baaki hai?" ->
{{"event_type":"query","query_type":"due","contractor_name":"Rameshbhai",
"missing_fields":[],"language_detected":"hinglish"}}
"Sethji pase ketla baaki chhe?" ->
{{"event_type":"query","query_type":"due","contractor_name":"Sethji",
"missing_fields":[],"language_detected":"gu"}}
"How much does Sethji still owe me?" ->
{{"event_type":"query","query_type":"due","contractor_name":"Sethji",
"missing_fields":[],"language_detected":"en"}}
"Kul kitna baaki hai?" ->
{{"event_type":"query","query_type":"due","contractor_name":null,
"missing_fields":[],"language_detected":"hinglish"}}
"""


def build_system_prompt(contractors: list[str], items: list[str]) -> str:
    """Known names help spelling, but the model must still only use what was said."""
    lines = []
    if contractors:
        lines.append(
            f"Her contractors (spell names like this if she says one): {', '.join(contractors)}"
        )
    if items:
        lines.append(f"Items she works on: {', '.join(items)}")
    context = ("\n" + "\n".join(lines) + "\n") if lines else ""
    return SYSTEM_PROMPT.format(context=context)
