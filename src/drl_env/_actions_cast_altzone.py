"""Casting from a non-hand zone or for a non-default cost: free alt-costs
(Land Grant), Flashback/Escape (graveyard), Plot (exile), and Omen/
Prototype (a second cast option for the same hand card, its own cost).
Split out of drl_env._actions_cast, which covers plain hand casts plus
play-land/activate/forestcycle/impulse. Each function is a legal(state)/
execute(state) factory pair build_action_table calls once per matching
card."""

import game

from ._actions_common import _GATE_NO_PENDING, _hand_count_available, cast_cost_legal, payable_keeping_extra_cost


def _alt_cast_legal(name, extra_legal, speed):
    """Free alt-cost (e.g. Land Grant): no mana payment, just extra_legal.

    Must use _hand_count_available rather than a bare "any copy in hand"
    check: a copy already cast and awaiting resolution on the stack is
    still physically in hand (removal is deferred to its own resolve), so
    a bare existence check would let it be re-cast."""
    def legal(state):
        if state.pending_resolution is not None:
            return False
        if not game.turn.speed_legal(state, speed):
            return False
        if _hand_count_available(state, name) <= 0:
            return False
        return extra_legal(state)
    legal._pending_gate = _GATE_NO_PENDING
    return legal


def _alt_cast_execute(name, resolve):
    """An alt cost has no mana (game.begin_cast with an empty cost): resolve
    runs at once, chooses the targets, records the alt cost itself with
    game.add_cast_cost (Fireblast's two Mountains, Snuff Out's 4 life), and
    pushes to the stack, which pays that cost first (601.2c before 601.2h)."""
    def execute(state):
        card_def = game.CARD_DEFS[name]
        game.begin_cast(state, card_def, None, lambda s: resolve(s, card_def))
    return execute


def _flashback_legal(name, ability_legal, speed, cost=None):
    """Flashback: cast from the graveyard, not hand. speed matches the
    card's normal cast (Flashback follows the same timing as the card).

    cost (optional): a mana cost dict for a flashback with a mana
    component (e.g. Deep Analysis' {1}{U}), checked like a normal cast:
    payable without the sources its cost_legal still needs. Free/sacrifice-only flashbacks leave it None and pay
    entirely inside resolve. Non-mana additional costs (e.g. "pay 3 life")
    are gated by ability_legal instead."""
    def legal(state):
        if state.pending_resolution is not None:
            return False
        if not game.turn.speed_legal(state, speed):
            return False
        if not any(c.name == name for c in state.graveyard):
            return False
        if cost is not None and not payable_keeping_extra_cost(state, cost, cast_cost_legal(name, "flashback")):
            return False
        return ability_legal(state)
    legal._pending_gate = _GATE_NO_PENDING
    return legal


def _graveyard_instance(state, name):
    """Recovers the real graveyard CardInstance for `name`. Execute closures
    only hold a card name (the action table is name-keyed), and unlike hand
    casts (where game.CARD_DEFS[name] IS the object in hand), the graveyard
    holds per-object CardInstances distinct from the interned CardDef -- so
    this is the one place that resolves name to instance.

    Picks the first same-named instance -- correct only when at most one
    copy exists (MTG 400.7: same-named graveyard cards are otherwise
    interchangeable). When 2+ copies exist and the choice is observable,
    the caller _with_chosen_copy asks the player instead and only calls
    here for the no-choice case."""
    inst = next((c for c in state.graveyard if c.name == name), None)
    if inst is None:
        # Should be unreachable: callers already require a same-named graveyard card.
        raise RuntimeError(
            f"_graveyard_instance: no {name!r} in graveyard. "
            f"active_idx={getattr(state, 'active_idx', None)!r} "
            f"turn_number={getattr(state, 'turn_number', None)!r} "
            f"graveyard={[c.name for c in state.graveyard]!r}"
        )
    return inst


def _with_chosen_copy(state, name, proceed):
    """Run `proceed(state, inst)` on the graveyard copy of `name` being cast.

    With 2+ same-named copies, which object is chosen is a real agent
    choice (MTG 601.2a), made before any cost is paid: opens a
    choose_cast_copy pending and continues from its on_complete. With
    exactly one copy it proceeds inline, no choice to make.

    Also called from _actions_cast._graveyard_ability_execute for the same
    identity-recovery need."""
    copies = [c for c in state.graveyard if c.name == name]
    if len(copies) <= 1:
        proceed(state, _graveyard_instance(state, name))
        return
    game.begin_choose_cast_copy(state, name, on_complete=proceed)


def _flashback_execute(name, resolve, cost=None):
    """resolve receives the graveyard CardInstance being cast (not the
    interned CardDef). WHICH copy, when several exist, is the agent's
    choice (_with_chosen_copy)."""
    def execute(state):
        def _proceed(state, inst):
            # Copy chosen (601.2a), then resolve chooses the targets; its
            # push_to_stack pays the mana and any add_cast_cost cost (601.2c-h).
            game.begin_cast(state, inst, cost, lambda s: resolve(s, inst), cast_cost_legal(name, "flashback"))

        _with_chosen_copy(state, name, _proceed)
    return execute


def _plot_legal(name, cost, speed):
    """Plot {cost}: pay it and exile this card from hand (no board presence
    yet) -- legal like a normal cast, against the plot cost instead of
    cast_cost. speed matches the card's normal cast, per Plot's own
    reminder text ("any time you could cast this card")."""
    def legal(state):
        if state.pending_resolution is not None:
            return False
        if not game.turn.speed_legal(state, speed):
            return False
        if not any(c.name == name for c in state.hand):
            return False
        return game.plan_payment(state, cost) is not None
    legal._pending_gate = _GATE_NO_PENDING
    return legal


def _plot_execute(name, cost, resolve):
    def execute(state):
        card_def = game.CARD_DEFS[name]
        # Plotting isn't casting the spell -- on_cast_trigger fires later, from
        # _cast_from_exile_execute, once it's actually cast.
        game.begin_pay_cost(state, cost, on_complete=lambda s: resolve(s, card_def), counts_as_cast=False)
    return execute


def _cast_from_exile_legal(name, extra_legal, speed):
    """Plot's second half: cast a previously-plotted copy without paying
    its mana cost, on any turn after the one it was plotted on. speed
    matches _plot_legal.

    extra_legal: Plot only waives the mana cost, not any other cost a
    card's normal "cast" spec gates on (e.g. a discard additional cost);
    reuses the same cast_spec["extra_legal"] the normal cast path checks."""
    def legal(state):
        if state.pending_resolution is not None:
            return False
        if not game.turn.speed_legal(state, speed):
            return False
        has_plotted = any(
            c.name == name and stamp is not None and stamp < state.turn_number
            for c, stamp in state.exile
        )
        if not has_plotted:
            return False
        return extra_legal is None or extra_legal(state)
    legal._pending_gate = _GATE_NO_PENDING
    return legal


def _cast_from_exile_execute(name, resolve):
    def execute(state):
        card_def = game.CARD_DEFS[name]
        entry = next(
            e for e in state.exile
            if e[0].name == name and e[1] is not None and e[1] < state.turn_number
        )
        state.exile.remove(entry)
        game.on_cast_trigger(state, card_def)
        # Cost was already paid when plotted, so push straight to the stack.
        game.push_to_stack(state, card_def, resolve, reserves_hand_card=False)
    return execute


def _omen_cast_legal(hand_name, cost, speed):
    """Omen (Sagu Wildling's Roost Seek) or Prototype (Boulderbranch Golem):
    a second way to cast the same hand card, as a spell with other
    characteristics and its own cost -- checked against state.hand.
    hand_name is the card's registered name; the spell is a distinct CardDef
    never registered in game.CARD_DEFS."""
    def legal(state):
        if state.pending_resolution is not None:
            return False
        if not game.turn.speed_legal(state, speed):
            return False
        if not any(c.name == hand_name for c in state.hand):
            return False
        return game.plan_payment(state, cost) is not None
    legal._pending_gate = _GATE_NO_PENDING
    return legal


def _omen_cast_execute(hand_name, spell_card_def, cost, resolve):
    """Cast the hand card named `hand_name` as `spell_card_def` (the Omen /
    Prototype characteristics), in 601.2's order like a normal hand cast
    (game.effects.stack.begin_cast; it becomes cast, and its cast triggers
    queue, as it goes on the stack). push_to_stack's `card` is the physical
    hand card: it leaves hand at the push and, if countered, is what goes
    to the graveyard."""
    def execute(state):
        hand_card = next(c for c in state.hand if c.name == hand_name)
        game.begin_cast(state, spell_card_def, cost, lambda s: game.push_to_stack(s, spell_card_def, resolve, card=hand_card))
    return execute


__all__ = [
    '_alt_cast_legal',
    '_alt_cast_execute',
    '_flashback_legal',
    '_graveyard_instance',
    '_with_chosen_copy',
    '_flashback_execute',
    '_plot_legal',
    '_plot_execute',
    '_cast_from_exile_legal',
    '_cast_from_exile_execute',
    '_omen_cast_legal',
    '_omen_cast_execute',
]
