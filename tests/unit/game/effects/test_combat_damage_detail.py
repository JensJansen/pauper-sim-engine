"""Combat-damage detail: deathtouch through combat, the attacking player's
division of a blocked attacker's damage (510.1c, 702.19b) and when it is
made (510.1), Aura-modified lethal calculation, and the first-strike combat
damage step in the direction test_combat.py does not already cover. The
broad combat cases (attack eligibility, trample spill, lifelink, menace,
goad, The Initiative, gang-block splits) live in test_combat.py."""
import pytest

from game import registry
from game.cards import CardDef, CardType, EffectId
from game.effects.combat import combat_damage_step, declare_attacker, lethal_damage_by_blocker
from game.effects.state_based import check_state_based_actions, destroy_permanent
from game.resolution import (
    assign_combat_damage_options,
    assign_combat_damage_to_player_legal,
    execute_assign_combat_damage_option,
    execute_assign_combat_damage_to_player,
)
from game.state import GameState, Permanent, PlayerState
from game.turn import _assign_combat_damage_gen

PLAYER = "player"


def _divide(state, *picks):
    """The attacking player's divisions as the combat damage step begins
    (game.turn._assign_combat_damage_gen), one point per pick (a blocker, or
    PLAYER), each checked legal, then the step's damage (combat_damage_step).
    Fails unless the picks end the divisions exactly."""
    gen = _assign_combat_damage_gen(state)
    next(gen)
    for i, pick in enumerate(picks):
        if pick is PLAYER:
            assert assign_combat_damage_to_player_legal(state)
            action = lambda: execute_assign_combat_damage_to_player(state)  # noqa: E731
        else:
            assert (pick.card_def.name, pick.slot) in assign_combat_damage_options(state)
            action = lambda p=pick: execute_assign_combat_damage_option(state, p.card_def.name, p.slot)  # noqa: E731
        try:
            gen.send(action)
        except StopIteration:
            assert i == len(picks) - 1, "the division ended before its last pick"
            break
    else:
        raise AssertionError("the division is still open after the last pick")
    combat_damage_step(state)


def _with_filler_keywords(keywords):
    """Swap EffectId.FILLER's registry entry for one granting `keywords`,
    returning the original so the caller can restore it. Same trick
    test_combat.py's menace test uses."""
    original = registry.EFFECT_REGISTRY[EffectId.FILLER]
    registry.EFFECT_REGISTRY[EffectId.FILLER] = {"keywords": set(keywords)}
    return original


def test_deathtouch_attacker_kills_a_larger_blocker_through_combat_damage_step():
    # _attacker_deal_damage stamps flags["deathtouched"] on whatever it
    # damages; check_state_based_actions then treats that as lethal regardless of toughness
    original = _with_filler_keywords({"deathtouch"})
    try:
        state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
        assassin = Permanent(CardDef("Assassin", CardType.CREATURE, None, EffectId.FILLER, power=1, toughness=1))
        assassin.summoning_sick = False
        giant = Permanent(CardDef("Giant", CardType.CREATURE, None, None, power=1, toughness=6))
        state.players[0].battlefield = [assassin]
        state.players[1].battlefield = [giant]

        declare_attacker(state, assassin)
        state.blocked_by[assassin] = [giant]
        combat_damage_step(state)

        assert giant.damage_marked == 1
        assert giant.flags.get("deathtouched"), "a deathtouch combat hit must be stamped for the SBA"
        check_state_based_actions(state)
        assert giant not in state.players[1].battlefield, "1 damage from deathtouch is lethal to a 1/6"
    finally:
        registry.EFFECT_REGISTRY[EffectId.FILLER] = original


def test_deathtouch_trample_needs_one_point_per_blocker_before_the_player():
    # 702.19b + 702.2c: any nonzero combat damage from a deathtouch source is
    # lethal, so a 5-power deathtouch trampler blocked by a 4-toughness
    # creature must assign it 1 (placed at once: the only place the first
    # point may go), and then the controller chooses: here the other 4 go to
    # the player.
    original = _with_filler_keywords({"deathtouch", "trample"})
    try:
        state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
        killer = Permanent(CardDef("Killer", CardType.CREATURE, None, EffectId.FILLER, power=5, toughness=5))
        killer.summoning_sick = False
        wall = Permanent(CardDef("Wall", CardType.CREATURE, None, None, power=0, toughness=4))
        state.players[0].battlefield = [killer]
        state.players[1].battlefield = [wall]

        declare_attacker(state, killer)
        state.blocked_by[killer] = [wall]
        _divide(state, PLAYER, PLAYER, PLAYER, PLAYER)

        assert wall.damage_marked == 1, "deathtouch makes 1 damage lethal for assignment purposes"
        assert state.players[1].life_total == 16, "the other 4 trample over (20 - 4)"
    finally:
        registry.EFFECT_REGISTRY[EffectId.FILLER] = original


def test_a_multi_blocked_attacker_may_overkill_one_blocker_and_spare_the_other():
    # 510.1c: the damage is "divided as its controller chooses among" the
    # blockers -- no order, no lethal-first rule. Every point may go to any
    # blocker, one that already has lethal damage included.
    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    attacker = Permanent(CardDef("Chooser", CardType.CREATURE, None, EffectId.FILLER, power=4, toughness=6))
    attacker.summoning_sick = False
    b1 = Permanent(CardDef("B1", CardType.CREATURE, None, None, power=1, toughness=3))
    b2 = Permanent(CardDef("B2", CardType.CREATURE, None, None, power=1, toughness=3))
    state.players[0].battlefield = [attacker]
    state.players[1].battlefield = [b1, b2]

    declare_attacker(state, attacker)
    state.blocked_by[attacker] = [b1, b2]
    assert lethal_damage_by_blocker(state, attacker, [b1, b2]) == {b1: 3, b2: 3}
    _divide(state, b1, b1, b1, b1)

    assert b1.damage_marked == 4 and b1 not in state.players[1].battlefield
    assert b2.damage_marked == 0 and b2 in state.players[1].battlefield, "spared by choice"
    assert state.players[1].life_total == 20, "no trample -- nothing reaches the player"


def test_trample_reaches_the_player_only_once_every_blocker_has_lethal_assigned():
    # 702.19b: a trampler's controller "first assigns damage to the
    # creature(s) blocking it. Once all those blocking creatures are assigned
    # lethal damage, any excess damage is assigned as its controller chooses
    # among those blocking creatures and the player".
    original = _with_filler_keywords({"trample"})
    try:
        state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
        trampler = Permanent(CardDef("Stomper2", CardType.CREATURE, None, EffectId.FILLER, power=8, toughness=8))
        trampler.summoning_sick = False
        b1 = Permanent(CardDef("B1", CardType.CREATURE, None, None, power=1, toughness=3))
        b2 = Permanent(CardDef("B2", CardType.CREATURE, None, None, power=1, toughness=3))
        state.players[0].battlefield = [trampler]
        state.players[1].battlefield = [b1, b2]

        declare_attacker(state, trampler)
        state.blocked_by[trampler] = [b1, b2]
        gen = _assign_combat_damage_gen(state)
        next(gen)
        for blocker in (b1, b1, b1, b2, b2):
            assert not assign_combat_damage_to_player_legal(state), "a blocker is still short of lethal"
            gen.send(lambda b=blocker: execute_assign_combat_damage_option(state, b.card_def.name, b.slot))
        gen.send(lambda: execute_assign_combat_damage_option(state, "B2", b2.slot))
        assert assign_combat_damage_to_player_legal(state), "both have lethal assigned: the player is open"
        assert ("B1", b1.slot) in assign_combat_damage_options(state), "the excess may stay on a blocker too"
        gen.send(lambda: execute_assign_combat_damage_option(state, "B1", b1.slot))
        with pytest.raises(StopIteration):  # the eighth and last point ends the division
            gen.send(lambda: execute_assign_combat_damage_to_player(state))
        assert trampler.flags["combat_damage_split"] == ({b1: 4, b2: 3}, 1)

        combat_damage_step(state)
        assert state.players[1].life_total == 19
    finally:
        registry.EFFECT_REGISTRY[EffectId.FILLER] = original


def test_a_lone_blocked_trampler_may_keep_its_excess_on_the_blocker():
    # 702.19b: the excess goes "as its controller chooses among those
    # blocking creatures and the player", so none of it need reach the player.
    original = _with_filler_keywords({"trample"})
    try:
        state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
        trampler = Permanent(CardDef("Stomper4", CardType.CREATURE, None, EffectId.FILLER, power=6, toughness=6))
        trampler.summoning_sick = False
        blocker = Permanent(CardDef("B1", CardType.CREATURE, None, None, power=1, toughness=2))
        state.players[0].battlefield = [trampler]
        state.players[1].battlefield = [blocker]

        declare_attacker(state, trampler)
        state.blocked_by[trampler] = [blocker]
        _divide(state, blocker, blocker, blocker, blocker)  # its lethal 2 were placed at once

        assert blocker.damage_marked == 6 and state.players[1].life_total == 20
    finally:
        registry.EFFECT_REGISTRY[EffectId.FILLER] = original


def test_the_division_is_made_among_the_creatures_blocking_as_the_damage_step_begins():
    # 510.1: combat damage is assigned at the start of the combat damage
    # step, among the creatures blocking then (510.1c). A blocker destroyed
    # in the declare blockers step leaves a lone blocker, which takes all of
    # a non-trampler's damage: no division, no decision.
    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    attacker = Permanent(CardDef("Chooser3", CardType.CREATURE, None, EffectId.FILLER, power=4, toughness=4))
    attacker.summoning_sick = False
    c1 = Permanent(CardDef("C1", CardType.CREATURE, None, None, power=1, toughness=2))
    c2 = Permanent(CardDef("C2", CardType.CREATURE, None, None, power=1, toughness=2))
    state.players[0].battlefield = [attacker]
    state.players[1].battlefield = [c1, c2]

    declare_attacker(state, attacker)
    state.blocked_by[attacker] = [c1, c2]
    destroy_permanent(state, c1)  # an instant, after blocks
    assert list(_assign_combat_damage_gen(state)) == [], "one blocker left: no choice"
    combat_damage_step(state)
    assert c2.damage_marked == 4 and state.players[1].life_total == 20


def test_a_trampler_whose_blocker_died_divides_among_the_survivors_and_the_player():
    # 510.1, 702.19b: the trampler's division is made as the step begins, so
    # a blocker destroyed after blocks takes no part in it; the survivor's
    # lethal 2 is placed at once, and the other 4 may go to the player.
    original = _with_filler_keywords({"trample"})
    try:
        state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
        trampler = Permanent(CardDef("Stomper3", CardType.CREATURE, None, EffectId.FILLER, power=6, toughness=6))
        trampler.summoning_sick = False
        b1 = Permanent(CardDef("B1", CardType.CREATURE, None, None, power=1, toughness=2))
        b2 = Permanent(CardDef("B2", CardType.CREATURE, None, None, power=1, toughness=2))
        state.players[0].battlefield = [trampler]
        state.players[1].battlefield = [b1, b2]

        declare_attacker(state, trampler)
        state.blocked_by[trampler] = [b1, b2]
        destroy_permanent(state, b1)
        _divide(state, PLAYER, PLAYER, PLAYER, PLAYER)

        assert b2.damage_marked == 2
        assert state.players[1].life_total == 16
    finally:
        registry.EFFECT_REGISTRY[EffectId.FILLER] = original


def test_lethal_calculation_uses_aura_modified_toughness():
    # lethal damage reads effective toughness, not printed: an Armadillo
    # Cloak (+2/+2) raises the bar, so the trampler must place 4 on the
    # blocker (placed at once) before any point may go to the player
    original = _with_filler_keywords({"trample"})
    try:
        state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
        trampler = Permanent(CardDef("Stomper", CardType.CREATURE, None, EffectId.FILLER, power=6, toughness=6))
        trampler.summoning_sick = False
        blocker = Permanent(CardDef("Cloaked", CardType.CREATURE, None, None, power=1, toughness=2))
        cloak = Permanent(CardDef("Armadillo Cloak", CardType.ENCHANTMENT, {"G": 1}, EffectId.ARMADILLO_CLOAK))
        cloak.flags["enchanting"] = blocker
        state.players[0].battlefield = [trampler]
        state.players[1].battlefield = [blocker, cloak]

        declare_attacker(state, trampler)
        state.blocked_by[trampler] = [blocker]
        _divide(state, PLAYER, PLAYER)

        # blocker is effectively 3/4 under the Cloak: 4 lethal, 2 tramples over
        assert blocker.damage_marked == 4, "lethal must use Aura-modified toughness, not the printed 2"
        # the Cloak also triggers for the 3 the defender's boosted blocker
        # dealt, a trigger of the defender's (the Cloak's controller)
        assert trampler.damage_marked == 3, "the Cloak's +2/+0 applies to the damage dealt back"
        assert state.players[1].life_total == 18, "20 - 2 trample excess; the Cloak's life comes when its trigger resolves"
        assert [e["amount"] for e in state.players[1].trigger_queue if e["type"] == "damage_life"] == [3]
    finally:
        registry.EFFECT_REGISTRY[EffectId.FILLER] = original


def test_first_strike_blocker_kills_attacker_before_it_deals_damage():
    # test_combat.py covers a first-striking attacker; this is a
    # first-striking blocker that kills the attacker outright, so the SBA
    # check ending the first-strike step removes it before the regular step
    original = _with_filler_keywords({"first_strike"})
    try:
        state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
        attacker = Permanent(CardDef("Fragile", CardType.CREATURE, None, None, power=5, toughness=2))
        attacker.summoning_sick = False
        fs_blocker = Permanent(CardDef("Quickdraw", CardType.CREATURE, None, EffectId.FILLER, power=3, toughness=3))
        state.players[0].battlefield = [attacker]
        state.players[1].battlefield = [fs_blocker]

        declare_attacker(state, attacker)
        state.blocked_by[attacker] = [fs_blocker]
        combat_damage_step(state, first_strike=True)  # 510.4: the first-strike combat damage step
        combat_damage_step(state)  # then the regular one

        assert attacker not in state.players[0].battlefield, "killed in the first-strike combat damage step"
        assert fs_blocker.damage_marked == 0, "a dead attacker never deals its regular combat damage"
        assert state.players[1].life_total == 20
    finally:
        registry.EFFECT_REGISTRY[EffectId.FILLER] = original
