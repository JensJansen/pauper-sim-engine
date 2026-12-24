"""Shared fixtures. A tier/component conftest opts in with:  from support.fixtures import _cwd_in_src  # noqa: F401"""
import os

import pytest

from support.paths import SRC


@pytest.fixture(autouse=True)
def _cwd_in_src():
    """Runs each test with cwd=src/. A few tests were written against it. pytest runs from the repo root, so this sets it for each
    test and restores it after."""
    prev = os.getcwd()
    os.chdir(SRC)
    try:
        yield
    finally:
        os.chdir(prev)


def activate(state, resolve, permanent, cost=None):
    """Run an ability's resolve the way drl_env activates it (game.begin_activation, 602.2b): its targets first, then the
    mana `cost`, then the non-mana cost the resolve records with add_cast_cost, then the push."""
    import game
    game.begin_activation(state, cost or {}, lambda s: resolve(s, permanent))
