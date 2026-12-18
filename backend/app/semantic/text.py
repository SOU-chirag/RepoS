"""Tiny text helpers shared by the offline embedder and the lexical re-ranking of search hits.

Code is full of compound identifiers (`get_current_user`, `verifyPassword`, `HTTPServer`). Splitting them into words is
what lets a plain-English query line up with code at all, so both the fallback embedder and the lexical bonus use it.
"""
import re

_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")

STOPWORDS = frozenset("""
a about all an and any are as at be been by can do does for from get has have how i if in into is it its of on or
should so that the their then there these this to was were what when where which who why will with without you your
find show me my code function functions class classes method methods file files handled handle handling implemented
implementation used use using work works
""".split())

# one pass, first match wins; the result must stay at least 3 letters long
_SUFFIXES = ("ions", "ion", "ings", "ing", "ers", "er", "ors", "or", "ed", "es", "s", "e", "ly")


def split_words(text: str) -> list:
    """'getCurrentUser_v2' -> ['get', 'current', 'user', 'v', '2'] (lower case)."""
    return [w.lower() for w in _WORD.findall(text or "")]


def stem(word: str) -> str:
    """Very small suffix stripper: authentication / authenticate / authenticated / authenticator -> 'authenticat'."""
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


def tokens(text: str, drop_stopwords: bool = True) -> list:
    out = []
    for word in split_words(text):
        if drop_stopwords and word in STOPWORDS:
            continue
        if len(word) < 2 and not word.isdigit():
            continue
        out.append(stem(word))
    return out
