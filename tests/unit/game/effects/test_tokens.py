"""Token creation and the token-specific
activated sac abilities (Blood's draw-a-card)."""
from game import registry, resolution
from game.cards import CardDef, CardType, EffectId
from game.effects.stack import resolve_top_of_stack
from game.effects.tokens import (
    BLOOD_TOKEN_CARD_DEF,
    ROBOT_TOKEN_CARD_DEF,
    WARRIOR_TOKEN_CARD_DEF,
    activate_blood_sac,
    create_token,
)
from game.effects.triggers import promote_triggers_to_stack
from game.state import GameState, Permanent
from support.fixtures import activate


def test_create_token_and_blood_sac():
    state = GameState(on_the_play=True)
    create_token(state, ROBOT_TOKEN_CARD_DEF, tapped=True)
    create_token(state, BLOOD_TOKEN_CARD_DEF)  # untapped by default
    assert [(p.card_def.name, p.tapped) for p in state.battlefield] == [("Robot", True), ("Blood", False)]

    _filler_backup = registry.EFFECT_REGISTRY[EffectId.FILLER]
    registry.EFFECT_REGISTRY[EffectId.FILLER] = {"madness": {"cost": {}, "resolve": lambda s, c: None}}
    try:
        blood = next(p for p in state.battlefield if p.card_def.name == "Blood")
        other_card = CardDef("Fake Madness Card", CardType.SORCERY, {}, EffectId.FILLER)
        state.hand = [other_card]
        state.library = [CardDef("Library Card", CardType.SORCERY, {}, None)]

        drawn_before = len(state.hand)
        activate(state, activate_blood_sac, blood)
        assert state.pending_resolution["kind"] == "discard"
        assert resolution.discard_options(state) == ["Fake Madness Card"]
        resolution.execute_discard_option(state, "Fake Madness Card")

        # sacrificed token ceases to exist, never added to any zone
        assert [p.card_def.name for p in state.battlefield] == ["Robot"]
        assert state.graveyard == []
        assert len(state.trigger_queue) == 1 and state.trigger_queue[0]["kind"] == "madness"
        # the draw is queued on the stack, not fired inline; nothing drawn
        # until it resolves
        assert len(state.stack) == 1 and len(state.hand) == 0
        resolve_top_of_stack(state)
        assert len(state.hand) == drawn_before
    finally:
        registry.EFFECT_REGISTRY[EffectId.FILLER] = _filler_backup


def test_blood_sac_triggers_gixian_infiltrator():
    """Sacrificing a token still fires "whenever you sacrifice another
    permanent" (Gixian Infiltrator), queued onto the stack, not applied
    immediately."""
    state = GameState(on_the_play=True)
    gix = Permanent(registry.CARD_DEFS["Gixian Infiltrator"])
    gix.slot = 1
    state.battlefield = [gix]
    create_token(state, BLOOD_TOKEN_CARD_DEF)
    blood = next(p for p in state.battlefield if p.card_def.name == "Blood")
    state.hand = [CardDef("Filler", CardType.SORCERY, {}, None)]
    state.library = [CardDef("Library Card", CardType.SORCERY, {}, None)]
    activate(state, activate_blood_sac, blood)
    resolution.execute_discard_option(state, "Filler")
    assert gix.counters.get("+1/+1") is None  # not applied yet -- still just queued
    promote_triggers_to_stack(state)
    resolve_top_of_stack(state)  # Gixian's trigger, placed last (LIFO), resolves first
    assert gix.counters.get("+1/+1") == 1
    resolve_top_of_stack(state)  # Blood's draw
    assert len(state.hand) == 1


def test_any_number_of_tokens_can_be_created():
    """No rule limits how many tokens a player has (111): past 20 each still enters, with its own slot and its
    enters-the-battlefield trigger."""
    state = GameState(on_the_play=True)
    for _ in range(25):
        create_token(state, WARRIOR_TOKEN_CARD_DEF)
    assert sorted(p.slot for p in state.battlefield) == list(range(1, 26))
    before = len(state.trigger_queue)
    _filler_backup = registry.EFFECT_REGISTRY[EffectId.FILLER]
    registry.EFFECT_REGISTRY[EffectId.FILLER] = {"etb_trigger": lambda s, permanent: None}
    try:
        create_token(state, CardDef("Fake Token", CardType.CREATURE, None, EffectId.FILLER))
    finally:
        registry.EFFECT_REGISTRY[EffectId.FILLER] = _filler_backup
    assert len(state.battlefield) == 26 and len(state.trigger_queue) == before + 1
