"""Per-card record scenarios, permanents: the exact events, and what each seat sees of them (seat 0 acts).

A permanent is (name, slot, owner), named by the face it entered with (a transformed DFC keeps its front face's name;
its stats event shows the face it has). A token made comes from nowhere (from_zone None) and one that leaves the
battlefield ceases to exist (to_zone None). A player target is in the ability's targets, whether chosen in its own
step (Bojuka Bog) or the only legal one (Jagged Barrens' and Lotleth Giant's "target opponent"; owner, 2026-12-25). An
ability's slot is its source permanent's."""
import random

import game
from game import resolution, scenario as S
from game.effects.stack import resolve_top_of_stack
from game.effects.state_based import check_state_based_actions
from game.effects.tokens import FOOD_TOKEN_CARD_DEF, create_token
from game.effects.triggers import promote_triggers_to_stack
from game.resolution import (begin_mulligan, bottom_options, execute_bottom_option, execute_may_reveal,
                             execute_mulligan_keep, execute_mulligan_take, take_mulligan)
from game.turn import upkeep_step
from support.record_scenes import ability, act, board, cast, check, enter, ev, move, pay, resolve, rows, stats


def test_masked_vandal_targets_as_its_trigger_goes_on_the_stack_and_exiles_on_resolution():
    st = board(S.seat(hand=["Masked Vandal"], gy=["Llanowar Elves"]), S.seat(bf=["Chromatic Star"]), pool0={"G": 2})
    act(st, rows("Masked Vandal"), "Cast Masked Vandal")
    pay(st)
    resolve_top_of_stack(st)
    promote_triggers_to_stack(st)
    resolution.execute_choose_opponent_permanent_option(st, "Chromatic Star", 1)
    resolve_top_of_stack(st)
    resolution.execute_choose_graveyard_card_option(st, resolution.choose_graveyard_card_options(st)[0])
    check(st, [
        cast("Masked Vandal", 0), resolve("Masked Vandal", 0), enter("Masked Vandal", 0, "stack"),
        ability("Masked Vandal", 0, True, [("perm", "Chromatic Star", 1, 1)], slot=1),
        resolve("Masked Vandal", 0, spell=False),
        ev("choice", player=0, what="exile", value=True),
        move("Llanowar Elves", 0, "graveyard", "exile", "exile"),
        move("Chromatic Star", 1, "battlefield", "exile", "exile", slot=1),
    ])


def test_bojuka_bog_enters_tapped_and_exiles_its_target_players_graveyard():
    st = board(S.seat(hand=["Bojuka Bog"], gy=["Island"]), S.seat(gy=["Lightning Bolt", "Mountain"]))
    act(st, rows("Bojuka Bog"), "Play land: Bojuka Bog")
    promote_triggers_to_stack(st)
    resolution.execute_choose_target_player_option(st, 1)
    resolve_top_of_stack(st)
    check(st, [
        enter("Bojuka Bog", 0, "hand", tapped=True),
        ability("Bojuka Bog", 0, True, [("player", 1)], slot=1), resolve("Bojuka Bog", 0, spell=False),
        move("Lightning Bolt", 1, "graveyard", "exile", "exile"),
        move("Mountain", 1, "graveyard", "exile", "exile"),
    ])


def test_jagged_barrens_and_lotleth_giant_target_the_opponent_as_their_triggers_go_on_the_stack():
    """A "target opponent" with one legal choice, which the engine never asks for, is recorded all the same (owner,
    2026-12-25: D-83)."""
    st = board(S.seat(hand=["Jagged Barrens", "Lotleth Giant"], gy=["Llanowar Elves", "Kitchen Imp", "Island"]),
               pool0={"B": 1, "C": 6})
    table = rows("Jagged Barrens", "Lotleth Giant")
    act(st, table, "Play land: Jagged Barrens")
    promote_triggers_to_stack(st)
    resolve_top_of_stack(st)
    act(st, table, "Cast Lotleth Giant")
    pay(st)
    resolve_top_of_stack(st)
    promote_triggers_to_stack(st)
    resolve_top_of_stack(st)
    check(st, [
        enter("Jagged Barrens", 0, "hand", tapped=True),
        ability("Jagged Barrens", 0, True, [("player", 1)], slot=1), resolve("Jagged Barrens", 0, spell=False),
        ev("life", player=1, amount=-1, total=19, reason="damage"),
        cast("Lotleth Giant", 0), resolve("Lotleth Giant", 0), enter("Lotleth Giant", 0, "stack"),
        ability("Lotleth Giant", 0, True, [("player", 1)], slot=1), resolve("Lotleth Giant", 0, spell=False),
        ev("life", player=1, amount=-2, total=17, reason="damage"),  # two creature cards in the graveyard
    ])


def test_rakdos_carnarium_enters_tapped_and_returns_a_land():
    st = board(S.seat(hand=["Rakdos Carnarium"], bf=["Swamp"]))
    act(st, rows("Rakdos Carnarium", "Swamp"), "Play land: Rakdos Carnarium")
    promote_triggers_to_stack(st)
    resolve_top_of_stack(st)
    resolution.execute_choose_permanent_option(st, "Swamp", 1)
    check(st, [
        enter("Rakdos Carnarium", 0, "hand", tapped=True),
        ability("Rakdos Carnarium", 0, True, slot=1), resolve("Rakdos Carnarium", 0, spell=False),
        move("Swamp", 0, "battlefield", "hand", "bounce", slot=1),
    ])


def test_quirion_ranger_returns_a_forest_as_its_cost_and_untaps_a_creature():
    """The returned Forest paid the ability's cost, so it is in its paid_with, as a sacrificed permanent is, and keeps
    its move (reason cost)."""
    st = board(S.seat(bf=["Quirion Ranger", "Forest", ("Llanowar Elves", {"tapped": True})]))
    act(st, rows("Quirion Ranger", "Forest", "Llanowar Elves"), "Activate Quirion Ranger (untap)")
    resolution.execute_choose_any_target_creature(st, 0, "Llanowar Elves", 1)
    resolution.execute_choose_permanent_option(st, "Forest", 1)
    resolve_top_of_stack(st)
    check(st, [
        move("Forest", 0, "battlefield", "hand", "cost", slot=1),
        ability("Quirion Ranger", 0, False, [("perm", "Llanowar Elves", 1, 0)], slot=1, paid_with=[("Forest", 1, 0)]),
        resolve("Quirion Ranger", 0, spell=False),
        ev("tap", perm=("Llanowar Elves", 1, 0), tapped=False, reason="quirion_ranger"),
    ])


def test_a_mulligan_shows_its_player_the_cards_and_the_opponent_only_their_counts_and_places():
    """103.5: the player decides to mulligan, shuffles the hand into the library, draws seven, and on keeping puts
    one card on the bottom."""
    st = game.new_multiplayer_game_state([[("Island", 20)], [("Forest", 20)]], 0, random.Random(5), record_log=[])
    begin_mulligan(st, on_complete=lambda s: None)
    execute_mulligan_take(st)
    take_mulligan(st)
    begin_mulligan(st, on_complete=lambda s: None)
    execute_mulligan_keep(st)
    execute_bottom_option(st, bottom_options(st)[0])
    expected = (
        [move("Island", 0, "library", "hand", "draw", from_pos=i) for i in range(7)]
        + [move("Forest", 1, "library", "hand", "draw", from_pos=i) for i in range(7)]
        + [ev("choice", player=0, what="mulligan", value=1)]
        + [move("Island", 0, "hand", "library", "mulligan")] * 7 + [ev("shuffle", owner=0)]
        + [move("Island", 0, "library", "hand", "draw", from_pos=i) for i in range(7)]
        + [move("Island", 0, "hand", "library", "mulligan", to_pos="bottom")]
    )
    seat0_cards = [i for i, e in enumerate(expected) if e["kind"] == "move" and e["owner"] == 0]
    check(st, expected, hide0=range(7, 14), hide1=seat0_cards)


def test_a_token_comes_from_nowhere_and_ceases_to_exist_when_sacrificed():
    st = board(pool0={"C": 2})
    create_token(st, FOOD_TOKEN_CARD_DEF)
    act(st, rows("Island"), "Activate Food (sac)")
    pay(st)
    resolve_top_of_stack(st)
    check(st, [
        enter("Food", 0, None),
        move("Food", 0, "battlefield", None, "sacrifice", slot=1),
        ability("Food", 0, False, paid_with=[("Food", 1, 0)], slot=1), resolve("Food", 0, spell=False),
        ev("life", player=0, amount=3, total=23, reason="gain"),
    ])


def test_a_transformed_delver_keeps_its_front_name():
    st = board(S.seat(bf=["Delver of Secrets"]), lib0=["Lightning Bolt", "Island"])
    upkeep_step(st)
    promote_triggers_to_stack(st)
    resolve_top_of_stack(st)
    execute_may_reveal(st, True)
    check_state_based_actions(st)
    st.players[0].battlefield[0].damage_marked = 2
    check_state_based_actions(st)
    check(st, [
        ability("Delver of Secrets", 0, True, slot=1), resolve("Delver of Secrets", 0, spell=False),
        ev("look", owner=0, looker=0, cards=["Lightning Bolt"]),
        ev("choice", player=0, what="reveal", value=True),
        ev("reveal", owner=0, cards=["Lightning Bolt"], zone="library", reason="effect"),
        stats(("Delver of Secrets", 1, 0), 3, 2, face="Insectile Aberration", keywords=["flying"]),
        move("Delver of Secrets", 0, "battlefield", "graveyard", "sba", slot=1),
    ], hide1=(2,))
