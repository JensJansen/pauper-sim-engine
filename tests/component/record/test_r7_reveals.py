"""Per-card record scenarios, reveals and searches: the exact events, and what each seat sees of them (seat 0 acts).

A revealed card shows to both players (701.20a); a looked-at card to the looker only; a search shows only the card it
finds (owner, 2026-12-24); a card moved between hidden zones (library, hand) shows only to its owner unless revealed.
A search's "put it into your hand, then shuffle" is recorded in that order."""
import pytest

from game import resolution, scenario as S
from game.catalog.green_cards import execute_select_to_hand_option, select_to_hand_options
from game.effects.stack import resolve_top_of_stack
from game.effects.state_based import sacrifice_to_graveyard
from game.effects.triggers import promote_triggers_to_stack
from support.record_scenes import ability, act, board, cast, check, enter, ev, move, pay, resolve, rows


def test_winding_way_reveals_four_and_puts_the_chosen_type_into_the_hand():
    st = board(S.seat(hand=["Winding Way"]), lib0=["Llanowar Elves", "Forest", "Quirion Ranger", "Lightning Bolt",
                                                    "Island"], pool0={"G": 2})
    act(st, rows("Winding Way"), "Cast Winding Way")
    pay(st)
    resolve_top_of_stack(st)
    resolution.execute_choose_card_type(st, "creature")
    check(st, [
        cast("Winding Way", 0), resolve("Winding Way", 0),
        ev("choice", player=0, what="card_type", value="creature"),
        ev("reveal", owner=0, cards=["Llanowar Elves", "Forest", "Quirion Ranger", "Lightning Bolt"], zone="library",
           reason="effect"),
        move("Llanowar Elves", 0, "library", "hand", "effect", reveal=True),
        move("Forest", 0, "library", "graveyard", "effect"),
        move("Quirion Ranger", 0, "library", "hand", "effect", reveal=True),
        move("Lightning Bolt", 0, "library", "graveyard", "effect"),
        move("Winding Way", 0, "stack", "graveyard", "resolve"),
    ])


def test_lead_the_stampede_shows_its_caster_the_five_cards_and_the_opponent_what_is_revealed():
    """The five looked-at cards are in the caster's record (owner, 2026-12-25: "include them"); the opponent sees the
    "may reveal" decision, the creatures revealed into the hand and only the count and position of the rest put on the
    bottom. D-89 (unauthorized): the engine puts the creatures into the hand only once the bottom's order is chosen,
    and records all of it then, in the order of the card's text: the hand's moves, then the bottom's."""
    st = board(S.seat(hand=["Lead the Stampede"]), lib0=["Llanowar Elves", "Forest", "Quirion Ranger", "Lightning Bolt",
                                                          "Generous Ent", "Island"], pool0={"G": 3})
    act(st, rows("Lead the Stampede"), "Cast Lead the Stampede")
    pay(st)
    resolve_top_of_stack(st)
    for choice in ("keep", "bottom", "bottom", "bottom", "keep"):
        execute_select_to_hand_option(st, choice)
    for name in ("Forest", "Lightning Bolt", "Quirion Ranger"):  # the bottom's order, top first
        assert name in select_to_hand_options(st)
        execute_select_to_hand_option(st, name)
    check(st, [
        cast("Lead the Stampede", 0), resolve("Lead the Stampede", 0),
        ev("look", owner=0, looker=0, cards=["Llanowar Elves", "Forest", "Quirion Ranger", "Lightning Bolt",
                                             "Generous Ent"]),
        ev("choice", player=0, what="reveal", value=True),
        move("Llanowar Elves", 0, "library", "hand", "effect", reveal=True),
        move("Generous Ent", 0, "library", "hand", "effect", reveal=True),
        move("Forest", 0, "library", "library", "effect", to_pos="bottom"),
        move("Lightning Bolt", 0, "library", "library", "effect", to_pos="bottom"),
        move("Quirion Ranger", 0, "library", "library", "effect", to_pos="bottom"),
        move("Lead the Stampede", 0, "stack", "graveyard", "resolve"),
    ], hide1=(2, 6, 7, 8))
    assert [c.name for c in st.players[0].library] == ["Island", "Forest", "Lightning Bolt", "Quirion Ranger"]


@pytest.mark.parametrize("card, label, land, pool", [
    ("Lórien Revealed", "Cycle Lórien Revealed", "Island", {"U": 1}),
    ("Generous Ent", "Forestcycle Generous Ent", "Forest", {"G": 1}),
])
def test_typecycling_shows_the_land_found_and_nothing_of_the_library(card, label, land, pool):
    st = board(S.seat(hand=[card]), lib0=["Mountain", land, "Swamp"], pool0=pool)
    act(st, rows(card, land), label)
    pay(st)
    resolve_top_of_stack(st)
    resolution.execute_search_fetch_option(st, land)
    check(st, [
        move(card, 0, "hand", "graveyard", "discard"),
        ability(card, 0, False),
        resolve(card, 0, spell=False),
        move(land, 0, "library", "hand", "search", reveal=True),
        ev("shuffle", owner=0),
    ])


def test_roost_seek_finds_a_land_then_shuffles_itself_into_the_library():
    st = board(S.seat(hand=["Sagu Wildling"]), lib0=["Island", "Forest", "Mountain"], pool0={"G": 1})
    act(st, rows("Sagu Wildling", "Forest"), "Cast Sagu Wildling (omen)")
    pay(st)
    resolve_top_of_stack(st)
    resolution.execute_search_fetch_option(st, "Forest")
    check(st, [
        cast("Sagu Wildling", 0, spell="Roost Seek"), resolve("Sagu Wildling", 0),
        move("Forest", 0, "library", "hand", "search", reveal=True),
        ev("shuffle", owner=0),
        move("Sagu Wildling", 0, "stack", "library", "omen"),
        ev("shuffle", owner=0),
    ])


def test_mesmeric_fiend_reveals_the_opponents_hand_and_returns_the_card_when_it_leaves():
    """Its "target opponent" has one legal choice the engine never asks for, but it is recorded as chosen, in the
    enters trigger's targets (owner, 2026-12-25: D-83). Both triggers' source is the Fiend, slot 1."""
    st = board(S.seat(hand=["Mesmeric Fiend"]), S.seat(hand=["Lightning Bolt", "Mountain", "Counterspell"]),
               pool0={"B": 2})
    act(st, rows("Mesmeric Fiend"), "Cast Mesmeric Fiend")
    pay(st)
    resolve_top_of_stack(st)
    promote_triggers_to_stack(st)
    resolve_top_of_stack(st)
    bolt = next(c for c in resolution.choose_graveyard_card_options(st) if c.name == "Lightning Bolt")
    resolution.execute_choose_graveyard_card_option(st, bolt)
    sacrifice_to_graveyard(st, st.players[0].battlefield[0])
    promote_triggers_to_stack(st)
    resolve_top_of_stack(st)
    check(st, [
        cast("Mesmeric Fiend", 0), resolve("Mesmeric Fiend", 0), enter("Mesmeric Fiend", 0, "stack"),
        ability("Mesmeric Fiend", 0, True, [("player", 1)], slot=1), resolve("Mesmeric Fiend", 0, spell=False),
        ev("reveal", owner=1, cards=["Lightning Bolt", "Mountain", "Counterspell"], zone="hand", reason="effect"),
        move("Lightning Bolt", 1, "hand", "exile", "exile"),
        move("Mesmeric Fiend", 0, "battlefield", "graveyard", "sacrifice", slot=1),
        ability("Mesmeric Fiend", 0, True, slot=1), resolve("Mesmeric Fiend", 0, spell=False),
        move("Lightning Bolt", 1, "exile", "hand", "return"),
    ])


def test_land_grant_shows_the_forest_it_finds():
    st = board(S.seat(hand=["Land Grant", "Island"]), lib0=["Island", "Forest", "Mountain"], pool0={"G": 1, "C": 1})
    act(st, rows("Land Grant", "Forest", "Island"), "Cast Land Grant")
    pay(st)
    resolve_top_of_stack(st)
    resolution.execute_search_fetch_option(st, "Forest")
    check(st, [
        cast("Land Grant", 0), resolve("Land Grant", 0),
        move("Forest", 0, "library", "hand", "search", reveal=True),
        ev("shuffle", owner=0),
        move("Land Grant", 0, "stack", "graveyard", "resolve"),
    ])


def test_land_grants_alternative_cost_reveals_the_rest_of_the_hand_to_both_players():
    """D-50's two reveals: the hand, revealed to pay the cost (601.2h, before the spell becomes cast: 601.2i; Land
    Grant itself is on the stack by then, 601.2a), and the Forest found."""
    st = board(S.seat(hand=["Land Grant", "Lightning Bolt", "Counterspell"]), lib0=["Island", "Forest", "Mountain"])
    act(st, rows("Land Grant", "Forest", "Lightning Bolt", "Counterspell"), "Cast Land Grant (free)")
    resolve_top_of_stack(st)
    resolution.execute_search_fetch_option(st, "Forest")
    check(st, [
        ev("reveal", owner=0, cards=["Lightning Bolt", "Counterspell"], zone="hand", reason="cost"),
        cast("Land Grant", 0), resolve("Land Grant", 0),
        move("Forest", 0, "library", "hand", "search", reveal=True),
        ev("shuffle", owner=0),
        move("Land Grant", 0, "stack", "graveyard", "resolve"),
    ])
