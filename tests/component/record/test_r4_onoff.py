"""R4: turning the record on changes nothing in the game. Each sampled game (seeded random legal play,
support.action_corpus.play_one: every ordered pair of the coverage decks and every RECORD_ONOFF_STEP-th ordered pair
of the 11 real decks, mirrors included) is played twice from the same seeds, record off and on: both with the replay
event log on, and both with it off, as in training (GameState.draw takes its fast path only with both logs off). The
two must have the same state at every decision (a digest of the full deep fingerprint, support.fingerprint, which
leaves the record itself out, with its open-payment bookkeeping), the same legal action set at every decision, the
same event log when it is on (its text, less the memory addresses in the reprs of the functions it logs), and the
same final state. Ignored: the bookkeeping flags `_logged_pt` (the replay viewer's, refreshed only
while logging) and `_record_snapshot` (the record's last-reported board state, set only while it is on)."""
import os
import re

import pytest

import game
from support import action_corpus as AC
from support import pool as P
from support import trace as T

IGNORE = ("_logged_pt", "_record_snapshot")
STEP = int(os.environ.get("RECORD_ONOFF_STEP", "4"))


def _samples():
    out = []
    for which, files in (("coverage", None), ("real", P.real_deck_files())):
        names = sorted(P.build_pool(files)[0])
        pairs = [(a, b) for a in names for b in names]
        out += [(which, pi, a, b) for pi, (a, b) in enumerate(pairs) if which == "coverage" or pi % STEP == 0]
    return out


SAMPLES = _samples()
POOLS = {}


def _pool(which):
    if which not in POOLS:
        POOLS[which] = P.build_pool(None if which == "coverage" else P.real_deck_files())
    return POOLS[which]


def _play(which, pi, a, b, record):
    out = {"digests": [], "legal": [], "error": None}

    def on_decision(state, seat, deck, dec, legal, ctxs, tables):
        out["state"] = state
        out["digests"].append(T.digest(state, ignore_keys=IGNORE))
        out["legal"].append(tuple(int(i) for i in legal))

    prev, AC.CURRENT = AC.CURRENT, AC.Game(a, b, 0, pi, 0, _pool(which))
    try:
        AC.play_one(AC.CURRENT, on_decision, record=record)
    except Exception as e:  # noqa: BLE001 -- a crash is part of what the game did; the comparison reports it
        out["error"] = repr(e)[:300]
    finally:
        AC.CURRENT = prev
    out["final"] = T.digest(out["state"], ignore_keys=IGNORE)
    # The replay log writes some objects as their repr, a function's with its memory address: not game content.
    out["event_log"] = re.sub(r" at 0x[0-9A-Fa-f]+", "", repr(out["state"].event_log))
    out["record_log"] = out["state"].record_log
    return out


@pytest.mark.parametrize("event_log", ["log", "nolog"])
@pytest.mark.parametrize("which,pi,a,b", SAMPLES, ids=[f"{w}-{a}-vs-{b}" for w, _pi, a, b in SAMPLES])
def test_the_record_on_plays_the_same_game(which, pi, a, b, event_log, monkeypatch):
    if event_log == "log":
        real = game.new_multiplayer_game_state
        monkeypatch.setattr(game, "new_multiplayer_game_state",
                            lambda *args, **kw: real(*args, **{**kw, "event_log": []}))
    off, on = _play(which, pi, a, b, False), _play(which, pi, a, b, True)
    assert off["record_log"] is None and on["record_log"], "the record must be off, then on"
    assert on["error"] == off["error"], f"record off: {off['error']}; record on: {on['error']}"
    first = next((i for i, (x, y) in enumerate(zip(off["digests"], on["digests"])) if x != y), None)
    assert first is None and len(off["digests"]) == len(on["digests"]), f"states differ from decision {first}"
    assert off["legal"] == on["legal"]
    assert off["event_log"] == on["event_log"]
    assert off["final"] == on["final"]


def test_the_samples_cover_every_deck_and_mirrors():
    decks = {d for _w, _pi, a, b in SAMPLES for d in (a, b)}
    assert len(decks) == 15 and any(a == b for _w, _pi, a, b in SAMPLES if _w == "real"), decks
