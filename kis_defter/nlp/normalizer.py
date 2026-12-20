"""
Text normalisation for Amharic transcripts.

- Letters that sound the same are written one way: ሐ and ኀ become ሀ, ሠ becomes ሰ, ዐ becomes አ,
  ፀ becomes ጸ. The speech model was trained on text normalised the same way.
- Ge'ez numerals become digits (፲፭ -> 15).
- Spoken numbers become digits (ሶስት መቶ ሃምሳ -> 350). The speech model writes prices as words.
- Punctuation is removed and whitespace collapsed.
"""
import re
from typing import Dict, List, Optional

HOMOPHONE_MAP: Dict[str, str] = {
    'ሐ': 'ሀ', 'ሑ': 'ሁ', 'ሒ': 'ሂ', 'ሓ': 'ሃ', 'ሔ': 'ሄ', 'ሕ': 'ህ', 'ሖ': 'ሆ', 'ሗ': 'ኋ',
    'ኀ': 'ሀ', 'ኁ': 'ሁ', 'ኂ': 'ሂ', 'ኃ': 'ሃ', 'ኄ': 'ሄ', 'ኅ': 'ህ', 'ኆ': 'ሆ',
    'ሠ': 'ሰ', 'ሡ': 'ሱ', 'ሢ': 'ሲ', 'ሣ': 'ሳ', 'ሤ': 'ሴ', 'ሥ': 'ስ', 'ሦ': 'ሶ', 'ሧ': 'ሷ',
    'ዐ': 'አ', 'ዑ': 'ኡ', 'ዒ': 'ኢ', 'ዓ': 'ኣ', 'ዔ': 'ኤ', 'ዕ': 'እ', 'ዖ': 'ኦ',
    'ፀ': 'ጸ', 'ፁ': 'ጹ', 'ፂ': 'ጺ', 'ፃ': 'ጻ', 'ፄ': 'ጼ', 'ፅ': 'ጽ', 'ፆ': 'ጾ',
}

GEEZ_NUMERALS: Dict[str, int] = {
    '፩': 1, '፪': 2, '፫': 3, '፬': 4, '፭': 5, '፮': 6, '፯': 7, '፰': 8, '፱': 9,
    '፲': 10, '፳': 20, '፴': 30, '፵': 40, '፶': 50, '፷': 60, '፸': 70, '፹': 80, '፺': 90,
    '፻': 100, '፼': 10000,
}

# Number words that can stand alone as a quantity ("ሁለት ኬክ").
AMHARIC_NUMBER_WORDS: Dict[str, int] = {
    'አንድ': 1, 'አንዲት': 1,
    'ሁለት': 2,
    'ሶስት': 3, 'ሦስት': 3,
    'አራት': 4,
    'አምስት': 5,
    'ስድስት': 6,
    'ሰባት': 7,
    'ስምንት': 8,
    'ዘጠኝ': 9,
    'አስር': 10, 'ዐስር': 10,
    'ሃያ': 20, 'ሀያ': 20,
    'ሰላሳ': 30, 'ሠላሳ': 30,
    'አርባ': 40,
    'ሃምሳ': 50, 'ሀምሳ': 50, 'ሓምሳ': 50,
    'ስድሳ': 60,
    'ሰባ': 70,
    'ሰማንያ': 80,
    'ዘጠና': 90,
    'መቶ': 100,
    'ሺህ': 1000, 'ሺ': 1000,
}

# Additional forms that only occur inside a longer number, plus common spoken variants.
_NUMBER_VALUES: Dict[str, int] = {
    **AMHARIC_NUMBER_WORDS,
    'አስራ': 10, 'አሥራ': 10,  # as in አስራ አምስት (15)
    'አምሳ': 50,
    'ስልሳ': 60, 'ሰለሳ': 30,
    'ሰማኒያ': 80,
    'ሚሊዮን': 1_000_000, 'ሚልዮን': 1_000_000,
}
_MULTIPLIERS = {100, 1000, 1_000_000}
_PREPOSITIONS = ('በ', 'ለ', 'የ', 'ከ')  # attached to the first word: በሶስት መቶ ("for three hundred")

PUNCT_CHARS = set("!?,.;:()[]{}\"'/-—")
ETHIOPIC_PUNCT = set("፡፣፤፥፦፧።፠")
_GEEZ_RUN = re.compile(r'[፩-፼]+')


def normalize_homophones(text: str) -> str:
    return "".join(HOMOPHONE_MAP.get(ch, ch) for ch in text or "")


def parse_geez_number(geez: str) -> Optional[int]:
    """Value of a Ge'ez numeral string (፲፭ -> 15, ፫፻ -> 300), or None if it contains other characters."""
    if not geez:
        return None
    total = current = 0
    for ch in geez:
        value = GEEZ_NUMERALS.get(ch)
        if value is None:
            return None
        if value in (100, 10000):
            total += (current or 1) * value
            current = 0
        else:
            current += value
    return total + current


def replace_geez_numerals(text: str) -> str:
    def to_digits(match):
        value = parse_geez_number(match.group(0))
        return str(value) if value is not None else match.group(0)

    return _GEEZ_RUN.sub(to_digits, text)


def clean_amharic_text(text: str) -> str:
    """Normalise letters and numerals, drop punctuation, collapse whitespace."""
    if not text:
        return ""
    text = replace_geez_numerals(normalize_homophones(text))
    text = "".join(" " if ch in PUNCT_CHARS or ch in ETHIOPIC_PUNCT else ch for ch in text)
    return re.sub(r'\s+', ' ', text).strip()


def _number_value(token: str) -> Optional[int]:
    if token in _NUMBER_VALUES:
        return _NUMBER_VALUES[token]
    if token.endswith('ና') and token[:-1] in _NUMBER_VALUES:  # መቶና: "hundred and"
        return _NUMBER_VALUES[token[:-1]]
    return None


def _is_number_token(token: str) -> bool:
    if token.isdigit() or _number_value(token) is not None:
        return True
    rest = token[1:]
    return token[:1] in _PREPOSITIONS and bool(rest) and (rest.isdigit() or _number_value(rest) is not None)


def _combine(values: List[int]) -> int:
    """Add up number words read largest unit first: ሁለት ሺ አራት መቶ ሀምሳ = 2*1000 + 4*100 + 50."""
    total = current = 0
    for v in values:
        if v == 100:
            current = (current or 1) * 100
        elif v >= 1000:
            total += (current or 1) * v
            current = 0
        else:
            current += v
    return total + current


def _split_glued_currency(tokens: List[str]) -> List[str]:
    """
    Separate a currency word the speech model glued to a number ("አምሳብር" -> "አምሳ ብር",
    "250ብር" -> "250 ብር"), and read "አብር" right after a number as "ብር", a frequent mishearing.
    """
    out: List[str] = []
    for tok in tokens:
        if tok.endswith('ብር') and len(tok) > 2 and _is_number_token(tok[:-2]):
            out += [tok[:-2], 'ብር']
        elif tok == 'አብር' and out and _is_number_token(out[-1]):
            out.append('ብር')
        else:
            out.append(tok)
    return out


def number_words_to_digits(text: str) -> str:
    """
    Rewrite spoken numbers as digits, keeping a preposition attached to the first word.

    'ሁለት ኬክ በሶስት መቶ ሃምሳ ብር' -> '2 ኬክ በ350 ብር'. Digits followed by a multiplier word are
    combined as well ('በ2 ሺ' -> 'በ2000').
    """
    tokens = _split_glued_currency(text.split())
    out: List[str] = []
    i = 0
    while i < len(tokens):
        prefix, values, j = '', [], i
        while j < len(tokens):
            tok = tokens[j]
            p, v = '', _number_value(tok)
            if v is None and tok[:1] in _PREPOSITIONS and len(tok) > 1:
                p, v = tok[0], _number_value(tok[1:])
            if v is None and j + 1 < len(tokens) and _number_value(tokens[j + 1]) in _MULTIPLIERS:
                if tok.isdigit():
                    p, v = '', int(tok)
                elif tok[:1] in _PREPOSITIONS and tok[1:].isdigit():
                    p, v = tok[0], int(tok[1:])
            # A preposition in the middle of a run starts a new number ("በ5 ለ3").
            if v is None or (p and values):
                break
            if not values:
                prefix = p
            values.append(v)
            j += 1
        if values:
            out.append(f"{prefix}{_combine(values)}")
            i = j
        else:
            out.append(tokens[i])
            i += 1
    return ' '.join(out)
