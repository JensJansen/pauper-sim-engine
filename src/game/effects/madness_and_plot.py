"""Madness ("cast for its madness cost") and Plot ("pay cost, exile instead
of resolving") -- both pay a cost (stack.begin_cast / mana.begin_pay_cost),
which resolution can't import (mana imports resolution), so this
orchestration lives here."""

from .. import mana, registry, resolution
from .stack import begin_cast, push_to_stack


def execute_madness_cast(state):
    """Model chose "cast" for a pending madness_decision: cast the card from
    exile for its madness cost (stack.begin_cast: a targeting madness spell,
    Fiery Temper, chooses its target first and its own resolve pushes; the
    push pays the cost and fires on_cast_trigger), then call the decision's
    on_complete. Captures card_def/on_complete before begin_cast opens its
    own pendings."""
    pending = state.pending_resolution
    card_def = pending["card_def"]
    outer_on_complete = pending["on_complete"]
    madness_spec = registry.EFFECT_REGISTRY[card_def.effect_id]["madness"]
    resolution._remove_one_from_exile(state, card_def)

    def _start(s):
        if madness_spec.get("precast_choice"):
            madness_spec["resolve"](s, card_def)
        else:
            push_to_stack(s, card_def, madness_spec["resolve"], reserves_hand_card=False)

    begin_cast(state, card_def, madness_spec["cost"], _start)
    outer_on_complete(state)


def plot_to_exile(state, card_def):
    """Plot's resolve: pay the plot cost, move hand -> exile with this
    turn's stamp, instead of running the card's real effect."""
    state.hand.remove(card_def)
    state.exile.append((card_def, state.turn_number))
