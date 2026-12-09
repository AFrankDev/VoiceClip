import re

ACRONYMS = {
    "ai", "api", "bios", "ceo", "cpu", "css", "db", "dna", "gpu", "html",
    "http", "https", "ip", "json", "linux", "llc", "nasa", "pdf", "ram",
    "ssh", "tv", "ui", "uk", "usa", "usb", "url", "vip", "wwe", "x86",
}

TERMINATORS = ".?!;:"

_INTERROGATIVE_FIRST = {
    "what", "who", "where", "when", "why", "how", "is", "are",
    "was", "were", "can", "could", "will", "would", "shall",
    "should", "must", "do", "does", "did", "have", "has", "had",
}


def _first_word(text):
    parts = text.split(None, 1)
    if not parts:
        return ""
    return parts[0].strip(".,!?;:\"'()")


def is_question(text):
    word = _first_word(text).lower()
    return word in _INTERROGATIVE_FIRST


def _has_marks(text):
    return any(c in text for c in TERMINATORS)


def _repair_casing(text):
    out = []
    for w in text.split():
        core = w.strip(TERMINATORS + "\"'()]")
        low = core.lower()
        if low in ACRONYMS or (low.isupper() and len(core) <= 4 and "'" not in low):
            out.append(low.upper())
        elif low == "i":
            out.append("I")
        else:
            out.append(low.capitalize())
    return " ".join(out)


_CONTRACTIONS = {
    "im": "I'm", "ive": "I've", "ill": "I'll", "id": "I'd",
    "its": "It's", "dont": "don't", "cant": "can't", "wont": "won't",
    "isnt": "isn't", "arent": "aren't", "wasnt": "wasn't", "didnt": "didn't",
    "doesnt": "doesn't", "hasnt": "hasn't", "havent": "haven't",
    "hadnt": "hadn't", "wouldnt": "wouldn't", "couldnt": "couldn't",
    "shouldnt": "shouldn't",
}


def normalize(raw, finalize=True):
    if not raw or not raw.strip():
        return ""
    text = raw.strip()
    marks = _has_marks(text)
    all_caps = not any(ch.islower() for ch in text)
    if all_caps:
        text = _repair_casing(text)
    elif not marks:
        for short, full in _CONTRACTIONS.items():
            text = re.compile(r"\b" + short + r"\b").sub(full, text)
    text = re.sub(r"\bi\b", "I", text)
    if text and text[0].islower():
        text = text[0].upper() + text[1:]
    if finalize and text and text[-1] not in TERMINATORS:
        text += "?" if is_question(text) else "."
    return text
