"""Every push with a chosen target puts it in the stack entry's `targets` (game.effects.stack.push_to_stack), which
the agents' observation and the public game record both read. Targets are public (601.2c). D-83: these four, every
target player chosen through begin_choose_target_player but the Undercity's Trap!, and the forced "target opponent"
of Alms of the Vein, Jagged Barrens, Mesmeric Fiend and Lotleth Giant once left theirs out
(engine/tests/oracle/REPORT.md)."""

import pytest

from game import registry, resolution
from game.cards import CardDef, CardType, EffectId
from game.catalog.black_cards import (
    cast_alms_of_the_vein, cast_dread_return, cast_vampires_kiss, madness_alms_of_the_vein,
)
from game.catalog.blue_cards import cast_deep_analysis, cast_thought_scour, flashback_deep_analysis
from game.catalog.colorless_cards import activate_relic_of_progenitus_exile, nihil_spellbomb_sac
from game.catalog.green_cards import cast_pulse_of_murasa
from game.effects.casting import enters_battlefield
from game.effects.stack import begin_cast
from game.effects.tokens import MAP_TOKEN_CARD_DEF, activate_map_sac
from game.effects.triggers import promote_triggers_to_stack
from game.effects.undercity import place_room_ability
from game.state import GameState, Permanent, PlayerState
from support.fixtures import activate

_BEARS = CardDef("Grizzly Bears", CardType.CREATURE, {"G": 1}, EffectId.FILLER, power=2, toughness=2)


def _two_players():
    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    state.record_log = []
    return state


def _pushed_targets(state):
    """The top entry's targets, and those of the record event its push made."""
    return state.stack[-1]["targets"], state.record_log[-1]["targets"]


def test_dread_return_entry_holds_its_graveyard_card():
    state = _two_players()
    dread = registry.CARD_DEFS["Dread Return"]
    state.hand = [dread]
    bears = state.new_instance(_BEARS)
    state.graveyard = [bears]
    cast_dread_return(state, dread)
    resolution.execute_choose_graveyard_card_option(state, bears)
    assert _pushed_targets(state) == ((("graveyard_card", bears),), [("card", "Grizzly Bears", 0, "graveyard")])


def test_pulse_of_murasa_entry_holds_its_graveyard_card_from_either_graveyard():
    state = _two_players()
    pulse = registry.CARD_DEFS["Pulse of Murasa"]
    state.hand = [pulse]
    theirs = state.new_instance(_BEARS)
    state.players[1].graveyard = [theirs]
    cast_pulse_of_murasa(state, pulse)
    resolution.execute_choose_graveyard_card_option(state, theirs)
    assert _pushed_targets(state) == ((("graveyard_card", theirs),), [("card", "Grizzly Bears", 1, "graveyard")])


def test_masked_vandal_trigger_entry_holds_its_artifact():
    state = _two_players()
    state.players[0].graveyard = [state.new_instance(_BEARS)]
    relic = Permanent(CardDef("Their Relic", CardType.ARTIFACT, {"generic": 1}, EffectId.FILLER))
    state.players[1].battlefield = [relic]
    enters_battlefield(state, registry.CARD_DEFS["Masked Vandal"], from_zone="hand")
    promote_triggers_to_stack(state)  # the target is chosen as the trigger goes on the stack (603.3d)
    resolution.execute_choose_opponent_permanent_option(state, "Their Relic", relic.slot)
    assert _pushed_targets(state) == ((("creature", relic),), [("perm", "Their Relic", relic.slot, 1)])


def test_map_token_ability_entry_holds_its_creature():
    state = _two_players()
    creature = Permanent(CardDef("My Creature", CardType.CREATURE, None, EffectId.FILLER, power=1, toughness=1))
    map_token = Permanent(MAP_TOKEN_CARD_DEF)
    state.battlefield = [creature, map_token]
    activate(state, activate_map_sac, map_token)  # the target first (602.2b), then the sacrifice, then the push
    resolution.execute_choose_permanent_option(state, "My Creature", creature.slot)
    assert map_token not in state.battlefield
    assert _pushed_targets(state) == ((("creature", creature),), [("perm", "My Creature", creature.slot, 0)])


def _enters(state, name):
    enters_battlefield(state, registry.CARD_DEFS[name], from_zone="hand")
    promote_triggers_to_stack(state)  # the target is chosen as the trigger goes on the stack (603.3d)


def _casts(state, cast, name):
    state.hand = [registry.CARD_DEFS[name]]
    cast(state, state.hand[0])


def _activates(state, ability, name):
    source = Permanent(registry.CARD_DEFS[name])
    state.battlefield = [source]
    activate(state, ability, source)  # the target first (602.2b), then the cost, then the push


def _flashes_back_deep_analysis(state):
    card = state.new_instance(registry.CARD_DEFS["Deep Analysis"])
    state.graveyard = [card]
    begin_cast(state, card, None, lambda s: flashback_deep_analysis(s, card))  # the target, then the 3 life


@pytest.mark.parametrize("start, target, asked", [
    pytest.param(lambda s: _enters(s, "Balustrade Spy"), 1, True, id="balustrade_spy_trigger"),
    pytest.param(lambda s: _enters(s, "Bojuka Bog"), 1, True, id="bojuka_bog_trigger"),
    pytest.param(lambda s: _casts(s, cast_vampires_kiss, "Vampire's Kiss"), 1, True, id="vampires_kiss"),
    pytest.param(lambda s: _casts(s, cast_thought_scour, "Thought Scour"), 1, True, id="thought_scour"),
    pytest.param(lambda s: _casts(s, cast_deep_analysis, "Deep Analysis"), 0, True, id="deep_analysis"),
    pytest.param(_flashes_back_deep_analysis, 0, True, id="deep_analysis_flashback"),
    pytest.param(lambda s: _activates(s, nihil_spellbomb_sac, "Nihil Spellbomb"), 1, True, id="nihil_spellbomb"),
    pytest.param(lambda s: _activates(s, activate_relic_of_progenitus_exile, "Relic of Progenitus"), 1, True,
                 id="relic_of_progenitus_exile"),
    pytest.param(lambda s: place_room_ability(s, "Trap!", 0), 1, True, id="undercity_trap"),
    # "target opponent", two players: the only legal choice, never asked, still the entry's target
    pytest.param(lambda s: _casts(s, cast_alms_of_the_vein, "Alms of the Vein"), 1, False, id="alms_of_the_vein"),
    pytest.param(lambda s: madness_alms_of_the_vein(s, registry.CARD_DEFS["Alms of the Vein"]), 1, False,
                 id="alms_of_the_vein_madness"),
    pytest.param(lambda s: _enters(s, "Jagged Barrens"), 1, False, id="jagged_barrens_trigger"),
    pytest.param(lambda s: _enters(s, "Mesmeric Fiend"), 1, False, id="mesmeric_fiend_trigger"),
    pytest.param(lambda s: _enters(s, "Lotleth Giant"), 1, False, id="lotleth_giant_trigger"),
])
def test_a_target_player_entry_holds_its_player(start, target, asked):
    state = _two_players()
    start(state)
    if asked:
        assert state.pending_resolution["kind"] == "choose_target_player"
        resolution.execute_choose_target_player_option(state, target)
    else:
        assert state.pending_resolution is None
    assert _pushed_targets(state) == ((("player", target),), [("player", target)])
    assert not any(e["kind"] == "choice" for e in state.record_log), "the target is no choice event of its own"
