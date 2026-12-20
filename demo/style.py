"""How carefully a customer types: typos, lowercase, missing apostrophes, texting shorthand.

Order numbers, emails and anything with a digit or ``@`` are never altered, so a typo layer
cannot turn a real order number into a wrong one by accident. (Deliberately wrong order
numbers are made earlier, on purpose, and recorded in the ticket's metadata.)
"""

from __future__ import annotations

import random
import re

# Weights for clean, light, sloppy, texting.
QUALITY_BY_CHANNEL = {
    "email": (0.55, 0.25, 0.17, 0.03),
    "web_form": (0.45, 0.28, 0.22, 0.05),
    "chat": (0.22, 0.25, 0.25, 0.28),
}
QUALITIES = ("clean", "light", "sloppy", "texting")

COMMON_MISSPELLINGS = {
    "received": "recieved", "address": "adress", "tomorrow": "tommorow",
    "package": "pakage", "until": "untill", "which": "wich", "because": "becuase",
    "really": "realy", "arrived": "arived", "separate": "seperate", "definitely": "definately",
    "cancel": "cancell", "already": "allready", "waiting": "wating", "returned": "retuned",
    "shipping": "shiping", "delivered": "delivred", "warranty": "warrenty",
    "necessary": "neccessary", "refund": "refnd", "order": "oder", "please": "plese",
}  # fmt: skip
TEXTING = {
    "you": "u", "your": "ur", "please": "pls", "thanks": "thx", "because": "bc",
    "don't": "dont", "i'm": "im", "can't": "cant", "it's": "its", "what's": "whats",
    "haven't": "havent", "didn't": "didnt", "doesn't": "doesnt", "probably": "prob",
    "tonight": "tonite", "okay": "ok", "are": "r",
}  # fmt: skip
KEYBOARD_NEIGHBORS = {
    "a": "qs", "b": "vn", "c": "xv", "d": "sf", "e": "wr", "f": "dg", "g": "fh", "h": "gj",
    "i": "uo", "j": "hk", "k": "jl", "l": "k", "m": "n", "n": "bm", "o": "ip", "p": "o",
    "q": "w", "r": "et", "s": "ad", "t": "ry", "u": "yi", "v": "cb", "w": "qe", "x": "zc",
    "y": "tu", "z": "x",
}  # fmt: skip

_WORD = re.compile(r"[A-Za-z']+")
_PROTECTED = re.compile(r"\S*[\d@<>]\S*")


def pick_quality(channel: str, persona: str, rng: random.Random) -> str:
    weights = list(QUALITY_BY_CHANNEL[channel])
    if persona == "formal":
        weights = [0.85, 0.15, 0.0, 0.0]
    elif persona == "terse":
        weights[2] += 0.15
        weights[3] += 0.10
    return rng.choices(QUALITIES, weights=weights)[0]


def _typo(word: str, rng: random.Random) -> str:
    lower = word.lower()
    if lower in COMMON_MISSPELLINGS and rng.random() < 0.7:
        wrong = COMMON_MISSPELLINGS[lower]
        return wrong.capitalize() if word[0].isupper() else wrong
    if len(word) < 4 or not word.isalpha():
        return word
    i = rng.randrange(1, len(word) - 1)
    op = rng.choice(("swap", "drop", "double", "neighbor"))
    if op == "swap":
        return word[:i] + word[i + 1] + word[i] + word[i + 2 :]
    if op == "drop":
        return word[:i] + word[i + 1 :]
    if op == "double":
        return word[:i] + word[i] + word[i:]
    near = KEYBOARD_NEIGHBORS.get(word[i].lower())
    return word[:i] + rng.choice(near) + word[i + 1 :] if near else word


def _map_words(text: str, fn) -> str:
    """Apply ``fn`` to each word, leaving protected tokens (numbers, emails, markup) alone."""
    out: list[str] = []
    pos = 0
    for m in _PROTECTED.finditer(text):
        out.append(_WORD.sub(lambda w: fn(w.group(0)), text[pos : m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(_WORD.sub(lambda w: fn(w.group(0)), text[pos:]))
    return "".join(out)


def add_typos(text: str, count: int, rng: random.Random) -> str:
    words = [m for m in _WORD.finditer(text) if len(m.group(0)) >= 4]
    protected = [m.span() for m in _PROTECTED.finditer(text)]
    words = [w for w in words if not any(a <= w.start() < b for a, b in protected)]
    if not words or count <= 0:
        return text
    chosen = sorted(rng.sample(words, min(count, len(words))), key=lambda m: m.start(),
                    reverse=True)  # fmt: skip
    for m in chosen:
        text = text[: m.start()] + _typo(m.group(0), rng) + text[m.end() :]
    return text


def _drop_apostrophes(text: str) -> str:
    return _map_words(text, lambda w: w.replace("'", "") if w.lower() != "i'll" else "ill")


def _lower_starts(text: str, rng: random.Random) -> str:
    def low(m: re.Match[str]) -> str:
        word = m.group(2)
        if word.isupper() and len(word) > 1:
            return m.group(0)
        return m.group(1) + word[0].lower() + word[1:] if rng.random() < 0.7 else m.group(0)

    return re.sub(r"(^|[.!?]\s+)([A-Za-z]+)", low, text)


def _texting(text: str) -> str:
    def swap(word: str) -> str:
        return TEXTING.get(word.lower(), word.lower())

    text = _map_words(text, swap)
    return re.sub(r"\.(\s|$)", r"\1", text)  # drop full stops at sentence ends


def shout(text: str, rng: random.Random) -> str:
    """Angry writers capitalize a sentence and stack exclamation marks."""
    sentences = re.split(r"(?<=[.!?])\s+", text)
    if len(sentences) > 1 and rng.random() < 0.5:
        k = rng.randrange(len(sentences))
        sentences[k] = _map_words(sentences[k], str.upper)
    text = " ".join(sentences)
    if rng.random() < 0.6:
        text = re.sub(r"[.!]$", "!!!", text.rstrip()) if text.rstrip()[-1:] in ".!" else text
    return text


def apply_quality(text: str, quality: str, rng: random.Random) -> str:
    """Rewrite one block of text at the given care level."""
    if quality == "clean":
        return text
    if quality == "light":
        return add_typos(text, 1, rng) if rng.random() < 0.8 else text
    if quality == "sloppy":
        text = add_typos(text, rng.randint(1, 3), rng)
        if rng.random() < 0.5:
            text = _drop_apostrophes(text)
        if rng.random() < 0.5:
            text = _lower_starts(text, rng)
        if rng.random() < 0.4:
            text = text.rstrip(".")
        return text
    text = _texting(text)
    return add_typos(text, rng.randint(0, 2), rng)
