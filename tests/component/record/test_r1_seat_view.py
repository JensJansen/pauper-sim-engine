"""R1: game.record.seat_view, kind by kind, against the owner's rulings of who sees what (2026-12-24), written out
here independently of game.record's own constants:

- a move shows its card to a player iff it moves to or from a public zone (the battlefield, a graveyard, exile, the
  stack, or nowhere: a token made or gone), or is revealed, or the player is its owner; every other field (zones,
  owner, slot, library positions, reason, tapped) shows to both;
- a look shows its cards to the looker only (the other player sees how many);
- every other kind shows whole to both players."""
import itertools

import pytest

from game import record as R

PUBLIC = (None, "battlefield", "graveyard", "exile", "stack")
ZONES = PUBLIC + ("library", "hand")


def _move(from_zone, to_zone, reveal, owner):
    return {"kind": "move", "turn": 3, "phase": "main1", "tp": 0, "card": "Lightning Bolt", "owner": owner, "slot": None,
            "from_zone": from_zone, "to_zone": to_zone, "from_pos": 0 if from_zone == "library" else None,
            "to_pos": "bottom" if to_zone == "library" else None, "reveal": reveal, "reason": "effect", "tapped": None}


@pytest.mark.parametrize("from_zone,to_zone", list(itertools.product(ZONES, ZONES)))
def test_a_move_shows_its_card_by_zone_reveal_and_owner(from_zone, to_zone):
    for reveal, owner, seat in itertools.product((False, True), (0, 1), (0, 1)):
        event = _move(from_zone, to_zone, reveal, owner)
        before = dict(event)
        view = R.seat_view(event, seat)
        shown = from_zone in PUBLIC or to_zone in PUBLIC or reveal or owner == seat
        assert view == (event if shown else {**event, "card": None}), (from_zone, to_zone, reveal, owner, seat)
        assert event == before  # the stored event is never changed


def test_a_hidden_move_still_shows_its_count_and_library_positions():
    # Brainstorm's put-back, seen by the other player: which card is hidden, where it went is not.
    event = {**_move("hand", "library", False, 0), "to_pos": 1}
    assert R.seat_view(event, 1) == {**event, "card": None}
    assert R.seat_view(event, 0) == event


def test_a_look_shows_its_cards_to_the_looker_only():
    event = {"kind": "look", "turn": 2, "phase": "main1", "tp": 1, "owner": 1, "looker": 1,
             "cards": ["Forest", "Elvish Mystic", "Lead the Stampede"]}
    before = dict(event)
    assert R.seat_view(event, 1) == event
    assert R.seat_view(event, 0) == {**event, "cards": [None, None, None]}
    assert event == before


def test_a_look_at_the_other_players_library_shows_only_to_the_looker():
    event = {"kind": "look", "turn": 2, "phase": "main1", "tp": 0, "owner": 1, "looker": 0, "cards": ["Island"]}
    assert R.seat_view(event, 0) == event
    assert R.seat_view(event, 1) == {**event, "cards": [None]}


_ENVELOPE = {"turn": 4, "phase": "main1", "tp": 0}
PUBLIC_EVENTS = {
    "cast": {"card": "Lightning Bolt", "controller": 0, "from_zone": "hand", "targets": [("player", 1)], "copy": False,
             "spell": None, "paid_with": [("Mountain", 1, 0)]},
    "ability": {"card": "Quirion Ranger", "slot": 1, "controller": 0, "targets": [("perm", "Llanowar Elves", 1, 0)],
                "triggered": False, "paid_with": []},
    "resolve": {"card": "Lightning Bolt", "controller": 0, "spell": True},
    "countered": {"card": "Lightning Bolt", "controller": 0, "slot": 1},
    "fizzle": {"card": "Lightning Bolt", "controller": 0},
    "reveal": {"owner": 1, "cards": ["Counterspell", "Island"], "zone": "hand", "reason": "effect"},
    "shuffle": {"owner": 0},
    "choice": {"player": 1, "what": "copy", "value": True},
    "life": {"player": 1, "amount": -3, "total": 17, "reason": "damage"},
    "damage": {"source": "Lightning Bolt", "target": ("Kitchen Imp", 1, 1), "amount": 3},
    "attack": {"attacker": ("Guttersnipe", 1, 0), "tapped": True},
    "block": {"blocker": ("Kitchen Imp", 1, 1), "attacker": ("Guttersnipe", 1, 0)},
    "combat_damage": {"source": ("Guttersnipe", 1, 0), "target": ("player", 1), "amount": 2},
    "mana": {"source": ("Mountain", 1, 0), "produced": ["R"], "tapped": True},
    "tap": {"perm": ("Kitchen Imp", 1, 1), "tapped": True, "reason": "sleep_of_the_dead"},
    "stats": {"perm": ("Guttersnipe", 1, 0), "face": "Guttersnipe", "creature": True, "power": 3, "toughness": 3,
              "keywords": [], "counters": {"+1/+1": 1}, "attached": None, "goaded": None, "skip_untap": False},
    "initiative": {"player": 0},
    "room": {"player": 0, "room": "Secret Entrance"},
    "dungeon": {"player": 0},
    "turn": {"player": 0},
    "pass": {"player": 1},
    "phase": {},
}


@pytest.mark.parametrize("kind", sorted(PUBLIC_EVENTS))
def test_every_other_kind_shows_whole_to_both_players(kind):
    event = {"kind": kind, **_ENVELOPE, **PUBLIC_EVENTS[kind]}
    before = dict(event)
    for seat in (0, 1):
        assert R.seat_view(event, seat) == event
    assert event == before


def test_every_kind_has_a_ruling_here():
    # A new kind fails until this file says who sees it.
    assert set(R.KINDS) == set(PUBLIC_EVENTS) | {"move", "look"}
