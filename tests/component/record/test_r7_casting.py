"""Per-card record scenarios, casting: the exact events, and what each seat sees of them (seat 0 acts).

Each cast is recorded as it becomes cast (601.2i), its costs before it; a spell whose every target is gone doesn't
resolve (608.2b) and goes to its graveyard for that reason."""
import pytest

from game import resolution, scenario as S
from game.effects import undercity as U
from game.effects.stack import resolve_top_of_stack
from game.effects.state_based import sacrifice_to_graveyard
from game.effects.triggers import promote_triggers_to_stack
from support.record_scenes import ability, act, board, cast, check, enter, ev, move, pay, resolve, rows


@pytest.mark.parametrize("decision", ["Cast (madness)", "Decline (madness)"])
def test_madness_exiles_the_discarded_card_face_up_then_casts_or_bins_it(decision):
    st = board(S.seat(hand=["Faithless Looting", "Fiery Temper", "Island"]), lib0=["Mountain", "Swamp", "Forest"],
               pool0={"R": 2})
    table = rows("Faithless Looting", "Fiery Temper", "Island")
    act(st, table, "Cast Faithless Looting")
    pay(st)
    resolve_top_of_stack(st)
    resolution.execute_discard_option(st, "Fiery Temper")
    resolution.execute_discard_option(st, "Island")
    promote_triggers_to_stack(st)
    resolve_top_of_stack(st)
    act(st, table, decision)
    expected = [
        cast("Faithless Looting", 0), resolve("Faithless Looting", 0),
        move("Mountain", 0, "library", "hand", "draw", from_pos=0),
        move("Swamp", 0, "library", "hand", "draw", from_pos=1),
        move("Fiery Temper", 0, "hand", "exile", "discard"),
        move("Island", 0, "hand", "graveyard", "discard"),
        move("Faithless Looting", 0, "stack", "graveyard", "resolve"),
        ability("Fiery Temper", 0, True), resolve("Fiery Temper", 0, spell=False),
        ev("choice", player=0, what="cast", value=decision == "Cast (madness)"),
    ]
    if decision == "Cast (madness)":
        resolution.execute_choose_any_target_player(st, 1)
        pay(st)
        resolve_top_of_stack(st)
        expected += [
            cast("Fiery Temper", 0, "exile", [("player", 1)]), resolve("Fiery Temper", 0),
            ev("life", player=1, amount=-3, total=17, reason="damage"),
            move("Fiery Temper", 0, "stack", "graveyard", "resolve"),
        ]
    else:
        expected += [move("Fiery Temper", 0, "exile", "graveyard", "madness")]
    check(st, expected, hide1=(2, 3))


def test_a_plotted_card_is_exiled_in_the_open_and_cast_from_exile_on_a_later_turn():
    st = board(S.seat(hand=["Highway Robbery", "Island"]), lib0=["Mountain", "Swamp", "Forest"],
               pool0={"R": 1, "C": 1})
    table = rows("Highway Robbery", "Island")
    act(st, table, "Plot Highway Robbery")
    pay(st)
    st.turn_number += 2
    act(st, table, "Cast Highway Robbery (plotted)")
    pay(st)
    resolve_top_of_stack(st)
    resolution.execute_discard_or_sacrifice_discard(st, "Island")
    check(st, [
        move("Highway Robbery", 0, "hand", "exile", "plot", paid_with=[]),
        cast("Highway Robbery", 0, "exile"), resolve("Highway Robbery", 0),
        ev("choice", player=0, what="discard_or_sacrifice", value=True),
        move("Island", 0, "hand", "graveyard", "discard"),
        move("Mountain", 0, "library", "hand", "draw", from_pos=0),
        move("Swamp", 0, "library", "hand", "draw", from_pos=1),
        move("Highway Robbery", 0, "stack", "graveyard", "resolve"),
    ], hide1=(5, 6))


def test_flashback_casts_from_the_graveyard_and_exiles_the_card():
    st = board(S.seat(hand=["Island", "Forest"], gy=["Faithless Looting"]), lib0=["Mountain", "Swamp"], pool0={"R": 3})
    act(st, rows("Faithless Looting", "Island", "Forest"), "Flashback Faithless Looting")
    pay(st)
    resolve_top_of_stack(st)
    resolution.execute_discard_option(st, "Island")
    resolution.execute_discard_option(st, "Forest")
    check(st, [
        cast("Faithless Looting", 0, "graveyard"), resolve("Faithless Looting", 0),
        move("Mountain", 0, "library", "hand", "draw", from_pos=0),
        move("Swamp", 0, "library", "hand", "draw", from_pos=1),
        move("Island", 0, "hand", "graveyard", "discard"),
        move("Forest", 0, "hand", "graveyard", "discard"),
        move("Faithless Looting", 0, "stack", "exile", "flashback"),
    ], hide1=(2, 3))


def test_an_impulse_exiles_two_in_the_open_then_a_land_and_a_spell_are_played_from_exile():
    st = board(S.seat(hand=["Reckless Impulse"]), lib0=["Mountain", "Lightning Bolt", "Island"], pool0={"R": 3})
    table = rows("Reckless Impulse", "Mountain", "Lightning Bolt")
    act(st, table, "Cast Reckless Impulse")
    pay(st)
    resolve_top_of_stack(st)
    act(st, table, "Play from exile: Mountain")
    act(st, table, "Play from exile: Lightning Bolt")
    resolution.execute_choose_any_target_player(st, 1)
    pay(st)
    resolve_top_of_stack(st)
    check(st, [
        cast("Reckless Impulse", 0), resolve("Reckless Impulse", 0),
        move("Mountain", 0, "library", "exile", "impulse", from_pos=0),
        move("Lightning Bolt", 0, "library", "exile", "impulse", from_pos=1),
        move("Reckless Impulse", 0, "stack", "graveyard", "resolve"),
        enter("Mountain", 0, "exile"),
        cast("Lightning Bolt", 0, "exile", [("player", 1)]), resolve("Lightning Bolt", 0),
        ev("life", player=1, amount=-3, total=17, reason="damage"),
        move("Lightning Bolt", 0, "stack", "graveyard", "resolve"),
    ])


def test_chain_lightnings_copy_is_cast_by_the_player_who_paid():
    """The copy is made while the original resolves, so it is on the stack before the original reaches the
    graveyard (608.2n)."""
    st = board(S.seat(hand=["Chain Lightning"]), pool0={"R": 1}, pool1={"R": 2})
    act(st, rows("Chain Lightning"), "Cast Chain Lightning")
    resolution.execute_choose_any_target_player(st, 1)
    pay(st)
    resolve_top_of_stack(st)
    resolution.pay_unless_pay(st)
    pay(st)
    resolution.execute_may_copy(st, True)
    resolution.execute_choose_any_target_player(st, 0)
    resolve_top_of_stack(st)
    resolution.pay_unless_decline(st)
    check(st, [
        cast("Chain Lightning", 0, targets=[("player", 1)]), resolve("Chain Lightning", 0),
        ev("life", player=1, amount=-3, total=17, reason="damage"),
        ev("choice", player=1, what="pay", value=True, paid_with=[]),
        ev("choice", player=1, what="copy", value=True),
        cast("Chain Lightning", 1, None, [("player", 0)], copy=True),
        move("Chain Lightning", 0, "stack", "graveyard", "resolve"),
        resolve("Chain Lightning", 1),
        ev("life", player=0, amount=-3, total=17, reason="damage"),
        ev("choice", player=0, what="pay", value=False, paid_with=[]),
    ])


@pytest.mark.parametrize("slot", [1, 2])
def test_the_record_says_which_of_two_identical_spells_is_countered(slot):
    """The second Brainstorm is cast above the first: slot 1 is the lower one, 2 the upper."""
    st = board(S.seat(hand=["Brainstorm", "Brainstorm"]), S.seat(hand=["Counterspell"]), pool0={"U": 2}, pool1={"U": 2})
    table = rows("Brainstorm", "Counterspell")
    for _ in range(2):
        act(st, table, "Cast Brainstorm")
        pay(st)
    start = len(st.record_log)
    st.active_idx = 1
    act(st, table, "Cast Counterspell")
    resolution.execute_choose_stack_target_option(st, st.stack[slot - 1])
    pay(st)
    resolve_top_of_stack(st)
    check(st, [
        cast("Counterspell", 1, targets=[("stack", "Brainstorm", 0, slot)]), resolve("Counterspell", 1),
        ev("countered", card="Brainstorm", controller=0, slot=slot),
        move("Brainstorm", 0, "stack", "graveyard", "countered"),
        move("Counterspell", 1, "stack", "graveyard", "resolve"),
    ], start=start)


def test_counterspell_counters_a_spell_it_targets_on_the_stack():
    st = board(S.seat(hand=["Lightning Bolt"]), S.seat(hand=["Counterspell"]), pool0={"R": 1}, pool1={"U": 2})
    table = rows("Lightning Bolt", "Counterspell")
    act(st, table, "Cast Lightning Bolt")
    resolution.execute_choose_any_target_player(st, 1)
    pay(st)
    st.active_idx = 1
    act(st, table, "Cast Counterspell")
    resolution.execute_choose_stack_target_option(st, resolution.choose_stack_target_options(st)[0])
    pay(st)
    resolve_top_of_stack(st)
    check(st, [
        cast("Lightning Bolt", 0, targets=[("player", 1)]),
        cast("Counterspell", 1, targets=[("stack", "Lightning Bolt", 0, 1)]), resolve("Counterspell", 1),
        ev("countered", card="Lightning Bolt", controller=0, slot=1),
        move("Lightning Bolt", 0, "stack", "graveyard", "countered"),
        move("Counterspell", 1, "stack", "graveyard", "resolve"),
    ])


def test_a_spell_whose_target_is_gone_fizzles():
    st = board(S.seat(hand=["Lightning Bolt"]), S.seat(bf=["Kitchen Imp"]), pool0={"R": 1})
    act(st, rows("Lightning Bolt"), "Cast Lightning Bolt")
    resolution.execute_choose_any_target_creature(st, 1, "Kitchen Imp", 1)
    pay(st)
    st.active_idx = 1
    sacrifice_to_graveyard(st, st.players[1].battlefield[0])
    st.active_idx = 0
    resolve_top_of_stack(st)
    check(st, [
        cast("Lightning Bolt", 0, targets=[("perm", "Kitchen Imp", 1, 1)]),
        move("Kitchen Imp", 1, "battlefield", "graveyard", "sacrifice", slot=1),
        resolve("Lightning Bolt", 0), ev("fizzle", card="Lightning Bolt", controller=0),
        move("Lightning Bolt", 0, "stack", "graveyard", "fizzle"),
    ])


def test_an_undercity_room_whose_target_is_gone_fizzles():
    st = board(S.seat(bf=["Kitchen Imp"]))
    st.players[0].dungeon_room = "Secret Entrance"
    U.venture(st, 0)
    U.execute_choose_room_option(st, "Forge")
    promote_triggers_to_stack(st)
    resolution.execute_choose_any_target_creature(st, 0, "Kitchen Imp", 1)
    sacrifice_to_graveyard(st, st.players[0].battlefield[0])
    resolve_top_of_stack(st)
    check(st, [
        ev("room", player=0, room="Forge"),
        ability("Undercity", 0, True, [("perm", "Kitchen Imp", 1, 0)]),
        move("Kitchen Imp", 0, "battlefield", "graveyard", "sacrifice", slot=1),
        resolve("Undercity", 0, spell=False), ev("fizzle", card="Undercity", controller=0),
    ])
