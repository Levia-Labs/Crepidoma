"""Decode a file and find literals in its bytes, on a word edge only. Pure.

Usage: imported by `scrub_hidden_source.py`.
A file is cut into its letter-and-digit runs; only a literal whose runs are all there is searched
for.
"""

from __future__ import annotations

NOT_ALNUM = bytes(b if 48 <= b <= 57 or 65 <= b <= 90 or 97 <= b <= 122 else 32 for b in range(256))
BINARY_PROBE = 8000  # git calls a file binary on a NUL byte this early


def decode(data: bytes) -> str | None:
    """Text of a file in UTF-8, UTF-16 or UTF-32; None for what cannot be read as text."""
    if data[:4] in (b"\xff\xfe\0\0", b"\0\0\xfe\xff"):
        encodings = ["utf-32"]
    elif data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        encodings = ["utf-16"]
    elif b"\0" not in data:
        return data.decode("utf-8-sig", "replace")
    else:  # UTF-16 without a mark: ASCII text has a zero in every other place
        even, odd = data[0::2].count(0), data[1::2].count(0)
        half = len(data) // 2
        wide = len(data) % 2 == 0 and max(even, odd) > half * 0.6 and min(even, odd) < half * 0.1
        encodings = ["utf-16-le" if odd > even else "utf-16-be"] if wide else []
    for encoding in encodings:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            return None
    return None


def runs(data: bytes) -> list[bytes]:
    return data.translate(NOT_ALNUM).split()


def _edge(data: bytes, index: int) -> bool:
    return index < 0 or index >= len(data) or NOT_ALNUM[data[index]] == 32


def on_edge(data: bytes, word: bytes) -> bool:
    """True when `word` occurs without a letter or digit running on past either end of it."""
    left, right = NOT_ALNUM[word[0]] != 32, NOT_ALNUM[word[-1]] != 32
    start = data.find(word)
    while start >= 0:
        if (not left or _edge(data, start - 1)) and (not right or _edge(data, start + len(word))):
            return True
        start = data.find(word, start + 1)
    return False


class Matcher:
    """Which of the literals one file holds."""

    def __init__(self, words: list[bytes], fold: bool = False) -> None:
        self.fold = fold  # `words` are lower case; compare a lowered file
        self.whole: set[bytes] = set()  # a single run: present exactly when the run is
        self.anchored: dict[bytes, list[tuple[bytes, frozenset[bytes]]]] = {}
        self.loose: list[bytes] = []  # no ASCII letter or digit to anchor on
        for word in words:
            parts = runs(word)
            if parts == [word]:
                self.whole.add(word)
            elif parts:
                anchor = max(parts, key=len)
                self.anchored.setdefault(anchor, []).append((word, frozenset(parts)))
            else:
                self.loose.append(word)

    def file_hits(self, data: bytes) -> set[bytes]:
        if b"\0" in data[:BINARY_PROBE] or data[:2] in (b"\xff\xfe", b"\xfe\xff"):
            text = decode(data)
            if text is None:
                return set()
            data = text.encode("utf-8")
        if self.fold:
            data = data.lower()
        present = set(runs(data))
        hits = self.whole & present
        for anchor in present.intersection(self.anchored):
            hits |= {
                word
                for word, parts in self.anchored[anchor]
                if parts <= present and on_edge(data, word)
            }
        hits |= {word for word in self.loose if word in data}
        return hits
