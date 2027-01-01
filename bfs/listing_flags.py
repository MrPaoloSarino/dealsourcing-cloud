"""Read deal-breakers out of listing text: franchise, cash-only, licence needed, food business.

Used by publish.py (every source: title + industry + card description) and by fetch_details.py
(BusinessesForSale: the full listing text). Wording that says the opposite ("not a franchise",
"no licence required") is removed first, so it never counts.

Flags are a comma-separated string in the data files: "franchise,cash_only,licence,food". DealLedger deals can also
carry "undated": already for sale when DealLedger first read that broker's site, so first_seen is not a listing date.
"""

from __future__ import annotations

import re

_LIC = r"licen[sc]"
_FR = r"franchis"

# Phrases that mention the word but mean the opposite, or mean something else.
_IGNORE = re.compile(
    rf"\b(?:not|isn'?t|never|no|non|without)\s*-?\s*(?:an?\s+|any\s+|part\s+of\s+an?\s+)?{_FR}\w*(?:\s+(?:fees?|royalt\w+|agreements?))?"
    rf"|\b(?:ready|potential|opportunity|ability|able|option|possib\w+|primed|positioned|plan\w*|easily|could|can)\s+(?:to\s+|for\s+(?:a\s+)?|be\s+)?{_FR}\w*"
    rf"|\b{_FR}(?:e|ing)\s+(?:potential|ready|possibilit\w+|opportunit(?:y|ies)\s+(?:exist|for\s+growth)|expansion|model\s+potential)"
    rf"|\b(?:expand|grow|growth|scale)\w*\s+(?:\w+\s+){{0,3}}(?:through|via|by|with)\s+{_FR}\w*"
    r"|\bno\s+royalt\w+"
    rf"|\bno\s+(?:\w+\s+){{0,3}}{_LIC}\w*(?:\s+(?:is\s+|are\s+)?(?:required|needed|necessary))?"
    rf"|\b{_LIC}\w*\s+(?:is\s+|are\s+)?not\s+(?:required|needed|necessary)"
    rf"|\bnot\s+(?:need|require)\w*\s+(?:\w+\s+){{0,3}}{_LIC}\w*"
    rf"|\b(?:broker|real\s+estate|business|beer|wine|liquor|alcohol|software|state|city|driver'?s?)\s+{_LIC}\w*"
    r"|\bnot\s+(?:a\s+)?(?:all[-\s]+)?cash[-\s]+only",
    re.I)

FRANCHISE_TITLE = re.compile(rf"\b{_FR}(?:e|es|ed|ee|ees)\b", re.I)
FRANCHISE_TEXT = re.compile(
    rf"\b{_FR}(?:ee|ees|or|ors)\b"
    rf"|\b{_FR}e\s+(?:agreements?|fees?|transfer|locations?|units?|territor\w+|resale|brand|system|support|business|store|restaurant|approval|requirements?)\b"
    rf"|\b(?:established|existing|national|nationally|leading|well[-\s]known|popular|recogni[sz]ed|profitable|turn-?key|operating|top|this)\s+(?:\w+\s+){{0,3}}{_FR}e[ds]?\b"
    r"|\broyalt(?:y|ies)\s+(?:of|fee|is|are|rate|payments?)\b", re.I)

CASH_ONLY = re.compile(
    r"\ball[-\s]+cash\s+(?:offers?|deals?|sales?|buyers?|purchase|transactions?|price|terms|at\s+clos\w+|only)\b"
    r"|\bcash\s+(?:buyers?|offers?|deals?|sales?|purchase|transactions?)\s+only\b"
    r"|\bcash[-\s]only\s+(?:offers?|deals?|sales?|buyers?|purchase|transactions?)\b"
    r"|\bonly\s+(?:accept\w*\s+|consider\w*\s+|entertain\w*\s+)?(?:all[-\s]+)?cash\s+(?:offers?|buyers?|deals?)\b"
    r"|\b(?:must|has\s+to|needs?\s+to|will)\s+be\s+(?:an?\s+)?(?:all[-\s]+)?cash\b(?!\s*[-\s]?flow)"
    r"|\b(?:not|isn'?t)\s+(?:eligible|qualified|approved|available)\s+for\s+(?:an?\s+)?(?:sba|bank)\b"
    r"|\b(?:not|won'?t|doesn'?t|does\s+not|will\s+not)\s+qualify\s+for\s+(?:an?\s+)?(?:sba|bank)\b"
    r"|\bno\s+(?:sba|bank)(?:\s+(?:loans?|financing|lending|buyers?))\b(?!\s+(?:is\s+|are\s+)?(?:needed|required|necessary))", re.I)

LICENCE = re.compile(
    rf"\b(?:buyers?|purchasers?|new\s+owners?|owners?|operators?|successor)\s+(?:must|needs?\s+to|will\s+need\s+to|is\s+required\s+to|will\s+be\s+required\s+to|should)\s+(?:\w+\s+){{0,4}}(?:an?\s+)?(?:\w+[-'’\s]+){{0,4}}{_LIC}(?:e|ed|es|ing|ure|ee)\b"
    rf"|\b{_LIC}(?:e|es|ing|ure)\s+(?:is\s+|are\s+|will\s+be\s+)?(?:required|needed|necessary|mandatory)\b"
    rf"|\b(?:requires?|needs?)\s+(?:an?\s+)?(?:\w+\s+){{0,3}}{_LIC}(?:e|es|ed|ure)\b"
    rf"|\bmust\s+(?:be|have|hold)\s+(?:an?\s+)?(?:\w+[-'’\s]+){{0,4}}{_LIC}(?:e|ed|es|ure)\b"
    rf"|\b(?:contractor'?s?|electrical|electrician'?s?|plumbing|plumber'?s?|hvac|mechanical|roofing|trade|medical|nursing|pharmacist|cpa|engineering|pest\s+control|applicator'?s?)\s+{_LIC}(?:e|es)\b"
    rf"|(?<!\d )\b{_LIC}ed\s+(?:contractor|electrician|plumber|physician|dentist|pharmacist|engineer|cpa|applicator)s?\b"
    r"|\bmaster\s+(?:plumber|electrician)s?\b|\bqualifying\s+(?:agent|individual|party)\b", re.I)

# One mention is not enough ("we clean restaurants"); three or more means it is a food business.
FOOD = re.compile(
    r"\b(?:restaurants?|caf[eé]s?|baker(?:y|ies)|delis?|pizzas?|pizzerias?|eater(?:y|ies)|diners?|cater(?:ing|er)|coffee\s+shops?|"
    r"tavern|bistro|brewer(?:y|ies)|cheese\s?steaks?|sandwich(?:es)?|burgers?|tacos?|taquerias?|sushi|ramen|donuts?|doughnuts?|bagels?|"
    r"ice\s+cream|frozen\s+yogurt|boba|smoothies?|dine[-\s]in|take-?out|drive[-\s]thru|menus?|chefs?|fast[-\s]casual|food\s+trucks?|"
    r"quick[-\s]service|qsr|kitchen\s+staff|hoagies?)\b", re.I)
FOOD_MIN = 3


def flags_of(title: str, category: str = "", text: str = "") -> str:
    head = _IGNORE.sub(" ; ", f"{title or ''} . {category or ''}")
    body = _IGNORE.sub(" ; ", text or "")
    out = []
    if FRANCHISE_TITLE.search(head) or FRANCHISE_TEXT.search(body):
        out.append("franchise")
    if CASH_ONLY.search(head) or CASH_ONLY.search(body):
        out.append("cash_only")
    if LICENCE.search(head) or LICENCE.search(body):
        out.append("licence")
    if len(FOOD.findall(text or "")) >= FOOD_MIN:
        out.append("food")
    return ",".join(out)


def merge_flags(*parts: str) -> str:
    """Union, in a fixed order, so the data file doesn't change when nothing did."""
    have = {f for p in parts for f in (p or "").split(",") if f}
    return ",".join(f for f in ("franchise", "cash_only", "licence", "food", "undated") if f in have)
