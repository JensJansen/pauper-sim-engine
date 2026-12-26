"""The memory record's per-card scenarios (tests/component/record/test_r7_*): a hand-built board (game.scenario) with
the record on, the agents' own action rows to act on it, and the record's events as the tests expect them.

`check(state, expected, hide0, hide1)` asserts the omniscient record (each event's envelope stripped, once checked
present) and what each seat sees of it: the expected events, with the cards of the events named in hide0 (seat 0) or
hide1 (seat 1) blinded, as the scenario's own reasoning about who may see what says. game.record.seat_view is what is
under test there: this module never calls it to build an expectation."""
import drl_env
import game
from drl_env import action_bridge as AB
from game import record as R, scenario as S
from game.mana import execute_pool_spend, pool_spend_options
from game.turn import Phase

ENVELOPE = ("turn", "phase", "tp")


def board(s0=None, s1=None, lib0=(), lib1=(), pool0=None, pool1=None):
    """game.scenario.build's two seats, in seat 0's main phase of turn 3, with libraries (top first) and mana pools,
    and the record on. Every permanent is noted as it stands (the board's first stats diff), so the record starts
    empty and reports only what changes."""
    state = S.build(s0 or S.seat(), s1 or S.seat())
    state.phase, state.turn_number, state.turn_player_idx, state.active_idx = Phase.MAIN1, 3, 0, 0
    for player, lib, pool in ((state.players[0], lib0, pool0), (state.players[1], lib1, pool1)):
        player.library = [game.CARD_DEFS[n] for n in lib]
        player.mana_pool.update(pool or {})
    state.record_log = []
    state.record_event("stats")
    state.record_log.clear()
    return state


def rows(*names):
    """The fixed action table of a decklist holding one of each name (tokens included)."""
    return AB.build_fixed_action_table([(n, 1) for n in names], token_card_defs=AB.TOKEN_DEFS)


def act(state, table, label):
    """Take the row `label`, asserting it is legal (drl_env.legal_action_mask, as an agent sees it)."""
    labels = [row[0] for row in table]
    i = labels.index(label)
    assert drl_env.legal_action_mask(state, table)[i], f"{label!r} is not legal"
    table[i][2](state)


def pay(state):
    """Pay an open pay_cost from the pool."""
    while state.pending_resolution is not None and state.pending_resolution["kind"] == "pay_cost":
        execute_pool_spend(state, pool_spend_options(state)[0])


def pending(state):
    return state.pending_resolution and state.pending_resolution["kind"]


def strip(events):
    return [{k: v for k, v in e.items() if k not in ENVELOPE} for e in events]


def blind(expected, hidden):
    """`expected` as seen by a seat that may not see the cards of the events at `hidden`: a move's card, a look's
    cards."""
    out = [dict(e) for e in expected]
    for i in hidden:
        e = out[i]
        if e["kind"] == "move":
            e["card"] = None
        elif e["kind"] == "look":
            e["cards"] = [None] * len(e["cards"])
        else:
            raise AssertionError(f"event {i} ({e['kind']}) has no card to hide")
    return out


def check(state, expected, hide0=(), hide1=(), start=0):
    """Every event from `start` on, choices included: each public "may" decision made as something resolves is a
    choice event (owner, 2026-12-25), so a scenario lists them too."""
    log = state.record_log[start:]
    for e in log:
        assert set(ENVELOPE) <= set(e), e
    assert strip(log) == expected
    for seat, hidden in ((0, hide0), (1, hide1)):
        assert strip(R.seat_view(e, seat) for e in log) == blind(expected, hidden), f"seat {seat}'s view"


# The expected events, field for field as game.record's docstring lists them.
def move(card, owner, frm, to, reason=None, *, slot=None, from_pos=None, to_pos=None, reveal=False, tapped=None,
         **extra):
    return {"kind": "move", "card": card, "owner": owner, "slot": slot, "from_zone": frm, "to_zone": to,
            "from_pos": from_pos, "to_pos": to_pos, "reveal": reveal, "reason": reason, "tapped": tapped, **extra}


def enter(card, owner, frm, slot=1, tapped=False):
    """A battlefield entry: no reason (its from_zone says how)."""
    return move(card, owner, frm, "battlefield", slot=slot, tapped=tapped)


def cast(card, controller, frm="hand", targets=(), *, spell=None, copy=False, paid_with=()):
    return {"kind": "cast", "card": card, "spell": spell, "controller": controller, "from_zone": frm,
            "targets": list(targets), "copy": copy, "paid_with": list(paid_with)}


def ability(card, controller, triggered, targets=(), paid_with=(), *, slot=None):
    """slot: its source permanent's; None where it has none (an Undercity room, a "when you cast" or madness trigger,
    cycling)."""
    return {"kind": "ability", "card": card, "slot": slot, "controller": controller, "targets": list(targets),
            "triggered": triggered, "paid_with": list(paid_with)}


def resolve(card, controller, spell=True):
    return {"kind": "resolve", "card": card, "controller": controller, "spell": spell}


def ev(kind, **fields):
    return {"kind": kind, **fields}


def stats(perm, power=None, toughness=None, *, face=None, creature=True, keywords=(), counters=None, attached=None,
          goaded=None, skip_untap=False):
    return {"kind": "stats", "perm": perm, "face": face or perm[0], "creature": creature, "power": power,
            "toughness": toughness, "keywords": list(keywords), "counters": counters or {}, "attached": attached,
            "goaded": goaded, "skip_untap": skip_untap}


__all__ = ["act", "ability", "blind", "board", "cast", "check", "enter", "ev", "move", "pay", "pending",
           "resolve", "rows", "stats", "strip"]
