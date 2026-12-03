"""Flesch reading ease, implemented here (no library).

score = 206.835 - 1.015 * (words / sentences) - 84.6 * (syllables / words)
60-70 is plain English that most adults read easily; under 30 reads like a legal notice.
Numbers and code citations are not counted as words (they have no syllables to count).
"""
import re

_SENT = re.compile(r"[.!?]+(?=\s|$)")
_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")


def syllables(word: str) -> int:
    w = word.lower()
    if len(w) <= 3:
        return 1
    w = re.sub(r"'s$", "", w)
    w = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", w)   # silent endings: makes, named, make
    w = re.sub(r"^y", "", w)
    groups = re.findall(r"[aeiouy]{1,2}", w)
    return max(1, len(groups))


def stats(text: str) -> dict:
    sentences = [s for s in _SENT.split(text) if _WORD.search(s)]
    words = _WORD.findall(text)
    syl = sum(syllables(w) for w in words)
    return {"sentences": max(1, len(sentences)), "words": max(1, len(words)), "syllables": syl}


def flesch(text: str) -> float:
    s = stats(text)
    return round(206.835 - 1.015 * s["words"] / s["sentences"] - 84.6 * s["syllables"] / s["words"], 1)
