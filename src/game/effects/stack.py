"""The priority stack: push, resolve and finish resolving, and the one
cast-time trigger hook. These functions never inspect what `resolve` does,
so this module doesn't depend on casting.py. triggers.py sits above it
instead.

References registry.EFFECT_REGISTRY only inside function bodies -- see
game/registry.py's docstring for why."""

from .. import registry
from ..cards import CardType
from .shared import shuffle_library


def on_cast_trigger(state, card_def):
    """The spell `card_def` has just become cast (601.2i): queue its own
    "when you cast this spell" trigger (registry "when_cast": Writhing
    Chrysalis) and every "whenever you cast an instant/sorcery" ability
    (Guttersnipe). Queued (state.trigger_queue) rather than run inline;
    game.turn's priority round promotes them above the triggering spell
    once the cast is fully done. Every cast path calls this identically."""
    if registry.EFFECT_REGISTRY.get(card_def.effect_id, {}).get("when_cast") is not None:
        state.log_event("trigger_fired", source=card_def.name, trigger_kind="when_cast", triggering_card=card_def.name)
        state.trigger_queue.append({"type": "when_cast", "card_def": card_def})
    if card_def.card_type not in (CardType.INSTANT, CardType.SORCERY):
        return
    for permanent in state.battlefield:
        trigger = registry.EFFECT_REGISTRY.get(permanent.card_def.effect_id, {}).get("on_cast")
        if trigger is not None:
            state.log_event(
                "trigger_fired", source=(permanent.card_def.name, permanent.slot), trigger_kind="on_cast",
                triggering_card=card_def.name,
            )
            state.trigger_queue.append({"type": "cast_trigger", "card_def": permanent.card_def, "permanent": permanent})


def begin_cast(state, card, cost, then, extra_legal=None, origin=None):
    """Start casting `card` in 601.2's order: `then(state)` runs first and makes the choices of 601.2b-c (targets,
    and anything the card's own resolve settles before the stack); the total cost -- `cost` in mana (601.2g) and any
    non-mana cost the resolve records with add_cast_cost (601.2h) -- is paid only when the spell's push_to_stack is
    reached, which is also where it becomes cast (601.2i: on_cast_trigger). `extra_legal`: the precondition of the
    spell's non-mana COST (its registry `cost_legal`), stamped on the open payment (pending["extra_legal"]) so a mana
    source that cost still needs isn't tapped away. Never a target gate: a locked target may be paid with (608.2b).

    Counts as a cast from here (state.casting_depth), so no state-based actions run between the target pick and the
    payment, and game.mana.mid_cast() holds -- no mana ability -- until the payment opens (601.2g).

    `origin`: the zone the card is cast from when that isn't its owner's hand (a madness or cascade cast: "exile";
    an impulse cast, which detours the card through hand: "exile"), for the public game record's cast event
    (push_to_stack, game.record). Changes nothing else."""
    state.cast_in_flight = {"card": card, "cost": dict(cost or {}), "extra_legal": extra_legal, "paid": False,
                            "origin": origin}
    state.casting_depth += 1
    then(state)


def begin_activation(state, cost, then, reserved=(), cost_legal=None):
    """Start activating a non-mana ability in 602.2b's order, which is 601.2b-i's: `then(state)` runs first and makes
    the choices of 601.2b-c (targets); the mana `cost` (601.2g) and the non-mana cost the ability records with
    add_cast_cost (601.2h: {T}, a sacrifice, returning a Forest) are paid only when its push_to_stack is reached,
    which is where it becomes activated. `reserved`: permanents whose {T} is part of the cost, so none of them taps
    for the mana (begin_pay_cost). `cost_legal`: the non-mana cost's precondition (Makeshift Munitions' fodder),
    stamped on the payment like a spell's extra_legal. Never a target gate: a locked target may still be paid with,
    and the ability then fizzles (608.2b).

    Counts as casting from here (state.casting_depth), exactly as begin_cast does."""
    state.cast_in_flight = {"card": None, "cost": dict(cost or {}), "extra_legal": cost_legal, "paid": False,
                            "ability": True, "reserved": tuple(reserved)}
    state.casting_depth += 1
    then(state)


def add_cast_cost(state, pay):
    """Record the non-mana cost of the spell being cast or the ability being activated (601.2h: sacrifice, life, exile
    from graveyard, {T}): `pay(state, done)` runs after its mana is paid and calls `done(state)` once paid; the spell
    or ability then goes on the stack. One slot: an ability with several non-mana costs records one `pay` that pays
    them all. A no-op outside begin_cast / begin_activation."""
    if state.cast_in_flight is not None:
        state.cast_in_flight["extra_cost"] = pay


def pay_cast_cost_then(state, then):
    """Pay the mana of the spell being cast (or the ability being activated) now, if not yet paid, then run
    `then(state)` -- at once when there is no cast in flight or it is already paid. Called by push_to_stack, and by
    the shared sacrifice-cost helpers (resolution.begin_sacrifice, black_cards._sac_artifact_or_creature) so mana
    (601.2g) comes before a sacrifice (601.2h): the land that tapped for Crop Rotation may then be the land it
    sacrifices."""
    cast = state.cast_in_flight
    if cast is None or cast["paid"]:
        then(state)
        return
    cast["paid"] = True
    if not any(cast["cost"].values()):
        then(state)
        return
    from .. import mana
    mana.begin_pay_cost(state, cast["cost"], on_complete=then, counts_as_cast=False, reserved=cast.get("reserved", ()))
    pending = state.pending_resolution
    if cast["extra_legal"] is not None and pending is not None and pending["kind"] == "pay_cost" and pending["on_complete"] is then:
        pending["extra_legal"] = cast["extra_legal"]


def push_to_stack(state, card_def, resolve, reserves_hand_card=True, is_spell=True, exiles_on_resolve=False, targets=(),
                  is_copy=False, card=None, from_zone=None, triggered=False, source=None, spell_type=None):
    """Defer `resolve(state, card_def)` onto state.stack, giving both
    players a priority window before it resolves. Pushed only once the
    cost is fully paid: for a cast begun with begin_cast or an activation
    begun with begin_activation (targets already chosen), reaching here
    opens the mana payment, then any add_cast_cost cost, and only then
    pushes -- calling on_cast_trigger for a spell. A spell's push
    completes only a cast, an ability's only an activation.

    targets: this entry's declared targets, a tuple of tagged descriptors
    (empty for a non-targeted push). Targets are public (601.2c), so every
    push with a chosen target passes it here (D-83):
      ("player", seat_idx)              -- capture_any_target's player case, begin_choose_target_player's pick
      ("creature", permanent)           -- a permanent of any type: capture_any_target's permanent case, Masked
                                           Vandal's artifact or enchantment, the Map token's creature
      ("graveyard_card", card_instance) -- a graveyard card: begin_choose_up_to_graveyard's picks, Dread Return's
                                           and Pulse of Murasa's begin_choose_graveyard_card pick
      ("stack_entry", other_entry)      -- begin_choose_stack_target's pick
    Consumed by rl.model.features.build_token_set to surface "what is
    currently being targeted" to the agent, and by the public game record's
    cast and ability events (game.record); never read by resolution logic
    itself.

    A card cast from hand leaves it here, as it goes on the stack (below); one
    cast from another zone has already left that zone, but for a cascade hit
    (colorless_cards.maelstrom_colossus_cascade): its cast's "leave"
    (cast_in_flight), run here once the costs are paid, moves it from exile
    into hand for the removal below. So no hand count subtracts the stack: a
    same-named card still in hand is another copy.

    reserves_hand_card=False when the card isn't awaiting removal from the
    caster's hand: Flashback/reanimate, Escape, Plot/Adventure/Madness
    cast-from-exile, a copy, or a promoted trigger.

    card: the physical card when the spell has other characteristics than
    the card (an Omen spell, Roost Seek for Sagu Wildling; a Prototype):
    `card_def` is the spell, `card` what leaves hand and, if countered, goes
    to the graveyard. Defaults to `card_def`.

    spell_type: the spell's card type when it is not `card_def`'s: an
    Aura's, for a creature card cast bestowed (702.103b). Kept on the entry
    as "card_type", which anything asking what kind of spell is on the
    stack reads (Spell Pierce, Dispel).

    Records active_idx as the entry's controller since a priority round can
    flip active_idx before this resolves; resolve_top_of_stack restores it.

    The public game record (game.record) gets the push as a "cast" (a spell:
    the card, where it was cast from, its targets) or an "ability" event,
    either one carrying in paid_with what was tapped or sacrificed to pay for
    it since its casting or activation began (the record's Payments).
    from_zone: the zone a spell is cast from when nothing else says --
    one that detours through hand (an impulse cast) or skips begin_cast
    (a Plot cast); otherwise begin_cast's origin, else hand when the card
    leaves hand here, else a graveyard for flashback (exiles_on_resolve),
    else none (a copy). triggered=True: this is a triggered ability being
    put on the stack, not an activated one (the record's "ability" event
    tells them apart; nothing else reads it). source: the permanent whose
    ability this is, when it is one, for the record's ability event (its
    slot tells two same-named permanents apart); nothing else reads it.

    The real "becomes cast"/"becomes activated" commit point (601.2i/
    602.2b), so this is where state.casting_depth's matching decrement
    lands (floored at 0 -- a promoted TRIGGER also reaches this function,
    with no begin_pay_cost of its own behind it, but triggers only ever
    promote while pending_resolution is None (game.effects.triggers.
    promote_triggers_to_stack), which a cast in progress never is, so the
    two calls can't collide; the floor is just a backstop, not load-bearing
    for a real trigger call)."""
    cast = state.cast_in_flight
    completing = None  # the cast or activation this push completes, if one is in flight
    if cast is not None and is_spell != cast.get("ability", False):
        completing = cast

        def _again(s):
            push_to_stack(s, card_def, resolve, reserves_hand_card, is_spell, exiles_on_resolve, targets, is_copy, card,
                          from_zone, triggered, source, spell_type)
        if not cast["paid"]:
            cast["targets"] = tuple(targets)  # chosen already, though not on the stack until paid for (601.2c)
            pay_cast_cost_then(state, _again)
            return
        pay = cast.pop("extra_cost", None)
        if pay is not None:
            pay(state, _again)
            return
        state.cast_in_flight = None
        leave = cast.pop("leave", None)
        if leave is not None:
            leave(state)  # the card leaves its zone only now (a cascade hit: exile; above)
        if is_spell:
            on_cast_trigger(state, cast["card"])
    if state.casting_depth > 0:
        state.casting_depth -= 1
    entry = {
        "card_def": card_def, "resolve": resolve, "controller": state.active_idx,
        "is_spell": is_spell,
        "card_type": spell_type or card_def.card_type,
        # Flashback (702.34): exiled on resolve, not put into the graveyard.
        "exiles_on_resolve": exiles_on_resolve,
        "targets": tuple(targets),
        # A copy of a spell (Chain Lightning's) is no card: countered, it ceases to exist (707.10a).
        "is_copy": is_copy,
        "card": card if card is not None else card_def,
    }
    state.stack.append(entry)
    # A Ward trigger (casting._maybe_trigger_ward) queued as this object's
    # targets were chosen, before the object existed, counters "it": this
    # entry, wherever later triggers land between the two (D-58). Every
    # targeting object is pushed right after its targets are chosen, so the
    # unlinked Ward triggers are its own.
    for pl in state.players:
        for t in pl.trigger_queue:
            if t["type"] == "ward" and t["countering"] is None:
                t["countering"] = entry
    # A cast spell leaves hand the instant it goes on the stack and never
    # re-enters it -- prevents casting a second copy while this one still
    # sits on the stack. reserves_hand_card=False has already left its
    # origin zone, so there's nothing to remove here.
    held = card if card is not None else card_def
    from_hand = reserves_hand_card and held in state.hand
    if from_hand:
        state.hand.remove(held)
    # Only a spell is a card leaving hand for the stack; an ability
    # (is_spell=False) leaves its source card where it is -- no zone_move.
    if is_spell:
        state.log_event(
            "zone_move", card=card_def.name, from_zone="hand" if reserves_hand_card else None,
            to_zone="stack", controller=state.active_idx,
        )
        origin = from_zone or (completing or {}).get("origin")
        if origin is None and not is_copy:
            origin = "hand" if from_hand else ("graveyard" if exiles_on_resolve else None)
        state.record_event("cast", card=held, spell=card_def if card is not None else None,
                           controller=state.active_idx, from_zone=origin, targets=targets, copy=is_copy)
    else:
        state.record_event("ability", card=card_def, controller=state.active_idx, targets=targets,
                           triggered=triggered, source=source)


def push_ability_to_stack(state, source_card_def, effect, targets=(), source=None):
    """Put a non-mana ability's effect on the stack (mana abilities alone
    skip the stack). `source_card_def` labels the entry; `effect(state)`
    runs on resolution. Its targets are already chosen, and passed as
    push_to_stack's `targets`; inside an activation (begin_activation) this
    pays the mana, then any add_cast_cost cost, then pushes (push_to_stack).
    Never reserves a hand card; is_spell=False (an ability isn't a legal
    counterspell target). source: the permanent whose ability it is, if
    any (push_to_stack's)."""
    push_to_stack(state, source_card_def, lambda st, cd: effect(st), reserves_hand_card=False, is_spell=False,
                  targets=targets, source=source)


def counter_spell(state, entry):
    """Counter a spell or ability (701.6a): remove its entry from the stack
    so it never resolves. A countered spell's card goes to its owner's
    graveyard -- whichever zone it was cast from (hand, or exile/graveyard
    for madness, Plot, Escape), since it left that zone as it was cast (a
    copy of it still in hand is another card, D-54). A flashback spell is
    exiled instead, and a copy ceases to exist. A countered ability just
    leaves the stack, its source staying where it is (Ward countering Quirion
    Ranger's ability, D-57). No-op if the entry already left the stack.
    Returns True iff it actually countered something."""
    if not any(e is entry for e in state.stack):
        return False
    cd = entry.get("card", entry["card_def"])  # the physical card (an Omen / Prototype spell's own card)
    controller = state.players[entry["controller"]]
    state.record_event("countered", card=cd, controller=entry["controller"], slot=entry)
    state.stack[:] = [e for e in state.stack if e is not entry]  # by identity: two identical spells are equal dicts
    if entry.get("is_spell") and not entry.get("is_copy"):
        if entry.get("exiles_on_resolve"):
            controller.put_in_exile(cd)  # flashback: exiled whenever it leaves the stack (702.34a)
            state.record_event("move", card=cd, owner=entry["controller"], from_zone="stack", to_zone="exile",
                               reason="countered")
        else:
            state.move_card(cd, controller.graveyard)
            state.record_event("move", card=cd, owner=entry["controller"], from_zone="stack", to_zone="graveyard",
                               reason="countered")
    state.log_event("countered", card=cd.name, controller=entry["controller"])
    return True


def resolve_top_of_stack(state):
    """Resolve the most recently pushed spell or ability (LIFO). Called once
    per "Pass" while state.stack is non-empty, never automatically.

    Restores active_idx to this entry's own controller before resolving,
    since by the time all players have passed in a row, active_idx may be
    sitting on whoever passed last.

    An instant, sorcery or ability stays on the stack while it resolves,
    through every decision its resolution opens, and leaves only at the end
    (608.2n, finish_resolution). A permanent spell leaves at once, as it
    becomes the permanent (608.3)."""
    finish_resolution(state)  # one whose last decision a caller answered outside game.turn's priority round
    if state.resolving_entry is not None:
        raise RuntimeError(
            f"resolve_top_of_stack: {state.resolving_entry['card_def'].name!r} is still resolving -- answer its "
            f"open {state.pending_resolution and state.pending_resolution['kind']!r} decision first"
        )
    entry = state.stack[-1]
    state.active_idx = entry["controller"]
    # Logged as the resolution starts; where the card lands is logged (or,
    # for the graveyard, left implied) when it gets there. Only a spell is a
    # card leaving the stack; an ability resolving moves no card. Flashback
    # (702.34) exiles rather than going to the graveyard.
    if entry["is_spell"]:
        if entry.get("exiles_on_resolve"):
            state.log_event("zone_move", card=entry["card_def"].name, from_zone="stack", to_zone="exile", reason="flashback")
        else:
            state.log_event("zone_move", card=entry["card_def"].name, from_zone="stack", reason="resolve")
    state.record_event("resolve", card=entry.get("card", entry["card_def"]), controller=entry["controller"],
                       spell=entry["is_spell"])
    if entry["is_spell"] and entry["card_def"].card_type not in (CardType.INSTANT, CardType.SORCERY):
        state.stack.pop()  # 608.3: a permanent spell leaves the stack as it becomes the permanent
    state.resolving_entry = entry
    # Mark the resolving spell so its own "send this card onward" step
    # treats it as such rather than expecting it in hand. Save/restore so a
    # nested resolution can't strand the outer spell's marker.
    prev_resolving = state.resolving_card
    state.resolving_card = entry["card_def"]
    state.callback_depth += 1  # a decision opening and closing at once inside the resolve doesn't end it
    try:
        entry["resolve"](state, entry["card_def"])
    finally:
        state.resolving_card = prev_resolving
        state.callback_depth -= 1
    if state.callback_depth == 0:
        finish_resolution(state)


def finish_resolution(state):
    """The final part of a resolution (608.2n), once every decision it opened
    has been answered. First its entry's "then", if it has one, runs: the
    resolution's last instruction, which waited for a cast the resolution
    began to be complete (cascade's "Then put all cards exiled this way that
    weren't cast on the bottom", 702.85a); it opens no decision. Then the
    entry leaves the stack -- by identity, since a
    copy it made (Chain Lightning's) or a spell it cast (Cascade's hit) may
    sit above it -- and a spell's card goes where its resolve sent it: its
    owner's graveyard (entry["goes_to"], set by
    discard_from_hand_to_graveyard; the record's move says "fizzle" when
    every target was gone, 608.2b: entry["fizzled"], set by
    game.effects.casting._log_target_fizzle), exile for flashback (702.34a, removed
    from the graveyard at cast), or its owner's library, shuffled, for an
    Omen spell (Roost Seek). A no-op with nothing resolving, or while a
    decision or a cast is still open. Called as the resolve returns
    (resolve_top_of_stack) and as the outermost callback of a closed
    decision returns (game.resolution._core.run_decision_callback), and
    again before every state-based check of game.turn's priority round, so
    the card is in its zone before those checks (704.3)."""
    entry = state.resolving_entry
    if entry is None or state.pending_resolution is not None or state.casting_depth > 0:
        return
    then = entry.pop("then", None)
    if then is not None:
        then(state)
    state.resolving_entry = None
    state.stack[:] = [e for e in state.stack if e is not entry]
    if not entry["is_spell"] or entry.get("is_copy"):
        return
    owner_idx = entry["controller"]  # every card cast here is its caster's own
    owner = state.players[owner_idx]
    if entry.get("exiles_on_resolve"):
        owner.put_in_exile(entry["card_def"])
        state.record_event("move", card=entry["card_def"], owner=owner_idx, from_zone="stack", to_zone="exile",
                           reason="flashback")
    elif entry.get("goes_to") == "graveyard":
        state.move_card(entry["card_def"], owner.graveyard)
        state.record_event("move", card=entry["card_def"], owner=owner_idx, from_zone="stack", to_zone="graveyard",
                           reason="fizzle" if entry.get("fizzled") else "resolve")
    elif entry.get("goes_to") == "library":
        owner.library.append(entry["card"])  # the Omen card itself (Sagu Wildling), not the spell
        state.record_event("move", card=entry["card"], owner=owner_idx, from_zone="stack", to_zone="library",
                           reason="omen")
        shuffle_library(state, owner_idx)
        # The generic stack-resolution log (resolve_top_of_stack) only logs
        # "left the stack," not where it landed -- webapp's replay_engine
        # parks that card in a pending_resolution bucket until a follow-up
        # zone_move claims it (else it's eventually shown in the graveyard).
        # from_zone=None is what that claim matches on; to_zone="library"
        # isn't a rendered pool, so the card correctly just vanishes from
        # view, same as any other hidden-zone card.
        state.log_event("zone_move", card=entry["card"].name, from_zone=None, to_zone="library", reason="omen")
