"""Rules that turn the website's product names into comparable code + words.

Only used for matching; the bot still selects the name exactly as the site
spells it. Add new spellings to the tables below.
"""
import re

# spellings written as two words or with typos -> one standard form
PHRASES = [
    (r"TRACK[- ]?SUITS?|TRAXSUITS?", "TRACKSUIT"),
    (r"SWEAT[- ]SHIRTS?", "SWEATSHIRT"),
    (r"WIND[- ]?JACKETS?|WINDBREAKERS?|ANORAKS?", "JACKET"),
    (r"SWIMWEAR", "SWIM SHORTS"),
    (r"MT[- ]SHIRT", "M T-SHIRT"),
    (r"T[- ]?SHIRTS?", "T-SHIRT"),
]

WORDS = {
    # group
    "M": "MENS", "MEN": "MENS", "B": "BOYS", "BOY": "BOYS", "GIRL": "GIRLS",
    "WOMEN": "WOMENS", "WOMAN": "WOMENS", "LADIES": "WOMENS", "US": "UNISEX",
    "BABY": "BABIES", "BABYS": "BABIES", "BABIE": "BABIES",
    # garment
    "JAKET": "JACKET", "POLLOVER": "PULLOVER", "PULLOVERS": "PULLOVER",
    "POLLOVERS": "PULLOVER", "JACKETS": "JACKET", "SHORT": "SHORTS",
    "SLEEVES": "SLEEVE", "T-SHIRTS": "T-SHIRT", "TOPS": "TOP", "SOCK": "SOCKS",
}

# words that do not say what the product is (the HS code tells knit from woven)
IGNORE = {"KN", "KNITTED", "WOVEN", "KG", "KGS", "CK", "CU", "OCL", "USA",
          "HTS", "CODE", "C", "D", "E", "N"}


def words(text):
    text = text.upper().replace("’", "").replace("'", "")
    for pattern, standard in PHRASES:
        text = re.sub(rf"\b(?:{pattern})\b", standard, text)
    found = (WORDS.get(w, w) for w in re.findall(r"[A-Z]+(?:-[A-Z]+)*", text))
    return {w for w in found if w not in IGNORE}


def code(name):
    """The HS code anywhere in the name: front, end, in brackets or dotted."""
    name = re.sub(r"\b(\d{2})\.(\d{4})\b", r"\1\2", name)
    found = re.search(r"(?<![\d.])\d{4,}", name)
    return found[0] if found else ""


def shared_digits(option_code, hs_code):
    """How many leading digits the two codes have in common."""
    count = 0
    for a, b in zip(option_code, hs_code):
        if a != b:
            break
        count += 1
    return count


def code_differs(option_code, hs_code):
    """True unless every digit both codes have is the same."""
    return shared_digits(option_code, hs_code) < min(len(option_code), len(hs_code))


def code_fits(option_code, hs_code):
    """Same first 4 digits (the HS heading); the name then decides."""
    return len(option_code) >= 4 and option_code[:4] == hs_code[:4]
