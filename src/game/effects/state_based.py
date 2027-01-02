"""State-based actions (creature death) and end-of-turn cleanup. Depends on
stats.py for effective toughness and on registry (lazily) to tell a real card
from a token and to read an orphaned Aura's return-to-hand flag."""

from . import stats
from .. import mana, registry, resolution
from ..cards import CardType

HAND_SIZE_LIMIT = 7  # real Magic's own rule; no card in this pool modifies it


def is_token(name):
    """True iff `name` isn't a real card in the decklist registry -- the
    only way to recognize a token, since tokens are never in registry.CARD_DEFS."""
    return name not in registry.CARD_DEFS


def departing_card_def(permanent):
    """The CardDef that goes to another zone when `permanent` leaves the
    battlefield. For a transformed DFC (Insectile Aberration) that's its
    front face (Delver of Secrets) -- a DFC is only its back face while on
    the battlefield (712.6a); also keeps the is-token check honest, since
    the back face's name isn't in registry.CARD_DEFS. For a prototyped
    Boulderbranch Golem it's the normal card (719.4)."""
    return permanent.flags.get("front_card_def", permanent.card_def)


def check_state_based_actions(state):
    """Creature-death check: every creature on either battlefield with
    lethal marked damage, or any deathtouch damage, dies to the graveyard,
    its Auras orphaned; then any Aura whose permanent left some other way (704.5m), and a completed dungeon (704.5t). Collects all dead first, then removes them
    (simultaneous SBA semantics), and checks again until nothing more
    happens (704.3): a lost Aura may have shrunk another creature (Ethereal
    Armor). Also the choke point that logs
    "stats_changed" events for the replay viewer (see _log_stat_changes),
    and, last, where the public game record diffs every permanent's board
    state ("stats" events, game.record).

    Checked only when a player would receive priority (704.3), never partway
    through a resolution: while something resolves (state.resolving_entry,
    from stack.resolve_top_of_stack to stack.finish_resolution, through every
    decision it opens) this does nothing. The card code that calls it after
    its damage (a burn spell, Agony Warp's -0/-3) leaves the creature on the
    battlefield for the rest of the resolution, and game.turn's priority
    round makes the check once the spell is in its graveyard (608.2n):
    Chain Lightning's copy may target the creature it has just dealt lethal
    damage (D-85; owner, 2026-12-25). Combat damage and cleanup check here
    too, with nothing resolving."""
    if state.resolving_entry is not None:
        return
    candidates = [
        p for player in state.players for p in player.battlefield if p.card_type == CardType.CREATURE
    ]
    enchanting_by_target = stats.enchanting_by_target(state) if candidates else {}
    if state.event_log is not None:
        _log_stat_changes(state, candidates, enchanting_by_target)
    # flags["deathtouched"] (set on a deathtouch hit: combat, win_check.deal_damage) implies
    # damage was dealt (704.5h); toughness <= 0 is caught too (0 >= 0).
    dead = [
        p for p in candidates
        if p.damage_marked >= stats.permanent_toughness(state, p, enchanting_auras=enchanting_by_target.get(id(p), ()))
        or p.flags.get("deathtouched")
    ]
    for permanent in dead:
        _destroy_creature(state, permanent)
    orphaned = orphan_unattached_auras(state)  # 704.5m: also catches a non-creature that left some other way
    if dead or orphaned:
        check_state_based_actions(state)  # 704.3: repeat until a check does nothing
        return
    from . import undercity  # lazy: undercity loads after this module
    undercity.remove_completed_dungeons(state)  # 704.5t
    state.record_event("stats")


def _log_stat_changes(state, candidates, enchanting_by_target):
    """Emits a "stats_changed" event for any creature whose effective
    power/toughness differs from what was last logged (cached on
    flags["_logged_pt"]), so the replay viewer shows current stats instead
    of the printed base logged at zone-entry. Caller gates this on
    state.event_log being on, to skip the cost when nothing reads it."""
    for p in candidates:
        auras = enchanting_by_target.get(id(p), ())
        pt = (stats.permanent_power(state, p, enchanting_auras=auras),
              stats.permanent_toughness(state, p, enchanting_auras=auras))
        if p.flags.get("_logged_pt") != pt:
            p.flags["_logged_pt"] = pt
            state.log_event("stats_changed", permanent=(p.card_def.name, p.slot), power=pt[0], toughness=pt[1])


def leave_battlefield(state, player, permanent):
    """Take `permanent` off `player`'s battlefield, every route (dies, exile,
    bounce, sacrifice, a library) -- first recording its last-known power,
    deathtouch and lifelink (flags["last_known_*"]), which an ability
    resolving after it left reads instead (608.2h: Boulderbranch Golem's
    "life equal to its power", a Guttersnipe trigger's damage --
    win_check.deal_damage). Queues its "leaves the battlefield" trigger, if
    it has one, whatever zone it goes to (603.6c; _queue_leave_triggers)."""
    permanent.flags["last_known_power"] = stats.permanent_power(state, permanent)
    permanent.flags["last_known_deathtouch"] = stats.has_keyword(state, permanent, "deathtouch")
    permanent.flags["last_known_lifelink"] = stats.has_keyword(state, permanent, "lifelink")
    permanent.flags.setdefault("owner_idx", stats.controller_idx(state, permanent))
    player.battlefield.remove(permanent)
    _queue_leave_triggers(state, permanent, permanent.flags["owner_idx"], any_zone=True)


def _queue_leave_triggers(state, permanent, owner_idx, any_zone=False):
    """Queue a leaves-the-battlefield triggered ability for a permanent that
    just left the battlefield, for game.turn's priority round to put on the
    stack. No-op unless the card's effect_id has an "ltb_trigger" spec of
    the kind asked for: any_zone=True (leave_battlefield, every route) a
    "leaves the battlefield" trigger, marked "ltb_any_zone" (Mesmeric
    Fiend's exiled-card return); any_zone=False (the graveyard routes) one
    that waits on a graveyard -- "dies", "is put into a graveyard from the
    battlefield" (Rancor's return) -- a token included (700.4).

    Appends to owner_idx's own trigger_queue directly, not the
    state.trigger_queue active-player proxy: state-based death checks scan
    both battlefields regardless of whose turn it is, so the dying
    permanent's owner can be the non-active player -- writing through the
    proxy would misfile the trigger into the active player's own queue.

    Called by leave_battlefield, and wherever a permanent is put into a
    graveyard from the battlefield: a creature's death (below),
    destroy_permanent, sacrifice_to_graveyard, and an orphaned Aura
    (orphan_unattached_auras: Rancor's return)."""
    spec = registry.EFFECT_REGISTRY.get(permanent.card_def.effect_id, {})
    if spec.get("ltb_trigger") is not None and bool(spec.get("ltb_any_zone")) == any_zone:
        state.players[owner_idx].trigger_queue.append(
            {"type": "ltb", "card_def": permanent.card_def, "permanent": permanent})


def _destroy_creature(state, permanent, reason="sba"):
    """One creature's death: battlefield -> graveyard, orphaning its Auras.
    reason labels the move in the public game record: "sba" (lethal damage,
    deathtouch) or "destroy" (destroy_permanent).
    Finds the owning PlayerState by membership, not the active-player proxy
    (combat can run with active_idx on the attacker while the dying creature
    is the defender's blocker).

    A token ceases to exist -- never added to a graveyard.

    Its Auras are orphaned through orphan_unattached_auras: a Bestowed
    permanent ("becomes_creature_when_orphaned") stays and reverts to a
    creature; every other Aura goes to its controller's graveyard, where
    Rancor's own trigger then returns it to hand."""
    owner_idx = stats.controller_idx(state, permanent)
    assert owner_idx is not None, "_destroy_creature: permanent not found on any battlefield"
    owner = state.players[owner_idx]
    # Stashed so an ltb_trigger resolving later can recover the true
    # controller instead of misreading whoever's turn it now is.
    permanent.flags["owner_idx"] = owner_idx
    leave_battlefield(state, owner, permanent)
    from .combat import remove_from_combat  # local: combat imports this module
    remove_from_combat(state, permanent)  # 506.4
    departing = departing_card_def(permanent)  # front face for a DFC leaving the battlefield
    departed_is_token = is_token(departing.name)
    if not departed_is_token:
        # 400.7 linked-ability tracking: stash the graveyard instance so an
        # ltb_trigger needing the exact card that died (Lembas) can reference
        # it instead of bridging by name.
        permanent.flags["graveyard_instance"] = state.move_card(departing, owner.graveyard)
    state.log_event(
        "state_based_death", permanent=(permanent.card_def.name, permanent.slot), owner_idx=owner_idx,
        to_zone=("ceases_to_exist" if departed_is_token else "graveyard"),
    )
    state.record_event("move", perm=permanent, from_zone="battlefield",
                       to_zone=None if departed_is_token else "graveyard", reason=reason)
    _queue_leave_triggers(state, permanent, owner_idx)
    orphan_unattached_auras(state)


def orphan_unattached_auras(state):
    """704.5m: an Aura enchanting something that is no longer on the battlefield is put into the graveyard (a Bestowed
    permanent stays and reverts to a creature). An Aura with a "put into a graveyard from the battlefield" trigger
    (Rancor's return to hand) triggers then, on the stack like any other trigger. Whatever made the permanent
    leave -- death, sacrifice, destroy, bounce, exile -- the Aura is found by its dangling "enchanting" reference, on
    EITHER battlefield (an Aura may enchant the other player's permanent). Called when a creature dies and from every
    state-based check; a state-based action itself, it does nothing while something resolves (704.3, as
    check_state_based_actions): an Aura whose creature a resolving spell destroyed waits for the priority round's
    check (D-85), a bestowed one too (D-94, authorized). Returns True iff it found any."""
    # AUTHORIZED SIMPLIFICATION (D-94): a bestowed Aura (becomes_creature_when_orphaned) waits here too, though
    # 702.103f ("If a bestowed Aura becomes unattached, it ceases to be bestowed") reverts it at once -- approved by the
    # owner 2026-12-28: no card in the pool reads a bestowed Aura's state during a resolution, so no game plays
    # differently; revisit if one joins.
    if state.resolving_entry is not None:
        return False
    found = False
    on_bf = {id(p) for pl in state.players for p in pl.battlefield}
    for holder in state.players:
        for aura in [p for p in holder.battlefield if p.flags.get("enchanting") is not None
                     and id(p.flags["enchanting"]) not in on_bf]:
            found = True
            permanent = aura.flags["enchanting"]
            spec = registry.EFFECT_REGISTRY.get(aura.card_def.effect_id, {})
            event = {"aura": (aura.card_def.name, aura.slot), "target": (permanent.card_def.name, permanent.slot)}
            if spec.get("becomes_creature_when_orphaned", False):
                aura.flags.pop("enchanting", None)
                aura.type_override = None
                state.log_event("aura_orphaned", outcome="stays_as_creature", **event)
                continue
            leave_battlefield(state, holder, aura)
            aura.flags["graveyard_instance"] = state.move_card(aura.card_def, holder.graveyard)  # for its trigger (400.7)
            state.log_event("aura_orphaned", outcome="graveyard", **event)
            state.record_event("move", perm=aura, from_zone="battlefield", to_zone="graveyard", reason="sba")
            _queue_leave_triggers(state, aura, aura.flags["owner_idx"])
    return found


def destroy_permanent(state, permanent):
    """A targeted "destroy" effect (Cast Down/Terminate/Snuff Out a
    creature; Cleansing Wildfire a land). Indestructible permanents
    (extra["indestructible"]) can't be destroyed (702.12b), returning False.
    A creature routes through _destroy_creature; any other permanent type
    goes to its owner's graveyard directly. "Can't be regenerated" riders
    are a no-op (regeneration isn't modeled). Returns True iff destroyed."""
    if permanent.card_def.extra.get("indestructible"):
        state.log_event("destroy_failed_indestructible", permanent=(permanent.card_def.name, permanent.slot))
        return False
    if permanent.card_type == CardType.CREATURE:
        _destroy_creature(state, permanent, reason="destroy")
        return True
    owner_idx = stats.controller_idx(state, permanent)
    assert owner_idx is not None, "destroy_permanent: permanent not found on any battlefield"
    owner = state.players[owner_idx]
    leave_battlefield(state, owner, permanent)
    permanent_is_token = is_token(permanent.card_def.name)
    if not permanent_is_token:
        permanent.flags["graveyard_instance"] = state.move_card(permanent.card_def, owner.graveyard)  # for a dies trigger (400.7)
    state.log_event(
        "destroy", permanent=(permanent.card_def.name, permanent.slot), owner_idx=owner_idx,
        to_zone=("ceases_to_exist" if permanent_is_token else "graveyard"),
    )
    state.record_event("move", perm=permanent, from_zone="battlefield",
                       to_zone=None if permanent_is_token else "graveyard", reason="destroy")
    _queue_leave_triggers(state, permanent, owner_idx)  # a "dies" trigger, if any
    return True


def sacrifice_to_graveyard(state, permanent):
    """Sacrifice a permanent: battlefield -> its owner's graveyard (or
    cease, for a token), queuing any dies trigger. The single path every
    "Sacrifice this" ability and artifact-sacrifice cost routes through, so
    a dies trigger fires no matter which effect did the sacrificing --
    battlefield->exile paths (Masked Vandal) deliberately don't go through
    here.

    Also discounts mana.mana_pool_single_pip for whatever this permanent
    could have produced (mana.discount_departing_source): a mana source
    leaving the battlefield can never have "wastefully" tapped for mana."""
    from .shared import fire_sacrifice_triggers

    owner_idx = stats.controller_idx(state, permanent)
    assert owner_idx is not None, "sacrifice_to_graveyard: permanent not found on any battlefield"
    owner = state.players[owner_idx]
    mana.discount_departing_source(state, permanent, owner_idx)
    permanent.flags["owner_idx"] = owner_idx  # true controller for a later-resolving ltb_trigger
    leave_battlefield(state, owner, permanent)
    from .combat import remove_from_combat  # local: combat imports this module
    remove_from_combat(state, permanent)  # 506.4
    departing = departing_card_def(permanent)  # front face for a DFC leaving the battlefield
    departed_is_token = is_token(departing.name)
    if not departed_is_token:
        permanent.flags["graveyard_instance"] = state.move_card(departing, owner.graveyard)
    state.log_event(
        "zone_move", permanent=(permanent.card_def.name, permanent.slot), from_zone="battlefield",
        to_zone=("ceases_to_exist" if departed_is_token else "graveyard"), reason="sacrifice",
    )
    state.record_event("move", perm=permanent, from_zone="battlefield",
                       to_zone=None if departed_is_token else "graveyard", reason="sacrifice")
    _queue_leave_triggers(state, permanent, owner_idx)
    fire_sacrifice_triggers(state, owner_idx, permanent.card_def)  # Gixian Infiltrator / Writhing Chrysalis


def cleanup_step(state):
    """game.turn.Phase.END's cleanup (514): the active player discards down
    to HAND_SIZE_LIMIT via begin_discard (real agency over which cards go,
    same machinery every other discard effect uses; nothing to choose at or
    under the limit), and only then (514.1, 514.2) damage and "until end of
    turn" effects end."""
    n = max(0, len(state.hand) - HAND_SIZE_LIMIT)
    if n > 0:
        # Hoarding proxy; the policy repo observes it (rl.decision.agent).
        state.players[state.active_idx].cleanup_discard_turns += 1
    resolution.begin_discard(state, n, optional=False, on_complete=lambda s, _cards: _end_damage_and_turn_effects(s))


def _end_damage_and_turn_effects(state):
    """514.2: all damage is removed from every permanent, both players', and
    "until end of turn" effects end, at once. Runs check_state_based_actions
    right after, so a pump/debuff wearing off logs its own "stats_changed"
    event immediately instead of only at the next priority round."""
    # Snapshot taken before the clearing loop below; safe since nothing in
    # that loop re-damages a permanent.
    damaged = [
        (p.card_def.name, p.slot) for player in state.players for p in player.battlefield if p.damage_marked > 0
    ]
    for player in state.players:
        for permanent in player.battlefield:
            permanent.damage_marked = 0
            # "until end of turn" effects wear off now (real Magic 514.2):
            # Agony Warp's -3/-0 / -0/-3, Toxin Analysis' granted deathtouch/
            # lifelink, and the deathtouched damage marker.
            permanent.temp_power = 0
            permanent.temp_toughness = 0
            permanent.temp_keywords = set()
            permanent.flags.pop("deathtouched", None)
    if damaged:
        state.log_event("cleanup_damage_cleared", permanents=damaged)
    check_state_based_actions(state)  # logs stats_changed for any pump/debuff that just wore off
