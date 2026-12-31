"""Bounded candidate ranking for lexically or semantically related chunks."""

import heapq
import math
import re
from array import array
from collections import Counter, defaultdict

# Keep names like IT-101 and CI/CD intact, and allow matching their components.
_WORD = re.compile(r"[\u3400-\u9fff]+|[a-z0-9]+(?:[._/-][a-z0-9]+)*(?:\+\+|#)?")
_MEDIA = re.compile(r"^(图片|表格|正文) · ")


def media_row(row):
    return bool(_MEDIA.match(row["section"]))


def tokens(text):
    result = []
    for word in _WORD.findall(text.casefold()):
        if "\u3400" <= word[0] <= "\u9fff":
            result.extend(word)
            result.extend(word[i : i + 2] for i in range(len(word) - 1))
        else:
            result.append(word)
            parts = re.split(r"[._/-]", word)
            if len(parts) > 1:
                result.extend(parts)
    return result


class LexicalIndex:
    """BM25 with short inverted postings. Build once per ACL and corpus revision.

    Each pair in a posting list is (row number, term frequency).
    Robertson IDF with +1 keeps terms useful even with a single document.
    """

    def __init__(self, rows):
        self.ids = []
        lengths = []
        self.postings = defaultdict(lambda: array("I"))
        for i, row in enumerate(rows):
            terms = tokens(row["section"] + " " + row["text"])
            self.ids.append(row["id"])
            lengths.append(len(terms))
            for word, count in Counter(terms).items():
                self.postings[word].extend((i, count))
        avg = (sum(lengths) / len(lengths) if lengths else 0) or 1
        self.norm = [1.5 * (0.25 + 0.75 * length / avg) for length in lengths]

    def top(self, terms, limit):
        scores = defaultdict(float)
        for word, count in Counter(terms).items():
            posting = self.postings.get(word)
            if not posting:
                continue
            df = len(posting) // 2
            weight = math.log1p((len(self.ids) - df + 0.5) / (df + 0.5)) * count * 2.5
            for i in range(0, len(posting), 2):
                idx, freq = posting[i], posting[i + 1]
                scores[idx] += weight * freq / (freq + self.norm[idx])
        ranked = heapq.nsmallest(limit, scores, key=lambda i: (-scores[i], i))
        return [self.ids[i] for i in ranked]


def fuse(dense, lexical):
    """RRF over at most two bounded lists, with dense order breaking ties."""
    scores = defaultdict(float)
    for channel in (dense, lexical):
        for pos, ident in enumerate(channel, start=1):
            scores[ident] += 1 / (60 + pos)
    return sorted(scores, key=scores.get, reverse=True)
