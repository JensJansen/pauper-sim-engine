"""Mana production: native/flexible tap abilities, Saruli-Caretaker-shaped
extra-cost ("tap another creature") sources, and mana filters (Conduit
Pylons/Barrels of Blasting Jelly/Chromatic Star).

None of these carry a _pending_gate (605.1a/605.3b: a mana ability never
uses the stack or requires priority), except the shared choose_color
mana_subdecision buttons, which are pending-kind-gated. That is what makes CR 601.2f work: a mana ability stays legal
during an open payment, the normal way mana gets produced under
cast-then-pay.

Two rules cut across every entry point here:
  _mana_timing_legal   WHEN a mana ability may be activated at all -- during a
                       payment (faithful, any phase), or speculatively in the
                       active player's own main phase (AUTHORIZED SIMPLIFICATION D-75, widened by D-41;
                       REPORT.md). Never mid-cast before 601.2f.
  payment_survives     WHETHER this specific activation would leave an open
                       payment finishable (and the spell's own sacrifice-style
                       extra cost still payable: _tap_survives). See game.mana's STRANDING INVARIANT:
                       tapping is not automatically safe, because a color CHOICE
                       collapses to one concrete color.

legal(state)/execute(state) factory pairs build_action_table
(drl_env._actions_table) calls once per matching source."""

import game

from ._actions_common import distinct_copies, extra_cost_holds_without, taps_away, unusable_for_extra_cost

_mana_ability_options_cache = None  # (state, result) -- one legal_action_mask sweep, same lifecycle as this module's other sweep-scoped caches


def _cached_mana_ability_options(state):
    """Memoizes game.mana_ability_options(state) for one legal_action_mask
    sweep, since every "Tap X for <color>" row's legal() calls it."""
    global _mana_ability_options_cache
    if _mana_ability_options_cache is None or _mana_ability_options_cache[0] is not state:
        _mana_ability_options_cache = (state, game.mana_ability_options(state))
    return _mana_ability_options_cache[1]


def _mana_timing_legal(state):
    """WHEN a mana ability may be activated at all. No pending-resolution gate
    (605.1a/605.3b: a mana ability never uses the stack and doesn't require
    priority), so this is purely a phase/payment question.

    Two windows:
      1. a payment is open (game.payment_in_progress) -- CR 601.2f/605.3a,
         fully faithful, legal in EVERY phase. This is the window cast-then-pay
         runs in: announce, then tap for what the cost turned out to be.
      2. SPECULATIVE floating, with nothing to pay for.

    # AUTHORIZED SIMPLIFICATION (D-75; owner-approved 2026-08-17): window 2 is
    # restricted to the active player's own main phase. Real Magic allows
    # floating in any step or phase in which you have priority. The restriction
    # costs very little in practice -- holding mana up is leaving lands
    # UNTAPPED, not floating, and paying for an instant on the opponent's turn
    # goes through window 1 -- so what it actually removes is floating for a
    # mana ability's SIDE EFFECT (Lotus Petal's sacrifice, Wall of Roots'
    # counter) outside a main phase.
    #
    # This subsumes the old `not state.in_cleanup` check that every mana entry
    # point used to carry (its own separate authorized simplification, added
    # 2026-08-10 so floated mana could not dodge the burn signal in cleanup):
    # cleanup is not a main phase, and no payment is open there, so both
    # windows already exclude it (D-75) and the special case is gone.
    #
    # AUTHORIZED SIMPLIFICATION (owner-approved 2026-12-23, tests/oracle/
    # REPORT.md D-41): window 2 is also open while a NON-payment decision of a
    # resolving spell or ability is pending in that main phase (Rakdos
    # Carnarium's return-a-land choice, a scry, a search). Real Magic has no
    # window during a resolution (605.3a: only with priority, or when a payment
    # asks for mana); the owner chose no work on tapping timing.

    Neither window is open mid-cast (game.mid_cast): while a spell's modes, X,
    delve, copy, targets or non-mana costs are being chosen, before its own
    payment. That case has to be refused ahead of the main-phase test rather
    than folded into it, because a cast announced in a main phase is still in
    a main phase while those are chosen."""
    if game.mid_cast(state):
        return False
    return (
        game.payment_in_progress(state)
        or (state.phase in game.turn.SORCERY_SPEED_PHASES and state.active_idx == state.turn_player_idx)
    )


def _payment_survives_after(state, tapped, produced, spent=(), own_ability_tap=None, gone=()):
    """Would a mana action -- `tapped` tapped, `spent` spent from the pool, `produced` made (game.units_after) -- leave
    an open payment finishable (the strand rule)? True when none is open. For a spell or ability with a non-mana cost
    (pending["extra_legal"]: its cost_legal, stamped by game.effects.stack.pay_cast_cost_then) the sources that would
    break it if tapped too (a Lotus Petal that is the only sacrifice fodder) are held back; `gone`: permanents the
    action itself removes. The mana-ability and mana-filter gates call this."""
    pending = state.pending_resolution
    extra = pending.get("extra_legal") if pending is not None and pending["kind"] == "pay_cost" else None
    return any(
        game.payment_survives(state, game.units_after(
            state, tapped=[*tapped, *held_back], spent=spent, produced=produced, own_ability_tap=own_ability_tap))
        for held_back in unusable_for_extra_cost(state, extra, gone=gone))


def _tap_survives(state, source, color):
    """Would tapping `source` for `color` leave an open payment finishable (_payment_survives_after)?"""
    produced = [frozenset({symbol}) for symbol in game.mana_output(source, state, color)]
    gone = [source] if taps_away(state, source) else []
    return _payment_survives_after(state, [source], produced, own_ability_tap=source, gone=gone)


def _mana_ability_legal(name, color):
    """Legal iff SOME permanent named `name` can produce `color` right now (game.mana_ability_options; color=None for
    fixed/tron/count sources), the timing window allows it (_mana_timing_legal), and tapping that permanent leaves an
    open payment still finishable (game.payment_survives). The player chooses which copy to tap, so any one passing is
    enough -- see _mana_ability_execute for how the choice is made.

    No `_pending_gate` attribute, so legal_action_mask always calls this
    regardless of what is pending, which is what makes a mana ability
    legal mid-payment (CR 601.2f)."""
    def legal(state):
        if not _mana_timing_legal(state) or (name, color) not in _cached_mana_ability_options(state):
            return False
        return any(_tap_survives(state, p, color) for p in _cached_mana_sources(state, name, color))
    return legal


def _find_mana_sources(state, name, color):
    """Every available permanent named `name` that can produce `color` now (`color` narrows to the flexible/granted
    source that can make it, e.g. an Abundant Growth land). Every per-permanent gate (tapped -- with the
    mana_no_tap exception, e.g. Wall of Roots; tap-lock; extra-cost availability) is delegated to
    game.tappable_for_mana, the ONE place those gates live -- this function used to re-implement them inline, which
    had silently drifted out of sync with it (missing the mana_no_tap exception fixed there 2026-08-23: mana_ability_
    options correctly listed a tapped Wall of Roots as available, but THIS function's own duplicate tapped-check still
    excluded it, so the actual per-action legal-action mask stayed wrong even after that fix -- a mid-payment strand,
    an all-False mask, a hard crash). Never re-duplicate these gates here again."""
    out = []
    for p in state.battlefield:
        if p.card_def.name != name or not game.tappable_for_mana(state, p):
            continue
        try:
            game.mana_output(p, state, color)  # raises if this p can't produce `color`
        except ValueError:
            continue
        out.append(p)
    return out


def _find_mana_source(state, name, color):
    """The first of _find_mana_sources, or None."""
    sources = _find_mana_sources(state, name, color)
    return sources[0] if sources else None


_mana_source_cache = None  # (state, {(name, color): [Permanent]}) -- one legal_action_mask sweep, same lifecycle as this module's other sweep-scoped caches


def _cached_mana_sources(state, name, color):
    """Memoizes _find_mana_sources per (name, color) for one legal_action_mask sweep, since every row sharing a
    (name, color) pair would otherwise re-scan state.battlefield from scratch."""
    global _mana_source_cache
    if _mana_source_cache is None or _mana_source_cache[0] is not state:
        _mana_source_cache = (state, {})
    cache = _mana_source_cache[1]
    key = (name, color)
    if key not in cache:
        cache[key] = _find_mana_sources(state, name, color)
    return cache[key]


def _mana_ability_execute(name, color):
    """Taps a permanent named `name` for `color`. Copies that would strand an open payment are never candidates. If the
    remaining candidates are all interchangeable (same state, same attachments) the choice cannot matter and the first
    is tapped; otherwise the player picks one (a choose_source mana sub-decision, answered by the pointer head)."""
    def execute(state):
        candidates = [p for p in _find_mana_sources(state, name, color) if _tap_survives(state, p, color)]
        if len(distinct_copies(state, candidates)) == 1:
            game.activate_mana_source(state, candidates[0], color)
        else:
            game.begin_mana_source_choice(state, candidates, color)
    return execute


def _find_mana_extra_source(state, name):
    """Same as _find_mana_source, minus the color-producibility check: for
    a mana_extra_choose source (Saruli Caretaker), the color isn't chosen
    until the second stage of its mana_subdecision, so there's no color to
    check yet. See _mana_subdecision_color_legal for where that check
    lives instead.

    Can't delegate to game.tappable_for_mana like _find_mana_source does:
    that function deliberately EXCLUDES mana_extra_choose sources (this
    function's whole subject). It CAN and does delegate the tapped/
    summoning-lock half to game.mana_tap_gate_open, the same shared
    function tappable_for_mana itself calls -- so this can no longer drift
    out of sync with it the way the old hand-copied version of this same
    condition once did (see mana_tap_gate_open's own docstring for that
    incident)."""
    for p in state.battlefield:
        if p.card_def.name != name or not game.mana_tap_gate_open(state, p):
            continue
        extra = game.EFFECT_REGISTRY.get(p.card_def.effect_id, {}).get("mana_extra_available")
        if extra is not None and not extra(state, p):
            continue
        return p
    return None


def _mana_extra_choose_legal(name):
    """Saruli-Caretaker-shaped mana ability whose additional cost is
    tapping another untapped creature (registry "mana_extra_choose") -- a
    cost choice (601.2h), decided as the first stage of a
    mana_subdecision. No pending-resolution gate: a mana ability is legal
    in any priority window (605.1a/605.3b). Legal iff a source of this
    name is untapped/available and at least one other creature satisfies
    the source's mana_extra_choose predicate. Timing follows the shared
    _mana_timing_legal rule.

    Mid-payment a candidate only counts if tapping it specifically leaves
    the payment finishable (mana_extra_choose_target_safe) -- checked here,
    not only at the target-choice step, because that step takes exclusive
    priority and offers no way back if it finds zero safe targets. One
    safe candidate is enough to activate."""
    def legal(state):
        if not _mana_timing_legal(state):
            return False
        p = _find_mana_extra_source(state, name)
        if p is None:
            return False
        extra_pred = game.EFFECT_REGISTRY.get(p.card_def.effect_id, {}).get("mana_extra_choose")
        if extra_pred is None:
            return False
        return any(
            q is not p and not q.tapped and extra_pred(q) and mana_extra_choose_target_safe(state, q)
            for q in state.battlefield
        )
    return legal


def mana_extra_choose_target_safe(state, target):
    """Would tapping `target` as a mana_extra_choose source's additional
    cost (e.g. Saruli Caretaker's "tap another untapped creature") leave an
    open payment still finishable? `target` loses whatever it could still
    have produced, and one pip of any color arrives once the color stage
    resolves -- a swap, not a gain, which is a real loss if `target` is
    itself a mana source (e.g. Overgrown Battlement). Shared with
    drl_env.action_bridge, which masks the target choice with this same
    predicate."""
    return game.payment_survives(state, game.units_after(
        state, tapped=[target], produced=[game.COLORS]))


def _mana_extra_choose_execute(name):
    """Resolves the specific source permanent now (not deferred): the
    target-choice step must identity-exclude this exact copy, not just any
    creature named `name` (two Saruli Caretakers: tapping the other is
    legal, tapping itself is not). extra_pred is looked up off the
    resolved permanent's card_def.effect_id, not game.CARD_DEFS[name],
    since a token-sourced name has no CARD_DEFS entry."""
    def execute(state):
        p = _find_mana_extra_source(state, name)
        extra_pred = game.EFFECT_REGISTRY[p.card_def.effect_id]["mana_extra_choose"]
        game.begin_mana_subdecision(state, p, extra_pred)
    return execute


def _mana_subdecision_color_legal(color):
    """Shared "Produce <color>" button, reused by every gate-free mana
    ability with a final choose-a-color step (Saruli Caretaker;
    filter_mana cards). Legal only mid the choose_color stage of a
    mana_subdecision, and only if the ability that opened it says this
    color is offerable (state.mana_subdecision["can_produce"]).

    Mid-payment it must additionally not strand that payment: everything
    upstream reasoned optimistically about a color not yet chosen,
    crediting one pip of any offered color, so choosing a color the
    remaining cost cannot use is refused here rather than allowed to
    strand.

    Must also simulate the subdecision's OWN pending tap: a Saruli-shaped
    source's choose_target stage records its target (sub["target"]) but
    deliberately leaves it untapped until a color is actually chosen (see
    execute_mana_subdecision_target) -- so a color choice that finishes
    the subdecision taps that target as a side effect THIS SAME ACTION
    performs, not something already reflected in state. Omitting
    tapped=[target] here let `available_mana_units` keep counting a
    target that was itself a needed mana source (e.g. Overgrown
    Battlement) as still available right up to the moment choosing a
    non-matching color consumed it for nothing, wrongly certifying that
    choice as safe and permanently stranding the payment (production
    crash, 2026-08-24). A filter_mana subdecision has no "target" (its
    source already tapped/paid in its own first stage), hence .get."""
    def legal(state):
        sub = state.active_mana_subdecision
        if not sub["can_produce"](state, color):
            return False
        target = sub.get("target")
        tapped = [target] if target is not None else []
        return game.payment_survives(state, game.units_after(state, tapped=tapped, produced=[{color}]))
    legal._mana_subdecision_gate = "choose_color"
    return legal


def _mana_subdecision_color_execute(color):
    def execute(state):
        game.execute_mana_subdecision_color(state, color)
    return execute


def _find_filter_source(state, name):
    """A usable mana filter named `name` (game.filter_usable: Conduit Pylons /
    Chromatic Star gated by tapped, Barrels of Blasting Jelly by its own
    once-per-turn used_this_turn)."""
    return next((p for p in state.battlefield if p.card_def.name == name and game.filter_usable(state, p)), None)


_filter_source_cache = None  # (state, {name: Permanent or None}) -- one legal_action_mask sweep, same lifecycle as this module's other sweep-scoped caches


def _cached_filter_source(state, name):
    """Memoizes _find_filter_source per source name for one
    legal_action_mask sweep, since every (output_color, input_color) row
    for the same source would otherwise re-scan state.battlefield."""
    global _filter_source_cache
    if _filter_source_cache is None or _filter_source_cache[0] is not state:
        _filter_source_cache = (state, {})
    cache = _filter_source_cache[1]
    if name not in cache:
        cache[name] = _find_filter_source(state, name)
    return cache[name]


def _filter_mana_legal(name, input_color):
    """A mana filter's own activation cost -- "{1}[, {T}]: add one mana of
    any color", the {1} half -- paid immediately, one row per (source,
    input_color). The output half is a separate later choice via the
    shared choose_color mana_subdecision stage (_filter_mana_execute),
    reusing Saruli Caretaker's own machinery. No pending-resolution gate
    (605.1a); never a nested pay_cost for the {1}, since
    state.pending_resolution is a single slot, not a stack. Legal iff the
    timing window allows a mana ability (_mana_timing_legal), an unused
    filter named `name` exists, the pool holds a floating `input_color`
    pip, and converting it away would not strand an open payment
    (_filter_would_strand_payment). Usable mid-payment like any mana
    ability, and counted toward affordability (game.mana.Filter)."""
    def legal(state):
        if not _mana_timing_legal(state) or _cached_filter_source(state, name) is None \
                or state.mana_pool.get(input_color, 0) <= 0:
            return False
        return not _filter_would_strand_payment(state, name, input_color)
    return legal


def _filter_would_strand_payment(state, name, input_color):
    """Would converting one `input_color` pip away right now make an
    already-begun payment (or one about to begin) impossible to finish?

    A filter changes three things -- the input pip is spent, the source is
    tapped, and one pip of an output color arrives -- so this rebuilds the
    unit list as it would be afterward and asks _payment_survives_after,
    rather than reasoning about pool size alone. The source-tapping part
    matters because a filter source (e.g. Conduit Pylons) can also be a
    plain mana source counted toward affordability: filtering with it can
    delete a unit the cast was relying on even though the pool's total size
    is unchanged.

    A filter that sacrifices itself (Chromatic Star) is also refused when it
    is needed for an open payment's non-mana cost (pending["extra_legal"]),
    as _tap_survives does for a Lotus Petal; and, as for a tap, a filter
    whose payment could then only be finished with the mana of that cost's
    only fodder is refused (_payment_survives_after holds it back)."""
    source = _cached_filter_source(state, name)
    if source is None:
        return False
    pending = state.pending_resolution
    extra = pending.get("extra_legal") if pending is not None and pending["kind"] == "pay_cost" else None
    if extra is not None and taps_away(state, source) and not extra_cost_holds_without(state, extra, [source]):
        return True
    output_colors = game.EFFECT_REGISTRY[source.card_def.effect_id]["filter_mana"]["colors"]
    gone = [source] if taps_away(state, source) else []
    return not _payment_survives_after(state, [source], [output_colors], spent=[input_color], gone=gone)


def _filter_mana_execute(name, input_color):
    """Pays the {1} immediately (taps/flags the resolved source, spends the
    chosen input pip), then opens the shared choose_color mana_subdecision
    stage (game.begin_mana_color_choice) for the output half. can_produce/
    on_choose_color read the resolved source's "filter_mana" spec fresh,
    not a closed-over table-build-time value."""
    def execute(state):
        p = _find_filter_source(state, name)
        spec = game.EFFECT_REGISTRY[p.card_def.effect_id]["filter_mana"]
        if spec.get("once_each_turn"):
            p.flags["used_this_turn"] = True
        else:
            p.tapped = True
        game.spend_one_pip(state, input_color)
        state.record_spend(input_color, filtered=True)  # the record: what made this pip pays when the filter's mana does
        state.log_event("mana_spend", color=input_color, toward="filter")
        if spec.get("sacrifice"):  # Chromatic Star: the sacrifice is part of the cost (its dies-trigger queues)
            game.effects.state_based.sacrifice_to_graveyard(state, p)

        colors = spec["colors"]

        def can_produce(state, color):
            return color in colors

        def on_choose_color(state, color):
            # taggable=False: a filter's output is a deliberate pool->pool
            # conversion, never reflexive tapping -- must not be tagged as
            # single-pip production even though it's exactly 1 symbol. See
            # PlayerState.mana_pool_single_pip's own docstring.
            #
            # KNOWN, OWNER-APPROVED GAP (2026-08): because game.spend_one_pip
            # (called on input_color above) drains an UNTAGGED pip of a color
            # before a TAGGED one, a filter can "launder" an already-TAGGED
            # (avoidable) pip into an untagged one -- pay the {1} with a
            # tagged pip (only one floating of that color), then choose the
            # SAME output color here -- for zero pool-size cost, since
            # nothing stops choosing the input color as the output color.
            # That pip's mana-burn tag is erased even though it traces back
            # to an ordinary, avoidable tap. Deliberately left as designed:
            # filters are once-per-turn per source, so the exploitable
            # surface is small, and reward-shaping input here doesn't have
            # to be airtight, only directionally correct. Revisit only if
            # training data shows filter-heavy decks (monster_tron) training
            # differently than their non-filter peers.
            game.float_mana(state, [color], taggable=False)
            state.log_event("mana_tap", permanent=(name, p.slot), mode="filter", produced=[color])
            # The public game record: Barrels' once-each-turn ability doesn't tap; Pylons' and Star's {T} does.
            state.record_event("mana", source=p, produced=[color], tapped=not spec.get("once_each_turn"))

        game.begin_mana_color_choice(state, can_produce, on_choose_color)
    return execute


__all__ = [
    '_find_mana_extra_source',
    '_mana_extra_choose_legal',
    '_mana_extra_choose_execute',
    '_mana_subdecision_color_legal',
    '_mana_subdecision_color_execute',
]
