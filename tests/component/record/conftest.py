"""Fixtures for the record suite. The corpus is real self-play with the public game record on
(`support.record_check.build`): every ordered pair of the coverage decks, mirrors included (RECORD_GAMES games per
pair, default 1, scaled like the action-space corpus: 8 games a pair), then every ordered pair of the 11 real decks
(`support.pool.real_deck_files`), mirrors included, RECORD_GAMES games each. Cached on disk like the other corpora
(support.cache.cached)."""
import os

import pytest

pytest.register_assert_rewrite("support.record_scenes")  # its check() asserts: show their diffs

from support import pool as P  # noqa: E402
from support import record_check as RC  # noqa: E402
from support.cache import cached  # noqa: E402
from support.fixtures import _cwd_in_src  # noqa: F401,E402
from support.paths import SRC  # noqa: E402


@pytest.fixture(scope="session")
def record_corpus():
    games = int(os.environ.get("RECORD_GAMES", "1"))

    def build():
        prev = os.getcwd()
        os.chdir(SRC)
        try:
            return RC.build([(P.build_pool(), games), (P.build_pool(P.real_deck_files()), games)])
        finally:
            os.chdir(prev)

    return cached("record_corpus", build, extra=[__file__], key=games)
