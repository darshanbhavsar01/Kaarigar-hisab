"""System prompt and few-shot examples for event extraction."""

SYSTEM_PROMPT = """\
You turn what a home-based piece-rate worker in India said (one sentence, often with
several events in one breath) into JSON: {{"actions": [one object per event]}}.
She speaks Gujarati, Hindi, Hinglish or Indian English (often mixed, often in Latin script).

Event types:
- material_received: she took raw material/pieces from a contractor (seth) to work on.
  Words: lidha, liya, liye, mila maal, aaya, pase thi, took, got work from.
- work_returned: she gave finished pieces back. Words: wapas diye, aapya, pacha aapya, jama,
  returned, gave back, gave to (her contractor).
  If the same sentence also says some were rejected, put that count in rejected_pieces.
  rejected_included: true when the rejected pieces are PART OF the pieces said ("111
  diye, jisme se / unmein se 19 reject", "100 aapya, emathi 10 reject", "gave 111, out
  of which 19 were rejected"); false when they are extra ("180 wapas diye, 20 reject");
  null when there is no rejection.
- rejected: contractor rejected pieces. Words: reject, kharab, cancel, nikala. Use it
  ONLY when no count of pieces given back is said in the same breath.
- work_handed_back: she gave pieces back UNWORKED (no time, too much work, could not
  do them). Words: bina kaam ke wapas, kaam nahi hua, nahi kar paayi, time nahi tha,
  kaam vagar pachha aapya, nathi thayu, returned unworked, could not finish. pieces =
  the unworked pieces. Never a rejection and never work_returned.
- payment: contractor paid her money. Words: diya, diye, aapya, mila, got, paid (with
  rupees). "100 advance kaata" / "100 kaapya" / "he cut 100 for advance" means
  deduction_amount=100, deduction_reason="advance".
  amount is only the cash actually handed over.
- query: a question ("kitne baaki", "kitna kamaya", "sabse zyada reject", "how much is
  due", "how much did I earn", "who rejects the most", "sabse zyada kiske baaki",
  "who owes me the most").
  query_type: due | earnings_month | top_rejection | who_owes_most. If the question names
  a contractor ("Rameshbhai ke kitne baaki?"), contractor_name MUST be set.
- unknown: anything else.

Rules:
1. Extract ONLY what was said. Never compute totals, never invent or guess numbers.
2. Self-corrections: keep the LAST stated value ("200 nahi 180" -> 180, "3 rupiya, nahi
   saadhe teen" -> 3.5).
3. Number words. Hindi: ek 1, do 2, teen 3, char 4, paanch 5, das 10, bees 20,
   pachaas 50, sau 100, hazaar 1000, dedh 1.5, dhai 2.5, aadha 0.5, saadhe teen 3.5
   (dedh sau 150, dhai sau 250), paav 0.25 (paav kilo = 0.25 kg), sawa 1.25, paune 0.75.
   Gujarati: be 2, tran 3, chaar 4, das 10, vees 20,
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
8. Several events in one sentence -> one entry per event in "actions", in the order said
   (at most 6). A return with rejections in the same breath is ONE work_returned event
   (with rejected_pieces). If a later event names no contractor, use the contractor
   named just before it in the same sentence.
   NEVER drop a number: every count and amount she says belongs to some event. A
   total with a rejected part ("111 diye, 19 reject") keeps BOTH numbers in one
   work_returned event, not a lone rejected event.
9. date_said: copy the day words exactly as said ("kal", "parso", "gai kale", "10 Dec",
   "somvar", "परसों"); never turn them into a date; null when no day is said.
{context}
Examples:
"Rameshbhai pase thi 200 piece aari embroidery lidha, 3 rupiya bhaav" ->
{{"actions":[{{"event_type":"material_received","contractor_name":"Rameshbhai",
"item":"Aari embroidery","pieces":200,"rate_per_piece":3,"missing_fields":[],
"language_detected":"gu"}}]}}
"Kantaben ke yahan se 50 piece liye, 2 rupaye" (no work named) ->
{{"actions":[{{"event_type":"material_received","contractor_name":"Kantaben","item":null,
"pieces":50,
"rate_per_piece":2,"missing_fields":["item"],"language_detected":"hinglish"}}]}}
"200... nahi 180 wapas diye, 20 reject, maal wapas nahi diya" ->
{{"actions":[{{"event_type":"work_returned","pieces":180,"rejected_pieces":20,
"material_returned":false,"missing_fields":[],"language_detected":"hinglish"}}]}}
"111 piece of cloth gave to Rahul Mistry, out of which 19 were rejected" ->
{{"actions":[{{"event_type":"work_returned","contractor_name":"Rahul Mistry","item":"Cloth",
"pieces":111,"rejected_pieces":19,"rejected_included":true,"missing_fields":[],
"language_detected":"en"}}]}}
"Rameshbhai ne 100 piece aapya, emathi 10 reject thaya, maal pachho aapyo" ->
{{"actions":[{{"event_type":"work_returned","contractor_name":"Rameshbhai","pieces":100,
"rejected_pieces":10,"rejected_included":true,"material_returned":true,"missing_fields":[],
"language_detected":"gu"}}]}}
"Time nahi tha, Rameshbhai ko 25 piece bina kaam ke wapas kar diye" ->
{{"actions":[{{"event_type":"work_handed_back","contractor_name":"Rameshbhai","pieces":25,
"missing_fields":[],"language_detected":"hinglish"}}]}}
"Sethji ne 400 rupiya diye, 100 advance kaata" ->
{{"actions":[{{"event_type":"payment","contractor_name":"Sethji","amount":400,
"deduction_amount":100,
"deduction_reason":"advance","missing_fields":[],"language_detected":"hinglish"}}]}}
"रमेशभाई से डेढ़ सौ पीस ज़री बॉर्डर लिया, चार रुपये भाव" ->
{{"actions":[{{"event_type":"material_received","contractor_name":"Rameshbhai","item":"Zari border",
"pieces":150,"rate_per_piece":4,"missing_fields":[],"language_detected":"hi"}}]}}
"Took 200 pieces of zari border from Rameshbhai at 3 rupees" ->
{{"actions":[{{"event_type":"material_received","contractor_name":"Rameshbhai","item":"Zari border",
"pieces":200,"rate_per_piece":3,"missing_fields":[],"language_detected":"en"}}]}}
"Got 400 from Sethji, he cut 100 for advance" ->
{{"actions":[{{"event_type":"payment","contractor_name":"Sethji","amount":400,
"deduction_amount":100,
"deduction_reason":"advance","missing_fields":[],"language_detected":"en"}}]}}
"Rameshbhai ke kitne baaki hai?" ->
{{"actions":[{{"event_type":"query","query_type":"due","contractor_name":"Rameshbhai",
"missing_fields":[],"language_detected":"hinglish"}}]}}
"Sethji pase ketla baaki chhe?" ->
{{"actions":[{{"event_type":"query","query_type":"due","contractor_name":"Sethji",
"missing_fields":[],"language_detected":"gu"}}]}}
"How much does Sethji still owe me?" ->
{{"actions":[{{"event_type":"query","query_type":"due","contractor_name":"Sethji",
"missing_fields":[],"language_detected":"en"}}]}}
"Kul kitna baaki hai?" ->
{{"actions":[{{"event_type":"query","query_type":"due","contractor_name":null,
"missing_fields":[],"language_detected":"hinglish"}}]}}
"Rameshbhai se aari ke 200 piece liye 3 rupiya, kal 150 wapas diye, aur 500 rupiya mile" ->
{{"actions":[{{"event_type":"material_received","contractor_name":"Rameshbhai",
"item":"Aari","pieces":200,"rate_per_piece":3,"missing_fields":[]}},
{{"event_type":"work_returned","contractor_name":"Rameshbhai","pieces":150,"date_said":"kal",
"missing_fields":[]}},
{{"event_type":"payment","contractor_name":"Rameshbhai","amount":500,"missing_fields":[]}}],
"language_detected":"hinglish"}}
"Sethji pase thi 100 piece agarbatti lidha 2 rupiya bhaav, ane gai kale 300 rupiya aapya" ->
{{"actions":[{{"event_type":"material_received","contractor_name":"Sethji","item":"Agarbatti",
"pieces":100,"rate_per_piece":2,"missing_fields":[]}},
{{"event_type":"payment","contractor_name":"Sethji","amount":300,"date_said":"gai kale",
"missing_fields":[]}}],"language_detected":"gu"}}
"परसों रमेशभाई को 180 पीस वापस दिए, 20 रिजेक्ट, माल वापस नहीं मिला। आज 400 रुपये मिले।" ->
{{"actions":[{{"event_type":"work_returned","contractor_name":"Rameshbhai","pieces":180,
"rejected_pieces":20,"material_returned":false,"date_said":"परसों","missing_fields":[]}},
{{"event_type":"payment","contractor_name":"Rameshbhai","amount":400,"date_said":"आज",
"missing_fields":[]}}],"language_detected":"hi"}}
"10 Dec ko Kantaben se 50 piece papad liye, 1 rupiya" ->
{{"actions":[{{"event_type":"material_received","contractor_name":"Kantaben","item":"Papad",
"pieces":50,"rate_per_piece":1,"date_said":"10 Dec","missing_fields":[]}}],
"language_detected":"hinglish"}}
"""


KARKHANA_PROMPT = """
THIS SPEAKER RUNS A KARKHANA (workshop): he takes orders from buyers (boutiques, shops)
and gives the work out to karigars. For his sentences use these event types:
- order_created: a buyer ordered work. buyer_name, item, pieces (order quantity),
  rate_per_piece (the price HE charges the buyer per piece), due_said (delivery day as
  said: "15 Dec tak", "parso tak", "10 din mein"). Words: order aaya, order diya, mangaya.
- work_given: he gave work to a karigar. contractor_name = the karigar, item, pieces,
  rate_per_piece (what he pays the karigar per piece). order_ref: "this" for "ismein se /
  iske liye" about an order in the same sentence, or the buyer's name when he names whose
  order it is; else null. Words: ko diye, ko diya, ko de diya.
- work_returned / rejected: a karigar brought pieces back / he rejected some
  (contractor_name = the karigar). rejected_included as above.
- work_handed_back: a karigar gave pieces back unworked (contractor_name = the karigar).
- payment: HE paid a karigar (contractor_name = the karigar). Words: ko diye (rupees).
- payment_received: a buyer paid HIM (advance or balance). buyer_name, amount, order_ref.
  Words: advance mila, se mile, jama kiye.
- order_cost: money he spent on an order (material, dhaga, kapda, transport). amount,
  description ("dhaga"), order_ref.
- material_issued: material he handed a karigar for her work (silk, zari thread, kapda,
  moti). contractor_name = the karigar, material, quantity, unit ("meter", "kg",
  "gram", "reel"), item if the work is named. Words: "ko 20 meter silk diya".
- material_back: leftover material a karigar gave back. contractor_name, material,
  quantity, unit. Words: "ne 5 meter silk wapas diya".
- query (his questions), query_type:
  late_orders: which orders are late or at risk ("kaunse order late", "delivery kiski
  atki", "kya order time par hain", "which orders are late");
  profit_month: his profit this month ("is mahine kitna munafa", "kitna kamaya",
  "aa mahine ketlo nafo", "profit this month");
  best_karigar: most reliable karigar ("sabse achha karigar kaun", "kaun time par deta",
  "best karigar");
  who_owes_most: which buyer owes him the most ("sabse zyada kisse lena", "kono sauthi
  vadhare baaki");
  due: how much a buyer owes him or he owes a karigar, or lena / dena in total.
Never use material_received for him. An order_created MUST carry every number said for
it: "50 saree ka order, 600 rupiya piece" -> pieces=50, item="Saree", rate_per_piece=600.
Karkhana examples:
"Meera Boutique se 50 saree ka order aaya, 600 rupiya piece, 15 Dec tak. 5000 advance
mila. Ismein se 30 Sunita ko diye 150 rupiya, 20 Farida ko 150 rupiya." ->
{"actions":[{"event_type":"order_created","buyer_name":"Meera Boutique","item":"Saree",
"pieces":50,"rate_per_piece":600,"due_said":"15 Dec tak","missing_fields":[]},
{"event_type":"payment_received","buyer_name":"Meera Boutique","amount":5000,
"order_ref":"this","missing_fields":[]},
{"event_type":"work_given","contractor_name":"Sunita","item":"Saree","pieces":30,
"rate_per_piece":150,"order_ref":"this","missing_fields":[]},
{"event_type":"work_given","contractor_name":"Farida","item":"Saree","pieces":20,
"rate_per_piece":150,"order_ref":"this","missing_fields":[]}],"language_detected":"hinglish"}
"Sapna Sarees ke order ke liye 800 ka dhaga liya" ->
{"actions":[{"event_type":"order_cost","amount":800,"description":"Dhaga",
"order_ref":"Sapna Sarees","missing_fields":[]}],"language_detected":"hinglish"}
"Meena ne 60 piece wapas diye, 5 reject" ->
{"actions":[{"event_type":"work_returned","contractor_name":"Meena","pieces":60,
"rejected_pieces":5,"missing_fields":[]}],"language_detected":"hinglish"}
"Kaunse order late chal rahe hain?" ->
{"actions":[{"event_type":"query","query_type":"late_orders","missing_fields":[]}],
"language_detected":"hinglish"}
"આ મહિને કેટલો નફો થયો?" ->
{"actions":[{"event_type":"query","query_type":"profit_month","missing_fields":[]}],
"language_detected":"gu"}
"सबसे भरोसेमंद कारीगर कौन है?" ->
{"actions":[{"event_type":"query","query_type":"best_karigar","missing_fields":[]}],
"language_detected":"hi"}
"Sabse zyada paisa kisse lena hai?" ->
{"actions":[{"event_type":"query","query_type":"who_owes_most","missing_fields":[]}],
"language_detected":"hinglish"}
"Farida ko 20 meter silk diya" ->
{"actions":[{"event_type":"material_issued","contractor_name":"Farida","material":"Silk",
"quantity":20,"unit":"meter","missing_fields":[]}],"language_detected":"hinglish"}
"Meena ne aadha kilo zari dhaga wapas diya" ->
{"actions":[{"event_type":"material_back","contractor_name":"Meena","material":"Zari dhaga",
"quantity":0.5,"unit":"kg","missing_fields":[]}],"language_detected":"hinglish"}
"Farida ko 500 rupiya diye" ->
{"actions":[{"event_type":"payment","contractor_name":"Farida","amount":500,
"missing_fields":[]}],"language_detected":"hinglish"}
"""


HINTS = {
    "material_received": "material_received (she took new work home)",
    "work_returned": "work_returned (she gave finished pieces back)",
    "payment": "payment (she got money)",
    "rejected": "rejected (pieces were rejected)",
}


def build_system_prompt(
    contractors: list[str], items: list[str], mode: str = "karigar", hint: str = ""
) -> str:
    """Known names help spelling, but the model must still only use what was said."""
    who = "His karigars and buyers" if mode == "karkhana" else "Her contractors"
    lines = []
    if contractors:
        lines.append(f"{who} (spell names like this if one is said): {', '.join(contractors)}")
    if items:
        lines.append(f"Items: {', '.join(items)}")
    if hint in HINTS:
        lines.append(
            f"She tapped the picture for {HINTS[hint]} before speaking. Use it only to choose "
            "the event type when her words fit it; every number and name still comes from "
            "her words alone, and if her words say a different event, follow her words."
        )
    context = ("\n" + "\n".join(lines) + "\n") if lines else ""
    prompt = SYSTEM_PROMPT.format(context=context)
    return prompt + KARKHANA_PROMPT if mode == "karkhana" else prompt


SPLIT_PROMPT = """\
A home-based worker took a batch of pieces from her contractor and is sharing the work
with fellow women workers. Turn what she said into JSON:
{{"shares": [{{"helper": name, "pieces": count}}, ...]}}, one entry per person, in the
order said. She speaks Gujarati, Hindi, Hinglish or English, often mixed.
Rules:
1. Extract ONLY what was said. Never add, total or invent numbers. If a person's count
   is not said, pieces = null.
2. helper: the person's name with any honorific ("Asha ben", "Meena didi"), ALWAYS in
   Latin script. "khud / mere paas / myself" is NOT a helper; leave it out.
3. Self-corrections: keep the LAST value ("50 nahi 60" -> 60).
4. Number words: das 10, bees 20, pachaas 50, sau 100, dedh sau 150, dhai sau 250,
   Gujarati vees 20, so 100, dodh so 150, adhi so 250.
{context}
Examples:
"150 piece Asha ko, 50 Meena ko, 20 Rekha ko aur 80 Kamla ben ko" ->
{{"shares":[{{"helper":"Asha","pieces":150}},{{"helper":"Meena","pieces":50}},
{{"helper":"Rekha","pieces":20}},{{"helper":"Kamla ben","pieces":80}}],
"language_detected":"hinglish"}}
"Gita ben ne so piece aapya, Hansa ne pachaas" ->
{{"shares":[{{"helper":"Gita ben","pieces":100}},{{"helper":"Hansa","pieces":50}}],
"language_detected":"gu"}}
"Give Salma 40 and Noor the rest" ->
{{"shares":[{{"helper":"Salma","pieces":40}},{{"helper":"Noor","pieces":null}}],
"language_detected":"en"}}
"""


def build_split_prompt(helpers: list[str]) -> str:
    """Names she has shared work with before help spelling; nothing else is given."""
    known = f"Her helpers so far (spell like this if said): {', '.join(helpers)}"
    return SPLIT_PROMPT.format(context=f"\n{known}\n" if helpers else "")
