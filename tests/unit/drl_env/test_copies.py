"""Unit tests for drl_env._actions_common.copy_signature / distinct_copies: when are two same-named permanents the SAME choice?"""
import game
from drl_env._actions_common import copy_signature, distinct_copies
from drl_env._actions_mana import _mana_ability_execute
from game.effects.stack import begin_cast, push_to_stack
from game.resolution import begin_order_triggers, execute_order_triggers_option
from game.state import GameState, Permanent, PlayerState


def _state(*forests):
    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    state.players[1].battlefield = list(forests)
    state.active_idx = 1
    return state


def _forest(slot):
    p = Permanent(game.CARD_DEFS["Forest"])
    p.slot = slot
    p.summoning_sick = False
    return p


def test_two_plain_copies_are_interchangeable_whatever_their_slot():
    a, b = _forest(1), _forest(2)
    state = _state(a, b)
    assert copy_signature(state, a) == copy_signature(state, b)
    assert distinct_copies(state, [a, b]) == [a]


def test_each_difference_that_can_change_an_outcome_separates_copies():
    def differs(mutate):
        a, b = _forest(1), _forest(2)
        mutate(b)
        state = _state(a, b)
        return copy_signature(state, a) != copy_signature(state, b)

    assert differs(lambda p: setattr(p, "tapped", True))
    assert differs(lambda p: setattr(p, "summoning_sick", True))
    assert differs(lambda p: setattr(p, "damage_marked", 1))
    assert differs(lambda p: p.counters.update({"+1/+1": 1}))
    assert differs(lambda p: setattr(p, "type_override", game.CardType.CREATURE))
    assert differs(lambda p: p.flags.update({"used_this_turn": True}))
    assert differs(lambda p: setattr(p, "temp_power", 1))
    assert differs(lambda p: p.temp_keywords.add("haste"))


def test_an_aura_on_either_battlefield_separates_copies_and_its_flags_matter():
    a, b = _forest(1), _forest(2)
    state = _state(a, b)
    sprawl = Permanent(game.CARD_DEFS["Utopia Sprawl"])
    sprawl.flags.update({"enchanting": b, "bonus_mana_color": "R"})
    state.players[0].battlefield = [sprawl]  # the OPPONENT controls the Aura
    assert copy_signature(state, a) != copy_signature(state, b)
    assert distinct_copies(state, [a, b]) == [a, b]
    sprawl.flags["bonus_mana_color"] = "U"
    other = Permanent(game.CARD_DEFS["Utopia Sprawl"])
    other.flags.update({"enchanting": a, "bonus_mana_color": "R"})
    state.players[1].battlefield.append(other)
    assert copy_signature(state, a) != copy_signature(state, b), "same Aura, different chosen color: still different copies"


def _two_elves():
    """The active player's two identical Llanowar Elves, and the state."""
    elves = [Permanent(game.CARD_DEFS["Llanowar Elves"]) for _ in range(2)]
    for slot, p in enumerate(elves, start=1):
        p.slot, p.summoning_sick = slot, False
    return (_state(*elves), *elves)


def test_tapping_for_mana_asks_which_copy_when_the_stack_targets_one():
    # Quirion Ranger's untap targets the second Elf: tapping that one for mana first is worth a mana
    state, a, b = _two_elves()
    push_to_stack(state, game.CARD_DEFS["Quirion Ranger"], lambda s, cd: None, reserves_hand_card=False, is_spell=False,
                  targets=(("creature", b),))
    assert distinct_copies(state, [a, b]) == [a, b]
    _mana_ability_execute("Llanowar Elves", None)(state)
    assert not a.tapped and not b.tapped and state.mana_subdecision["candidates"] == [a, b]


def test_the_target_of_a_spell_being_paid_for_separates_copies():
    # bestowing Nyxborn Hydra on the second Elf: which Elf pays for it matters
    state, a, b = _two_elves()
    hydra = game.CARD_DEFS["Nyxborn Hydra"]
    state.hand = [hydra]
    begin_cast(state, hydra, {"G": 2},
               lambda s: push_to_stack(s, hydra, lambda s2, cd: None, targets=(("creature", b),)))
    assert state.pending_resolution["kind"] == "pay_cost" and state.stack == []
    assert distinct_copies(state, [a, b]) == [a, b]


def test_different_roles_in_combat_separate_copies():
    state, a, b = _two_elves()
    me, opp = state.players[1], state.players[0]
    x, y = _forest(1), _forest(2)
    me.attackers = [a, b]
    assert distinct_copies(state, [a, b]) == [a], "both attacking, neither blocked"
    me.blocked_by = {b: [x]}
    assert distinct_copies(state, [a, b]) == [a, b], "one of them blocked"
    me.attackers, me.blocked_by = [b], {}
    assert distinct_copies(state, [a, b]) == [a, b], "one of them attacking"
    me.attackers, opp.attackers, opp.blocked_by = [], [x, y], {x: [a], y: [b]}
    assert distinct_copies(state, [a, b]) == [a, b], "blocking different attackers"


def test_copies_can_be_compared_while_ordered_triggers_wait_on_the_stack():
    # two triggers at once are placed by their own ordering choice, not by push_to_stack
    state, a, b = _two_elves()
    begin_order_triggers(state, [{"card_def": game.CARD_DEFS[name], "resolve": lambda s, cd: None}
                                 for name in ("Generous Ent", "Ichor Wellspring")], on_complete=lambda s: None)
    for name in ("Generous Ent", "Ichor Wellspring"):
        execute_order_triggers_option(state, name)
    assert len(state.stack) == 2
    assert distinct_copies(state, [a, b]) == [a]
