"""Token creation, the token-specific activated abilities (Blood/Food/Clue/Map
sac abilities, Eldrazi Spawn's sac-for-{C}), and the token CardDefs themselves.
Builds on casting.enters_battlefield -- a token entering is as real as any
permanent; only its creation (no prior hand/library removal) differs."""

from . import casting
from .stack import add_cast_cost, push_ability_to_stack
from .state_based import is_token, sacrifice_to_graveyard
from .win_check import gain_life
from .. import resolution
from ..cards import CardDef, CardType, EffectId

TOKEN_LIMIT = 20  # shared across every token name, not per-name


def create_token(state, card_def, tapped=False):
    """A token permanent, not backed by any library/CARD_DEFS card. Reuses
    casting.enters_battlefield's battlefield-entry path unchanged -- only
    creation (no hand/library removal) differs. tapped=True covers "Create
    a tapped 2/2 Robot" (Melded Moxite).

    TOKEN_LIMIT caps how many tokens (any name, combined) this player can
    have on the battlefield at once. Beyond it, creation fails outright --
    returns None, no battlefield touch, no ETB trigger."""
    token_count = sum(1 for p in state.battlefield if is_token(p.card_def.name))
    if token_count >= TOKEN_LIMIT:
        return None
    return casting.enters_battlefield(state, card_def, force_tapped=tapped)


def activate_blood_sac(state, permanent):
    """Blood's {1}, {T}, Discard a card, Sacrifice this token: Draw a card. Activated by drl_env's cost_key wiring
    (game.begin_activation; the registry's extra_legal needs a card to discard). The sacrifice (the token ceases to
    exist) and the discard (resolution.begin_discard, so a Madness card goes to exile with its trigger) are paid after
    the {1} (601.2g-h); only the draw is the effect, on the stack."""
    def _pay(s, done):
        sacrifice_to_graveyard(s, permanent)  # dies-trigger queued (Gixian Infiltrator)
        resolution.begin_discard(s, 1, optional=False, on_complete=lambda s2, _cards: done(s2))

    add_cast_cost(state, _pay)
    push_ability_to_stack(state, permanent.card_def, lambda st: st.draw(1), source=permanent)


def activate_clue_sac(state, permanent):
    """Clue's "{2}, Sacrifice this artifact: Draw a card" (Investigate makes
    one). The {2} comes from drl_env's cost_key wiring (game.begin_activation).
    Sacrifice a token (ceases to exist) after the {2}, then the draw is the
    effect and goes on the stack."""
    add_cast_cost(state, lambda s, done: (sacrifice_to_graveyard(s, permanent), done(s)))  # dies-trigger queued (Gixian Infiltrator)
    push_ability_to_stack(state, permanent.card_def, lambda st: st.draw(1), source=permanent)


def activate_food_sac(state, permanent):
    """Food's "{2}, {T}, Sacrifice this token: You gain 3 life" (Generous
    Ent's ETB makes one). Sacrifice a token (ceases to exist), then the
    gain-3 is the effect and goes on the stack."""
    add_cast_cost(state, lambda s, done: (sacrifice_to_graveyard(s, permanent), done(s)))  # dies-trigger queued (Gixian Infiltrator)
    push_ability_to_stack(state, permanent.card_def, lambda st: gain_life(st, 3), source=permanent)


BLOOD_TOKEN_CARD_DEF = CardDef("Blood", CardType.ARTIFACT, None, EffectId.BLOOD_TOKEN, sac_ability_cost={"generic": 1}, subtypes=("Blood",))
ROBOT_TOKEN_CARD_DEF = CardDef("Robot", CardType.CREATURE, None, EffectId.ROBOT_TOKEN, power=2, toughness=2, artifact=True, subtypes=("Robot",))  # 2/2 artifact creature
WARRIOR_TOKEN_CARD_DEF = CardDef("Warrior", CardType.CREATURE, None, EffectId.WARRIOR_TOKEN, power=1, toughness=1, subtypes=("Warrior",))  # 1/1; vigilance -- see EffectId.WARRIOR_TOKEN's own registry entry (white_cards.py)
ELDRAZI_SPAWN_TOKEN_CARD_DEF = CardDef("Eldrazi Spawn", CardType.CREATURE, None, EffectId.ELDRAZI_SPAWN_TOKEN, power=0, toughness=1, subtypes=("Eldrazi", "Spawn"))  # 0/1; Eldrazi -- for Writhing Chrysalis
FOOD_TOKEN_CARD_DEF = CardDef("Food", CardType.ARTIFACT, None, EffectId.FOOD_TOKEN, sac_ability_cost={"generic": 2}, subtypes=("Food",))  # {2},{T},Sac: gain 3
CLUE_TOKEN_CARD_DEF = CardDef("Clue", CardType.ARTIFACT, None, EffectId.CLUE_TOKEN, sac_ability_cost={"generic": 2}, subtypes=("Clue",))  # {2},Sac: draw a card (Investigate)
# --- G6 tokens ---
HUMAN_SOLDIER_TOKEN_CARD_DEF = CardDef("Human Soldier", CardType.CREATURE, None, EffectId.HUMAN_SOLDIER_TOKEN, power=1, toughness=1, subtypes=("Human", "Soldier"))  # Rally at the Hornburg, vanilla
TREASURE_TOKEN_CARD_DEF = CardDef("Treasure", CardType.ARTIFACT, None, EffectId.TREASURE_TOKEN, subtypes=("Treasure",))  # {T},Sac: add one mana of any color
BIRD_ILLUSION_TOKEN_CARD_DEF = CardDef("Bird Illusion", CardType.CREATURE, None, EffectId.BIRD_ILLUSION_TOKEN, power=1, toughness=1, subtypes=("Bird", "Illusion"))  # flying, Murmuring Mystic
# --- G8 tokens ---
SAMURAI_TOKEN_CARD_DEF = CardDef("Samurai", CardType.CREATURE, None, EffectId.SAMURAI_TOKEN, power=2, toughness=2, subtypes=("Samurai",))  # vigilance, Experimental Synthesizer
MAP_TOKEN_CARD_DEF = CardDef("Map", CardType.ARTIFACT, None, EffectId.MAP_TOKEN, ability_cost={"generic": 1}, subtypes=("Map",))  # {1},{T},Sac: target creature explores
# --- G12 tokens ---
SKELETON_TOKEN_CARD_DEF = CardDef("Skeleton", CardType.CREATURE, None, EffectId.SKELETON_TOKEN, power=4, toughness=1, subtypes=("Skeleton",))  # menace, Undercity Catacombs


def activate_map_sac(state, permanent):
    """{1}, {T}, Sacrifice this token: a target creature you control
    explores. The target is chosen first (602.2b; hexproof-aware, and the
    registry's extra_legal needs one to exist), then the {1}, {T} and the
    sacrifice are paid, and the explore waits on the stack, fizzling if the
    target has left."""
    add_cast_cost(state, lambda s, done: (sacrifice_to_graveyard(s, permanent), done(s)))  # dies-trigger (Gixian Infiltrator)

    def _on_chosen(state, choice):
        name, slot = choice
        captured = next((p for p in state.battlefield if p.card_def.name == name and p.slot == slot), None)

        def _effect(st):
            if captured is not None and any(captured is p for p in st.battlefield):
                resolution.explore(st, captured)
            else:
                st.record_event("fizzle", card=permanent.card_def, controller=st.active_idx)  # record only (608.2b)

        push_ability_to_stack(state, permanent.card_def, _effect,
                              targets=() if captured is None else (("creature", captured),), source=permanent)

    from .stats import can_be_targeted
    idx = state.active_idx
    resolution.begin_choose_permanent(
        state, lambda p: p.card_type == CardType.CREATURE and can_be_targeted(state, p, idx), _on_chosen)
