"""Fixtures for the action-space suite. Several tests here (the pointer bridge) rely on cwd=src/ (see
support.fixtures._cwd_in_src). The corpus -- real decisions from random-legal self-play over every ordered deck pair,
compared with the independent oracle at decision time -- is built once per session and cached on disk under a key that
covers ALL of src/, the decklists and the corpus/oracle code (support.cache.source_hash), so it can never go stale.
Knobs: ACTION_CORPUS_GAMES (games per ordered deck pair, default 3, scaled up by support.action_corpus.CALIBRATED_PAIRS / the pool's pair count), ACTION_CORPUS_NOCACHE=1."""
import os

import pytest

from support import action_corpus as AC
from support.cache import cached
from support.fixtures import _cwd_in_src  # noqa: F401

@pytest.fixture(scope="session")
def action_corpus():
    games = int(os.environ.get("ACTION_CORPUS_GAMES", "3"))

    def build():
        prev = os.getcwd()
        os.chdir(AC.SRC)
        try:
            return AC.build_corpus(games_per_pair=games)
        finally:
            os.chdir(prev)

    return cached("action_corpus", build, key=games)
