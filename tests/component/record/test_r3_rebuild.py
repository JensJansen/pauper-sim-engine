"""R3: the record is complete. Each seat, from its own view of the record alone (game.record.seat_view) and what both
players know before the game begins (each library's size, the starting life total), rebuilds:

  battlefield          both players' permanents, as (name it entered with, slot)
  tapped               which of them are tapped (support.record_check.Rebuild.apply: entering tapped, tap events,
                       mana events (mana made with no payment open, or none of it spent by one), attacks, paid_with
                       but for a payer whose mana ability doesn't tap it (record_check.PAYS_UNTAPPED: Wall of Roots,
                       Barrels of Blasting Jelly), and each turn's untap step; Sleep of the Dead's creature, which
                       doesn't untap, is tapped again by a tap event, reason skip_next_untap)
  graveyard, exile     both players' cards, by name (impulse's cards are in exile, face up)
  stack                every spell and ability on it, as (name, controller), in order
  hand                 its own hand, by name
  opponent_hand_count  how many cards the opponent holds
  library_count        both libraries' sizes
  life                 both life totals

and at every decision with nothing in flight (no cast, activation, mana ability or payment under way, no resolution
under way: support.record_check.skip_reason) the rebuild equals the true state, over the record corpus (conftest:
every ordered pair of the coverage decks and of the 11 real decks, mirrors included). No pending kind is skipped by
name: every pending decision that holds cards outside the zones (a look, a scry, a search, cards picked to put back)
waits inside a resolution or a cast, which these conditions already skip; test_the_corpus_compares_enough lists what
is compared."""
import pytest

from support import pool as P
from support import record_check as RC
from game import record as R


@pytest.mark.parametrize("component", RC.COMPONENTS)
def test_each_seat_rebuilds_the_game_from_its_own_view(record_corpus, component):
    c = record_corpus
    assert c.mismatches[component] == 0, (f"{component}: {c.mismatches[component]} decisions rebuilt wrong; first: "
                                          f"{c.mismatch_samples[component][:2]}")


def test_no_event_takes_from_a_zone_what_the_seat_never_saw_put_there(record_corpus):
    c = record_corpus
    assert not c.impossible, f"{dict(c.impossible)}: {c.impossible_samples[:3]}"


def test_every_game_plays_to_its_end_with_the_record_on(record_corpus):
    assert not record_corpus.errors, record_corpus.errors[:5]


def test_the_corpus_compares_enough(record_corpus):
    c = record_corpus
    assert c.games >= 249 and c.compared > 50_000, (c.games, c.compared)
    for kind in ("move", "cast", "ability", "resolve", "countered", "fizzle", "look", "reveal", "shuffle", "choice",
                 "tap", "turn", "pass", "phase", "life", "stats"):
        assert c.events[kind] > 0, f"no {kind} event in the corpus: {dict(c.events)}"
    # Compared with a pending decision open: the ones outside every resolution and cast.
    assert {"declare_blockers", "discard", "order_triggers"} <= set(c.pending_compared), dict(c.pending_compared)


def test_the_rebuild_notices_a_record_that_hides_public_cards(monkeypatch):
    # The check's own test: a seat_view that hides every card put into a graveyard must make the rebuild diverge.
    real = R.seat_view
    monkeypatch.setattr(R, "seat_view", lambda ev, seat: {**ev, "card": None}
                        if ev["kind"] == "move" and ev["to_zone"] == "graveyard" else real(ev, seat))
    c = RC.Checker().play(P.build_pool(), [("coverage_1", "coverage_2"), ("coverage_3", "coverage_4")])
    assert c.mismatches["graveyard"] > 0 and c.compared > 100, (dict(c.mismatches), c.compared)


def test_the_rebuild_notices_a_record_without_payments(monkeypatch):
    # The check's own test: without paid_with, the lands tapped to pay for spells must show as untapped.
    real = R.seat_view
    monkeypatch.setattr(R, "seat_view", lambda ev, seat: {**real(ev, seat), "paid_with": []}
                        if "paid_with" in ev else real(ev, seat))
    c = RC.Checker().play(P.build_pool(), [("coverage_1", "coverage_2"), ("coverage_3", "coverage_4")])
    assert c.mismatches["tapped"] > 0, dict(c.mismatches)
