"""Word overlap with archived comments. The index is local to one post."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from typing import NamedTuple

Words = tuple[str, ...]


def _words(text: str) -> Words:
    return tuple(re.findall(r"\w+", text.casefold()))


def _spans(words: Words) -> set[Words]:
    return {words[i : i + 8] for i in range(len(words) - 7)}


class CommentMatch(NamedTuple):
    exact: bool
    at_least_eight_words: bool
    shared_eight_words: bool

    @property
    def reused(self) -> bool:
        return self.exact or self.shared_eight_words


class CommentIndex:
    """Count a phrase at most once per comment, even when it repeats."""

    def __init__(self, bodies: Iterable[str]) -> None:
        self.exact: Counter[Words] = Counter()
        self.spans: Counter[Words] = Counter()
        for text in bodies:
            words = _words(text)
            self.exact[words] += 1
            self.spans.update(_spans(words))

    def match(self, text: str, *, exclude_self: bool = False) -> CommentMatch:
        """Use exclude_self only for an archived control already in this index."""
        words = _words(text)
        own = int(exclude_self)
        return CommentMatch(
            bool(words) and self.exact[words] > own,
            len(words) >= 8,
            any(self.spans[span] > own for span in _spans(words)),
        )
