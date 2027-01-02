"""Shared card-mechanic helpers reused by multiple color catalogs (shared.py)."""
import pytest

from drl_env._actions_cast import _play_impulse_cast_legal, _play_impulse_land_execute
from game import registry, resolution
from game.cards import CardDef, CardType, EffectId
from game.catalog.colorless_cards import (
    _lotus_petal_on_tap, _treasure_on_tap, activate_candy_trail_sac, activate_expedition_map,
    activate_twisted_landscape_fetch,
)
from game.catalog.red_cards import activate_melded_moxite_sac, activate_reckless_lackey_sac
from game.effects.shared import (
    SEARCH_DECLINED, any_creature_on_battlefield, discard_from_hand_to_graveyard, find_to_hand, impulse_exile,
)
from game.effects.tokens import activate_map_sac
from game.state import GameState, Permanent, PlayerState
from game.turn import Speed
from support.fixtures import activate


def _make_state():
    state = GameState(on_the_play=True)
    state.library = [
        CardDef("Forest", CardType.LAND, None, EffectId.FOREST),
        CardDef("Mountain", CardType.LAND, None, EffectId.MOUNTAIN),
    ]
    return state


def test_any_creature_on_battlefield_empty():
    state = _make_state()
    assert not any_creature_on_battlefield(state)


def test_find_to_hand_found():
    state = _make_state()
    find_to_hand(state, "Forest")
    assert [c.name for c in state.hand] == ["Forest"]
    assert [c.name for c in state.library] == ["Mountain"]


def test_find_to_hand_found_nothing_still_shuffles():
    state = _make_state()
    shuffled = []
    state.rng.shuffle = shuffled.append
    find_to_hand(state, None)  # searched, found nothing (701.23b): the library is still shuffled
    assert state.hand == [] and shuffled == [state.library]


def test_find_to_hand_declined_neither_searches_nor_shuffles():
    state = _make_state()
    shuffled = []
    state.rng.shuffle = shuffled.append
    find_to_hand(state, SEARCH_DECLINED)  # a "you may search" not taken
    assert state.hand == [] and shuffled == [] and [c.name for c in state.library] == ["Forest", "Mountain"]


def test_discard_from_hand_to_graveyard_moves_fresh_instance():
    state = _make_state()
    find_to_hand(state, "Forest")
    forest = state.hand[0]
    state.hand = [forest]
    discard_from_hand_to_graveyard(state, forest)
    # graveyard entry is a fresh instance (move_card), not the hand CardDef.
    assert state.hand == [] and [c.name for c in state.graveyard] == ["Forest"]
    assert state.graveyard[0] is not forest, "graveyard entry must be a new instance, not the discarded CardDef"


def test_discard_from_hand_to_graveyard_raises_when_not_in_hand():
    state = _make_state()
    find_to_hand(state, "Forest")
    forest = state.hand[0]
    state.hand = [forest]
    discard_from_hand_to_graveyard(state, forest)
    with pytest.raises(RuntimeError):
        discard_from_hand_to_graveyard(state, forest)


def test_discard_from_hand_to_graveyard_logs_zone_move():
    # a hand-cost discard (never touches the stack) must still emit a zone_move event
    state = _make_state()
    state.event_log = []
    find_to_hand(state, "Forest")
    forest = state.hand[0]
    state.hand = [forest]
    discard_from_hand_to_graveyard(state, forest)
    moves = [e for e in state.event_log if e["kind"] == "zone_move"]
    assert moves[-1]["card"] == "Forest"
    assert moves[-1]["from_zone"] == "hand"
    assert moves[-1]["to_zone"] == "graveyard"
    assert moves[-1]["reason"] == "discard"


# every sacrifice site must route through state_based.sacrifice_to_graveyard
# so Gixian Infiltrator's on_sacrifice trigger always fires
_SACRIFICE_SITES = (
    ("activate_twisted_landscape_fetch", activate_twisted_landscape_fetch),
    ("activate_expedition_map", activate_expedition_map),
    ("activate_candy_trail_sac", activate_candy_trail_sac),
    ("_lotus_petal_on_tap", _lotus_petal_on_tap),
    ("_treasure_on_tap", _treasure_on_tap),
    ("activate_map_sac", activate_map_sac),
    ("activate_reckless_lackey_sac", activate_reckless_lackey_sac),
    ("activate_melded_moxite_sac", activate_melded_moxite_sac),
)


@pytest.mark.parametrize("name,fn", _SACRIFICE_SITES, ids=[n for n, _ in _SACRIFICE_SITES])
def test_every_sacrifice_site_fires_gixian_trigger(name, fn):
    state = GameState(on_the_play=True)
    gix = Permanent(registry.CARD_DEFS["Gixian Infiltrator"])
    gix.slot = 1
    sacrificed = Permanent(CardDef(f"Sacrificed ({name})", CardType.ARTIFACT, {"generic": 1}, EffectId.FILLER))
    sacrificed.slot = 1
    state.battlefield = [gix, sacrificed]
    if name.startswith("activate_"):  # an activated ability pays its sacrifice inside game.begin_activation
        activate(state, fn, sacrificed)
        if state.pending_resolution is not None:  # Map's target comes before the sacrifice (602.2b)
            resolution.execute_choose_permanent_option(state, gix.card_def.name, gix.slot)
    else:
        fn(state, sacrificed)
    queued = [e for e in state.trigger_queue if e["type"] == "on_sacrifice"]
    assert queued and queued[0]["permanent"] is gix, f"{name} never called fire_sacrifice_triggers"


@pytest.mark.parametrize("exiled_on, playable_on", [(3, [3, 4]), (4, [4, 5, 6])])
def test_until_the_end_of_your_next_turn_ends_with_your_next_turn(exiled_on, playable_on):
    # player 0 has the even turns. Clockwork Percussionist can die on either player's turn
    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    state.library = [registry.CARD_DEFS["Lava Dart"]]
    state.turn_number, state.turn_player_idx = exiled_on, exiled_on % 2
    impulse_exile(state, 1, until_next_turn=True)

    playable = _play_impulse_cast_legal("Lava Dart", {}, None, Speed.INSTANT)
    seen = []
    for turn in range(exiled_on, exiled_on + 5):
        state.turn_number, state.turn_player_idx = turn, turn % 2
        if playable(state):
            seen.append(turn)
    assert seen == playable_on


def test_of_two_exiled_copies_the_one_that_expires_first_is_played():
    # Experimental Synthesizer's Mountain is good for this turn, Reckless Impulse's for the next one too
    mountain = registry.CARD_DEFS["Mountain"]
    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    state.library = [mountain, mountain]
    state.turn_number = 2
    impulse_exile(state, 1, until_next_turn=False)
    impulse_exile(state, 1, until_next_turn=True)
    _play_impulse_land_execute("Mountain")(state)
    assert state.impulse == [(mountain, 4)]
