"""Per-card record scenarios, library moves: the exact events, and what each seat sees of them (seat 0 acts).

A library move's count and position are public, its card's identity hidden unless revealed (owner, 2026-12-24); cards
put into a library in a random order (cascade) are recorded in name order. A player target chosen in its own step
(Thought Scour, Deep Analysis) is in the cast's targets (owner, 2026-12-25)."""
import game
from game import resolution, scenario as S
from game.cards import EffectId
from game.effects import undercity as U
from game.effects.stack import resolve_top_of_stack
from game.effects.state_based import check_state_based_actions
from game.effects.triggers import promote_triggers_to_stack
from support.record_scenes import ability, act, board, cast, check, enter, ev, move, pay, resolve, rows, stats


def test_brainstorm_shows_the_opponent_three_draws_and_two_cards_put_on_top():
    st = board(S.seat(hand=["Brainstorm", "Island"]), lib0=["Forest", "Counterspell", "Mountain", "Ponder"],
               pool0={"U": 1})
    act(st, rows("Brainstorm", "Island"), "Cast Brainstorm")
    pay(st)
    resolve_top_of_stack(st)
    resolution.execute_put_on_top_option(st, "Island")
    resolution.execute_put_on_top_option(st, "Counterspell")
    check(st, [
        cast("Brainstorm", 0), resolve("Brainstorm", 0),
        move("Forest", 0, "library", "hand", "draw", from_pos=0),
        move("Counterspell", 0, "library", "hand", "draw", from_pos=1),
        move("Mountain", 0, "library", "hand", "draw", from_pos=2),
        move("Island", 0, "hand", "library", "put_on_top", to_pos=0),
        move("Counterspell", 0, "hand", "library", "put_on_top", to_pos=1),
        move("Brainstorm", 0, "stack", "graveyard", "resolve"),
    ], hide1=(2, 3, 4, 5, 6))
    assert [c.name for c in st.players[0].library] == ["Island", "Counterspell", "Ponder"]


def test_lost_wells_scry_shows_its_player_the_cards_and_the_opponent_their_places():
    st = board(lib0=["Forest", "Island", "Mountain", "Swamp"])
    st.players[0].dungeon_room = "Secret Entrance"
    U.venture(st, 0)
    U.execute_choose_room_option(st, "Lost Well")
    promote_triggers_to_stack(st)
    resolve_top_of_stack(st)
    resolution.execute_scry_surveil_option(st, "keep")
    resolution.execute_scry_surveil_option(st, "dispose")
    check(st, [
        ev("room", player=0, room="Lost Well"),
        ability("Undercity", 0, True), resolve("Undercity", 0, spell=False),
        ev("look", owner=0, looker=0, cards=["Forest", "Island"]),
        move("Forest", 0, "library", "library", "scry", to_pos=0),
        move("Island", 0, "library", "library", "scry", to_pos="bottom"),
    ], hide1=(3, 4, 5))


def test_the_throne_of_the_dead_three_reveals_ten_puts_a_creature_onto_the_battlefield_then_shuffles():
    lib = ["Forest", "Llanowar Elves", "Island", "Quirion Ranger", "Mountain", "Swamp", "Plains", "Forest", "Island",
           "Mountain", "Lightning Bolt"]
    st = board(lib0=lib)
    st.players[0].dungeon_room = "Catacombs"
    U.venture(st, 0)
    promote_triggers_to_stack(st)
    resolve_top_of_stack(st)
    U.execute_throne_reveal_option(st, "Quirion Ranger")
    check_state_based_actions(st)
    check(st, [
        ev("room", player=0, room="Throne of the Dead Three"),
        ability("Undercity", 0, True), resolve("Undercity", 0, spell=False),
        ev("reveal", owner=0, cards=lib[:10], zone="library", reason="effect"),
        enter("Quirion Ranger", 0, "library"),
        ev("shuffle", owner=0),
        ev("dungeon", player=0),
        stats(("Quirion Ranger", 1, 0), 4, 4, keywords=["hexproof"], counters={"+1/+1": 3}),
    ])


def _cascade(cast_the_hit):
    st = board(S.seat(hand=["Maelstrom Colossus"]), lib0=["Island", "Forest", "Lightning Bolt", "Mountain"],
               pool0={"C": 8})
    act(st, rows("Maelstrom Colossus"), "Cast Maelstrom Colossus")
    pay(st)
    promote_triggers_to_stack(st)
    resolve_top_of_stack(st)
    resolution.execute_may_cast(st, cast_the_hit)
    if cast_the_hit:
        # D-90: the cards it exiled are in exile while the hit is cast; the rest reach the bottom only after (D-86).
        assert {"Island", "Forest"} <= {cd.name for cd, _ in st.players[0].exile}
        assert [cd.name for cd in st.players[0].library] == ["Mountain"]
        resolution.execute_choose_any_target_player(st, 1)
        pay(st)
    assert st.players[0].exile == [] and len(st.players[0].library) == (3 if cast_the_hit else 4)
    return st, [
        cast("Maelstrom Colossus", 0), ability("Maelstrom Colossus", 0, True),
        resolve("Maelstrom Colossus", 0, spell=False),
        move("Island", 0, "library", "exile", "cascade", from_pos=0),
        move("Forest", 0, "library", "exile", "cascade", from_pos=1),
        move("Lightning Bolt", 0, "library", "exile", "cascade", from_pos=2),
        ev("choice", player=0, what="cast", value=cast_the_hit),
    ]


def test_cascade_casts_the_hit_then_bottoms_the_rest_in_name_order():
    """702.85a: the hit is cast, and only then do the cards not cast go to the bottom (D-86), in a random order,
    recorded in name order."""
    st, expected = _cascade(True)
    check(st, expected + [
        cast("Lightning Bolt", 0, "exile", [("player", 1)]),
        move("Forest", 0, "exile", "library", "cascade", to_pos="bottom"),
        move("Island", 0, "exile", "library", "cascade", to_pos="bottom"),
    ])


def test_a_declined_cascade_bottoms_every_card_in_name_order():
    st, expected = _cascade(False)
    check(st, expected + [move(n, 0, "exile", "library", "cascade", to_pos="bottom")
                          for n in ("Forest", "Island", "Lightning Bolt")])


def test_a_cascaded_prototype_card_cast_prototyped_is_recorded_as_the_prototype_spell():
    """719.3 (D-92): a cascaded Boulderbranch Golem cast prototyped is cast from exile as its prototype spell, the
    same spell field a prototyped cast from hand records."""
    st = board(S.seat(hand=["Maelstrom Colossus"]), lib0=["Boulderbranch Golem", "Mountain"], pool0={"C": 8})
    act(st, rows("Maelstrom Colossus"), "Cast Maelstrom Colossus")
    pay(st)
    promote_triggers_to_stack(st)
    resolve_top_of_stack(st)
    resolution.execute_may_cast(st, True, prototyped=True)
    assert st.stack[-1]["card_def"] is game.EFFECT_REGISTRY[EffectId.BOULDERBRANCH_GOLEM]["prototype"]["card_def"]
    check(st, [
        cast("Maelstrom Colossus", 0), ability("Maelstrom Colossus", 0, True),
        resolve("Maelstrom Colossus", 0, spell=False),
        move("Boulderbranch Golem", 0, "library", "exile", "cascade", from_pos=0),
        ev("choice", player=0, what="cast", value=True),
        cast("Boulderbranch Golem", 0, "exile", spell="Boulderbranch Golem"),
    ])


def test_deep_analysis_cast_then_flashed_back():
    st = board(S.seat(hand=["Deep Analysis"]), lib0=["Island", "Forest", "Mountain", "Swamp"], pool0={"U": 1, "C": 3})
    table = rows("Deep Analysis")
    act(st, table, "Cast Deep Analysis")
    resolution.execute_choose_target_player_option(st, 0)
    pay(st)
    resolve_top_of_stack(st)
    st.players[0].mana_pool.update({"U": 1, "C": 1})
    act(st, table, "Flashback Deep Analysis")
    resolution.execute_choose_target_player_option(st, 0)
    pay(st)
    resolve_top_of_stack(st)
    check(st, [
        cast("Deep Analysis", 0, targets=[("player", 0)]), resolve("Deep Analysis", 0),
        move("Island", 0, "library", "hand", "draw", from_pos=0),
        move("Forest", 0, "library", "hand", "draw", from_pos=1),
        move("Deep Analysis", 0, "stack", "graveyard", "resolve"),
        ev("life", player=0, amount=-3, total=17, reason="deep_analysis_flashback"),
        cast("Deep Analysis", 0, "graveyard", [("player", 0)]), resolve("Deep Analysis", 0),
        move("Mountain", 0, "library", "hand", "draw", from_pos=0),
        move("Swamp", 0, "library", "hand", "draw", from_pos=1),
        move("Deep Analysis", 0, "stack", "exile", "flashback"),
    ], hide1=(2, 3, 8, 9))


def test_thought_scour_mills_the_opponent_in_the_open_and_draws_hidden():
    st = board(S.seat(hand=["Thought Scour"]), lib0=["Island"], lib1=["Forest", "Lightning Bolt", "Mountain"],
               pool0={"U": 1})
    act(st, rows("Thought Scour"), "Cast Thought Scour")
    resolution.execute_choose_target_player_option(st, 1)
    pay(st)
    resolve_top_of_stack(st)
    check(st, [
        cast("Thought Scour", 0, targets=[("player", 1)]), resolve("Thought Scour", 0),
        move("Forest", 1, "library", "graveyard", "mill", from_pos=0),
        move("Lightning Bolt", 1, "library", "graveyard", "mill", from_pos=1),
        move("Island", 0, "library", "hand", "draw", from_pos=0),
        move("Thought Scour", 0, "stack", "graveyard", "resolve"),
    ], hide1=(4,))
