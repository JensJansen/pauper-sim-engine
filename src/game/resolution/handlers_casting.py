"""Casting-adjacent resolutions: which graveyard copy is cast/activated
(Flashback/Escape), "may" choices around a cast (Delver's reveal, copy,
cast-without-paying), a spell's mode/X/Delve-amount/mana-color choices,
gate-free mana sub-decisions (Saruli-style tap-then-choose-color), "may pay
`cost`" prompts (Spell Pierce/Ward), and Madness's cast-or-graveyard
decision. Each "may" decision made as something resolves is a choice
event in the public game record (game.record.CHOICES), True when taken."""

from .. import registry
from ..cards import CardType
from ..effects.shared import tap_for_cost
from ._core import begin_resolution, complete_resolution, run_decision_callback


def begin_choose_cast_copy(state, name, on_complete):
    """WHICH physical copy of `name` in your own graveyard is being cast (or
    having its graveyard ability activated) -- Flashback/Escape/graveyard-
    ability. Real Magic 601.2a: the object being cast is chosen when the
    spell is announced, before costs are paid, so with two same-named cards
    it's a real player choice (e.g. it decides which copy a Rooftop Percher
    trigger still finds legal).

    Mandatory -- no decline. A distinct kind rather than reusing
    choose_graveyard_card, whose decline machinery would be permanently-
    illegal noise here; POINTER-only, adding zero fixed action rows.

    Always the caster's own graveyard. on_complete receives the exact
    chosen CardInstance. Callers only open this when 2+ copies exist; with
    one copy drl_env._actions_cast_altzone._graveyard_instance resolves it
    directly."""
    begin_resolution(state, "choose_cast_copy", on_complete, name=name)


def choose_cast_copy_options(state):
    """The matching graveyard INSTANCES themselves, not names -- tells
    same-named copies apart. No dedup, no sort: drl_env.action_bridge
    masks/executes by object identity."""
    pending = state.pending_resolution
    return [c for c in state.graveyard if c.name == pending["name"]]


def execute_choose_cast_copy_option(state, card):
    """`card` is the exact chosen graveyard CardInstance; the on_complete
    consumer pays costs and resolves using that exact object."""
    complete_resolution(state, card)


def begin_may_reveal(state, permanent, revealed_card):
    """Delver of Secrets' "You may reveal that card": the top card of the
    library, which its controller has just looked at. Two drl_env actions --
    "Reveal top card" / "Don't reveal top card" -- back it, whatever the
    card is: revealing one that is no instant or sorcery is legal, and only
    shows it. revealed_card: that top card (a CardDef); the look is the
    public game record's (game.record)."""
    state.record_event("look", owner=state.active_idx, looker=state.active_idx, cards=[revealed_card])
    begin_resolution(state, "may_reveal", lambda s: None, permanent=permanent, revealed_card=revealed_card)


def execute_may_reveal(state, do_reveal):
    """Reveal the card (logged); if it is an instant or sorcery card,
    transform the permanent ("If an instant or sorcery card is revealed this
    way, transform this creature")."""
    state.record_event("choice", player=state.active_idx, what="reveal", value=do_reveal)
    pending = state.pending_resolution
    permanent = pending["permanent"]
    revealed = pending["revealed_card"]
    if do_reveal:
        state.log_event("reveal", card=revealed.name, source=(permanent.card_def.name, permanent.slot),
                        from_zone="library", reason="delver")
        state.record_event("reveal", owner=state.active_idx, cards=[revealed], zone="library", reason="effect")
    if do_reveal and revealed.card_type in (CardType.INSTANT, CardType.SORCERY):
        # Flip to the back face; front_card_def is kept so the permanent
        # reverts if it later leaves the battlefield.
        spec = registry.EFFECT_REGISTRY.get(permanent.card_def.effect_id, {}).get("transform", {})
        from_name = permanent.card_def.name
        permanent.flags["transformed"] = True
        back = spec.get("card_def")
        if back is not None:
            permanent.flags["front_card_def"] = permanent.card_def
            permanent.card_def = back
        state.log_event("transform", permanent=(from_name, permanent.slot), to_card=permanent.card_def.name,
                        power=spec.get("power"), toughness=spec.get("toughness"))
    complete_resolution(state)


def begin_may_copy(state, on_complete):
    """A "you may copy this spell" choice (Chain Lightning's rider, after
    {R}{R} has already been paid). on_complete(state, do_copy: bool)."""
    begin_resolution(state, "may_copy", on_complete)


def execute_may_copy(state, do_copy):
    state.record_event("choice", player=state.active_idx, what="copy", value=do_copy)
    complete_resolution(state, do_copy)


def begin_may_cast(state, on_complete, plain=True, prototype=False):
    """A "you may cast this card [without paying its mana cost]" choice --
    Cascade's may-cast of the hit card. drl_env actions -- "Cast (may)"
    (legal if `plain`), "Cast (may, prototyped)" (legal if `prototype`: a
    prototype card cast prototyped, 719.3) and "Decline (may)". The
    caster's own decision (no active_idx flip). on_complete(state, do_cast:
    bool, prototyped: bool)."""
    begin_resolution(state, "may_cast", on_complete, plain=plain, prototype=prototype)


def execute_may_cast(state, do_cast, prototyped=False):
    state.record_event("choice", player=state.active_idx, what="cast", value=do_cast)
    complete_resolution(state, do_cast, prototyped)


def begin_may_tap_or_untap(state, on_complete):
    """Sewer-veillance Cam's "you may tap or untap target creature", chosen
    as the ability resolves (608.2d), its target chosen already. Two drl_env
    actions -- "Toggle target (tap or untap)" (of tapping and untapping, one
    always changes nothing, so this is the one that changes it) / "Leave
    target as it is" -- neither starting "Tap", which reads as a mana
    source's row. on_complete(state, do_it: bool)."""
    begin_resolution(state, "may_tap_or_untap", on_complete)


def execute_may_tap_or_untap(state, do_it):
    state.record_event("choice", player=state.active_idx, what="tap_or_untap", value=do_it)
    complete_resolution(state, do_it)


def begin_choose_a_color(state, on_complete):
    """"Choose a color" (Utopia Sprawl's "as this Aura enters"): the deciding
    player picks one of the five colors -- never colorless. "Choose color:
    <c>" drl_env buttons. on_complete(state, color)."""
    begin_resolution(state, "choose_a_color", on_complete)


def execute_choose_a_color(state, color):
    state.record_event("choice", player=state.active_idx, what="color", value=color)
    complete_resolution(state, color)


CHOOSABLE_CARD_TYPES = ("creature", "land")  # every "choose a card type" any card asks (Winding Way)


def begin_choose_card_type(state, on_complete):
    """"Choose creature or land" (Winding Way): an instruction followed on
    resolution (608.2c), not a mode. "Choose type: <type>" drl_env buttons.
    on_complete(state, CardType)."""
    begin_resolution(state, "choose_card_type", on_complete)


def execute_choose_card_type(state, type_name):
    """`type_name`: one of CHOOSABLE_CARD_TYPES."""
    state.record_event("choice", player=state.active_idx, what="card_type", value=type_name)
    complete_resolution(state, CardType[type_name.upper()])


def begin_choose_cast_mode(state, card_def, modes, on_complete):
    """A modal spell's mode choice (601.2b: chosen as the spell is cast,
    before its total cost is calculated) -- shared "Mode 1".."Mode 5"
    drl_env buttons, capped per-card by len(modes). Covers both cast_modes
    (Goblin Bushwhacker: no X) and x_cast_modes (Nyxborn Hydra: mode chosen first,
    X chosen next via begin_choose_cast_x). modes: tuple of
    (extra_legal_or_None, afford_check) pairs, one per mode in registry
    order -- afford_check(state) -> bool reports whether that mode is
    currently payable. on_complete(state, mode_index) fires with the chosen
    zero-based index."""
    begin_resolution(state, "choose_cast_mode", on_complete, card_def=card_def, modes=modes)


def choose_cast_mode_options(state):
    return list(range(len(state.pending_resolution["modes"])))


def execute_choose_cast_mode_option(state, mode_index):
    complete_resolution(state, mode_index)


def begin_choose_cast_x(state, base_cost, max_x, on_complete):
    """An X-cost spell's X value (601.2b: determined before 601.2f's
    total-cost step) -- shared "X=0".."X=10" drl_env buttons, capped
    per-card/mode by max_x. base_cost is this mode's cost before X's
    generic is added; each shared button computes base_cost+n to check
    affordability. X itself has no limit (107.3a): picking max_x while a
    larger X is payable asks again for the rest, and the picks add up
    (X=10 then X=3 is 13). on_complete(state, x) fires with the chosen X."""
    from ..mana import plan_payment  # call-time import -- mana imports resolution

    def _picked(state, x):
        cost = {**base_cost, "generic": base_cost.get("generic", 0) + x}
        if x == max_x and plan_payment(state, {**cost, "generic": cost["generic"] + 1}) is not None:
            begin_choose_cast_x(state, cost, max_x, lambda s, more: on_complete(s, x + more))
        else:
            on_complete(state, x)

    begin_resolution(state, "choose_cast_x", _picked, base_cost=base_cost, max_x=max_x)


def choose_cast_x_options(state):
    return list(range(state.pending_resolution["max_x"] + 1))


def execute_choose_cast_x_option(state, x):
    complete_resolution(state, x)


def begin_choose_delve_amount(state, card_def, max_n, on_complete):
    """Delve's exile-amount choice (702.66) -- shared "Delve 0".."Delve 6"
    drl_env buttons, capped per-card by max_n. Opens before the exile
    sub-cost (begin_exile_n_from_graveyard) and the reduced-cost payment,
    matching real sequencing. card_def lets each button check both
    graveyard size and the reduced cost's affordability. on_complete(state,
    n) fires with the chosen amount."""
    begin_resolution(state, "choose_delve_amount", on_complete, card_def=card_def, max_n=max_n)


def choose_delve_amount_options(state):
    return list(range(state.pending_resolution["max_n"] + 1))


def execute_choose_delve_amount_option(state, n):
    complete_resolution(state, n)


def begin_mana_subdecision(state, source):
    """Opens a gate-free mana ability's own multi-step choice (currently:
    Saruli Caretaker's "tap another creature, then choose a color") --
    deliberately NOT begin_resolution/state.pending_resolution (a single
    slot that would be clobbered; see state.mana_subdecision's docstring)."""
    state.mana_subdecision = {
        # owner: the seat opening this. A subdecision claims exclusive priority
        # -- see GameState.active_mana_subdecision.
        "stage": "choose_target", "source": source, "target": None,
        "owner": state.active_idx,
    }
    state.log_event("mana_subdecision_begin", source=(source.card_def.name, source.slot))


def begin_mana_source_choice(state, candidates, color_choice):
    """Opens the "which permanent do you tap?" stage of a mana ability: the player chose "Tap <name> [for <color>]" and
    several NON-interchangeable permanents of that name could pay it (e.g. a Forest carrying Utopia Sprawl and a plain
    one), so the choice is real (rule 605.3: the player chooses which permanent's ability to activate). Like Saruli's
    target stage it lives in mana_subdecision, not pending_resolution (a single slot that may already hold an open
    payment), and claims exclusive priority; the pointer head picks among `candidates`."""
    state.mana_subdecision = {
        "stage": "choose_source", "candidates": list(candidates), "color": color_choice, "owner": state.active_idx,
    }
    state.log_event("mana_subdecision_begin", source=(candidates[0].card_def.name, None))


def execute_mana_source_choice(state, source):
    """Taps the chosen permanent for the color picked earlier and closes the stage."""
    from ..mana import activate_mana_source  # call-time import -- mana imports resolution

    sub = state.mana_subdecision
    state.mana_subdecision = None
    state.log_event("mana_subdecision_source", source=(source.card_def.name, source.slot))
    activate_mana_source(state, source, sub["color"])


def execute_mana_subdecision_target(state, target):
    """Records the chosen tap target, then opens the shared choose_color
    stage with Saruli's completion bound: tap the target, then produce mana
    from the resolved source."""
    from ..mana import activate_mana_source, mana_output  # call-time import -- mana imports resolution

    sub = state.mana_subdecision
    sub["target"] = target
    source = sub["source"]
    state.log_event("mana_subdecision_target", target=(target.card_def.name, target.slot))

    def can_produce(state, color):
        # mana_output raises for an out-of-set color on a "flexible" source.
        try:
            mana_output(source, state, color)
        except ValueError:
            return False
        return True

    def on_choose_color(state, color):
        # tap_for_cost logs the target's own tap event (source's tap is
        # logged separately by activate_mana_source). The record stores it
        # with reason "cost", inside a payment too (game.record).
        tap_for_cost(state, target, record_reason="cost")
        activate_mana_source(state, source, color)

    begin_mana_color_choice(state, can_produce, on_choose_color)


def begin_mana_color_choice(state, can_produce, on_choose_color):
    """Opens (or re-opens, mutating in place) the one part of a gate-free
    mana ability's multi-step choice that's identical across every such
    ability: offer a small set of colors, then run a completion once one's
    picked. A mana filter can open straight into this with no prior stage;
    Saruli's choose_target stage feeds into it -- neither needs to know the
    other exists.

    can_produce(state, color) -> bool: is this color currently offerable.
    on_choose_color(state, color) -> None: producing/converting mana and any
    other completion side effect, bound as a closure over whatever context
    the caller needs."""
    sub = state.mana_subdecision
    if sub is None:
        # A filter opens straight into this stage with no prior one, so this is
        # also an OPEN site and must stamp the owner.
        sub = {"owner": state.active_idx}
        state.mana_subdecision = sub
    sub["stage"] = "choose_color"
    sub["can_produce"] = can_produce
    sub["on_choose_color"] = on_choose_color


def execute_mana_subdecision_color(state, color):
    """Closes the sub-decision, then runs whichever completion its caller
    bound (see begin_mana_color_choice)."""
    sub = state.mana_subdecision
    on_choose_color = sub["on_choose_color"]
    state.mana_subdecision = None
    state.log_event("mana_subdecision_complete", color=color)
    on_choose_color(state, color)


def begin_pay_unless(state, payer_idx, cost, on_result):
    """A "player may pay `cost` to decide an outcome" prompt. `cost` is a mana
    cost dict ({"generic": 2} for Spell Pierce / Ward; {"B": 1} for Nihil
    Spellbomb's "you may pay {B}"). `payer_idx` decides whether to pay:
    active_idx is flipped to them and restored once decided. Backed by two
    drl_env actions -- "Pay (unless)" (only when affordable) and "Don't pay
    (unless)"; the mana routes through begin_pay_cost. on_result(state,
    paid: bool) fires with the outcome."""
    original = state.active_idx
    state.active_idx = payer_idx
    begin_resolution(state, "pay_unless", None, cost=cost, on_result=on_result, original_idx=original)


def pay_unless_pay(state):
    """The payer chose to pay: hand off to begin_pay_cost (active_idx stays
    on the payer so they tap their own sources); once paid, restore
    active_idx and report paid=True.

    counts_as_cast=False: this pays for an outcome of something ALREADY on
    the stack (Ward's tax, Spell Pierce's counter-unless) -- it never
    reaches push_to_stack itself, so counting it against
    state.casting_depth (see that field's own docstring) would leak the
    counter and permanently suppress state-based-action checks for the
    rest of the game.

    The public game record (game.record) gets the decision, either way, as
    a "pay" choice: what paid for it is its paid_with (declined, nothing)."""
    from ..mana import begin_pay_cost  # call-time import -- mana imports resolution, avoiding a load cycle

    pending = state.pending_resolution
    cost, on_result, original = pending["cost"], pending["on_result"], pending["original_idx"]
    state.pending_resolution = None

    def _paid(state):
        state.record_event("choice", player=state.active_idx, what="pay", value=True)
        state.active_idx = original
        on_result(state, True)

    begin_pay_cost(state, cost, on_complete=_paid, counts_as_cast=False)


def pay_unless_decline(state):
    pending = state.pending_resolution
    on_result, original = pending["on_result"], pending["original_idx"]
    state.pending_resolution = None
    state.record_event("choice", player=state.active_idx, what="pay", value=False)
    state.active_idx = original
    run_decision_callback(state, on_result, False)


def _remove_one_from_exile(state, card_def):
    """First state.exile entry for this exact card_def object. CardDefs are
    interned per name, so identity comparison correctly matches a copy of
    this card."""
    entry = next(e for e in state.exile if e[0] is card_def)
    state.exile.remove(entry)


def begin_madness_decision(state, card_def, on_complete):
    """A qualifying card was just exiled by a discard (see
    execute_discard_option) -- offer "cast it for its madness cost" or
    "let it go to the graveyard." Only ever entered via the trigger-queue
    drain in game/effects/triggers.py, once the discard's enclosing action
    is fully done -- never mid-discard."""
    begin_resolution(state, "madness_decision", on_complete, card_def=card_def)


def madness_decision_options(state):
    return ["cast", "decline"]


def execute_madness_decline(state):
    state.record_event("choice", player=state.active_idx, what="cast", value=False)
    pending = state.pending_resolution
    card_def = pending["card_def"]
    _remove_one_from_exile(state, card_def)
    state.move_card(card_def, state.graveyard)
    state.log_event("zone_move", card=card_def.name, from_zone="exile", to_zone="graveyard", reason="madness_decline")
    state.record_event("move", card=card_def, owner=state.active_idx, from_zone="exile", to_zone="graveyard",
                       reason="madness")
    complete_resolution(state)


# "cast" isn't handled here -- paying the madness cost needs
# game.mana.begin_pay_cost, which this module can't import (see the
# module docstring) -- see game.effects.madness_and_plot.execute_madness_cast.
