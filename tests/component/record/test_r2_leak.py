"""R2: no seat's view of the record names a card that seat couldn't have seen. Over the record corpus (conftest:
seeded random legal play, every ordered pair of the coverage decks and of the 11 real decks, mirrors included), each
event is checked as it is stored, against the live game, for both seats, by support.record_check.leak_problems --
code written from the owner's rulings, independent of game.record.seat_view's. Every field of every event in the
seat's view is scanned, in any nesting, for card and token names. Each name must come from:

- a move: one to or from a public zone (a battlefield, a graveyard, exile, the stack, or nowhere: a token made or
  gone), a revealed one, or one of the seat's own cards moved to or from its hand (its zones, owner and reveal flag
  as recorded: R3's rebuild checks the zones and owners); one of its own cards moved within its library only once
  the seat looked at it or saw it revealed during the current action, so the record never tells a player the order
  of its own library either;
- a look: only the looker's view names its cards;
- a reveal: shown to all;
- any other kind: a card shown in a public zone (or the command zone: the Undercity, The Initiative) during the
  current action, i.e. just before or just after some event stored since the last decision with nothing in flight (no
  cast, activation, mana ability, payment or resolution under way: support.record_check.skip_reason). A spell's or
  ability's source and targets were public as they were chosen, though a target may have left since (a creature
  sacrificed to pay for the spell targeting it)."""
from support import pool as P
from support import record_check as RC
from game import record as R

NAMES = RC.card_names()


def test_no_seat_sees_a_card_it_could_not_have_seen(record_corpus):
    c = record_corpus
    assert not c.leaks, f"leaks by kind {dict(c.leaks)}: {c.leak_samples}"


def _move(**fields):
    return {"kind": "move", "card": "Counterspell", "owner": 1, "slot": None, "from_zone": "library",
            "to_zone": "hand", "from_pos": 0, "to_pos": None, "reveal": False, "reason": "draw", "tapped": None,
            **fields}


def test_the_check_flags_each_kind_of_leak():
    seen = {"Island", "Lightning Bolt"}
    assert RC.leak_problems(_move(), 0, seen, NAMES)                       # the opponent's draw, named
    assert not RC.leak_problems(_move(), 1, seen, NAMES)                   # the drawer's own
    assert not RC.leak_problems(_move(card=None), 0, seen, NAMES)          # the opponent's draw, hidden
    assert not RC.leak_problems(_move(reveal=True), 0, seen, NAMES)        # a search's revealed find
    assert not RC.leak_problems(_move(to_zone="graveyard"), 0, seen, NAMES)  # a mill
    shuffled = _move(to_zone="library", to_pos=3, reason="shuffle")       # its own library's order, unlooked
    assert RC.leak_problems(shuffled, 1, seen, NAMES)
    assert RC.leak_problems(shuffled, 1, seen | {"Counterspell"}, NAMES)     # public elsewhere is no look
    assert not RC.leak_problems(shuffled, 1, seen, NAMES, {"Counterspell"})  # a scry of a card it looked at
    assert not RC.leak_problems(_move(from_zone="hand", to_zone="library"), 1, seen, NAMES)  # put back from its hand
    look = {"kind": "look", "owner": 1, "looker": 1, "cards": ["Counterspell"]}
    assert RC.leak_problems(look, 0, seen, NAMES) and not RC.leak_problems(look, 1, seen, NAMES)
    assert not RC.leak_problems({**look, "cards": [None]}, 0, seen, NAMES)
    assert not RC.leak_problems({"kind": "reveal", "owner": 1, "cards": ["Counterspell"], "zone": "hand",
                                 "reason": "effect"}, 0, seen, NAMES)
    ability = {"kind": "ability", "card": "Lightning Bolt", "controller": 1, "triggered": True,
               "targets": [("card", "Counterspell", 1, "graveyard")]}
    assert RC.leak_problems(ability, 0, seen, NAMES) == [
        "seat 0 sees 'Counterspell' in ability.targets, in no public zone this action"]
    assert not RC.leak_problems(ability, 0, seen | {"Counterspell"}, NAMES)
    assert RC.leak_problems({"kind": "choice", "player": 1, "what": "card", "value": "Counterspell"}, 0, seen, NAMES)
    assert not RC.leak_problems({"kind": "choice", "player": 1, "what": "Counterspell", "value": 1}, 0, seen, NAMES)


def test_the_corpus_check_notices_a_seat_view_that_shows_everything(monkeypatch):
    monkeypatch.setattr(R, "seat_view", lambda ev, seat: ev)
    c = RC.Checker().play(P.build_pool(), [("coverage_1", "coverage_2"), ("coverage_3", "coverage_4")])
    assert c.leaks["move"] > 10 and c.leaks["look"] > 0, dict(c.leaks)


def test_the_corpus_check_notices_a_record_that_tells_a_player_its_own_library_order(monkeypatch):
    """Planted: after every shuffle the record lists the library's new order, card by card, as moves within it. Each
    is its owner's own card, so only the looked-at rule can catch it; seat_view, untouched, shows the owner every one."""
    real = R.append

    def append(state, kind, fields):
        real(state, kind, fields)
        if kind == "shuffle":
            real(state, "move", {"cards": list(state.players[fields["owner"]].library), "owner": fields["owner"],
                                 "from_zone": "library", "to_zone": "library", "to_pos": 0, "reason": "shuffle"})

    monkeypatch.setattr(R, "append", append)
    c = RC.Checker().play(P.build_pool(), [("coverage_1", "coverage_2"), ("coverage_3", "coverage_4")])
    assert c.events["shuffle"] > 0 and c.leaks["move"] > 10, (dict(c.events), dict(c.leaks))
    assert all("never looked at" in msg for _game, msg in c.leak_samples), c.leak_samples
