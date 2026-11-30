"""Spoken day words in every language she uses, for app/services/dates.py.

Keys are lower-case; Latin spellings cover how Wispr Flow and the extractor write
Hinglish and Gujarati in Latin script.
"""

# Days before today. Entries are about work already done, so "kal" is yesterday.
RELATIVE: dict[str, int] = {
    "aaj": 0, "aj": 0, "aje": 0, "aaje": 0, "today": 0, "આજે": 0, "આજ": 0, "आज": 0,
    "kal": 1, "kale": 1, "kaale": 1, "gai kale": 1, "yesterday": 1, "કાલે": 1, "કાલ": 1,
    "ગઈ કાલે": 1, "ગઈકાલે": 1, "कल": 1,
    "parso": 2, "parson": 2, "parsun": 2, "param divase": 2, "parmdivse": 2,
    "day before yesterday": 2, "પરમ દિવસે": 2, "પરમદિવસે": 2, "परसों": 2, "परसो": 2,
}  # fmt: skip

# Python weekday numbers: Monday = 0.
WEEKDAYS: dict[str, int] = {
    "somvar": 0, "monday": 0, "સોમવાર": 0, "सोमवार": 0,
    "mangalvar": 1, "mangalwar": 1, "tuesday": 1, "મંગળવાર": 1, "मंगलवार": 1,
    "budhvar": 2, "budhwar": 2, "wednesday": 2, "બુધવાર": 2, "बुधवार": 2,
    "guruvar": 3, "guruwar": 3, "brihaspativar": 3, "thursday": 3, "ગુરુવાર": 3, "गुरुवार": 3,
    "shukravar": 4, "shukrawar": 4, "friday": 4, "શુક્રવાર": 4, "शुक्रवार": 4,
    "shanivar": 5, "shaniwar": 5, "saturday": 5, "શનિવાર": 5, "शनिवार": 5,
    "ravivar": 6, "raviwar": 6, "itvar": 6, "sunday": 6, "રવિવાર": 6, "रविवार": 6, "इतवार": 6,
}  # fmt: skip

MONTHS: dict[str, int] = {
    "jan": 1, "january": 1, "જાન્યુઆરી": 1, "जनवरी": 1,
    "feb": 2, "february": 2, "ફેબ્રુઆરી": 2, "फ़रवरी": 2, "फरवरी": 2,
    "mar": 3, "march": 3, "માર્ચ": 3, "मार्च": 3,
    "apr": 4, "april": 4, "એપ્રિલ": 4, "अप्रैल": 4,
    "may": 5, "mai": 5, "મે": 5, "मई": 5,
    "jun": 6, "june": 6, "જૂન": 6, "जून": 6,
    "jul": 7, "july": 7, "જુલાઈ": 7, "जुलाई": 7,
    "aug": 8, "august": 8, "ઑગસ્ટ": 8, "ઓગસ્ટ": 8, "अगस्त": 8,
    "sep": 9, "sept": 9, "september": 9, "સપ્ટેમ્બર": 9, "सितंबर": 9, "सितम्बर": 9,
    "oct": 10, "october": 10, "ઑક્ટોબર": 10, "ઓક્ટોબર": 10, "अक्टूबर": 10,
    "nov": 11, "november": 11, "નવેમ્બર": 11, "नवंबर": 11, "नवम्बर": 11,
    "dec": 12, "december": 12, "ડિસેમ્બર": 12, "दिसंबर": 12, "दिसम्बर": 12,
}  # fmt: skip

# Gujarati and Devanagari digits, so "૧૦ ડિસેમ્બર" reads as 10.
DIGITS = str.maketrans("૦૧૨૩૪૫૬૭૮૯०१२३४५६७८९", "01234567890123456789")
