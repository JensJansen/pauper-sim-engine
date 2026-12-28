"""Combat-specific resolutions: declaring attackers, declaring blockers
(including gang-blocking) and the attacking player's division of a blocked
attacker's combat damage (510.1c, 702.19b)."""

from ._core import begin_resolution, complete_resolution
from .handlers_targeting import begin_choose_opponent_permanent


def begin_declare_attackers(state, on_complete):
    """The turn player declares 0+ of their creatures as attackers (508.1),
    one pointer pick at a time (drl_env's attack pointer, game.
    declare_attacker), until they choose "Done attacking". Opened by
    game.turn._declare_attackers_gen as the declare attackers step begins,
    before anyone has priority (508.2). No decision if no creature can
    attack: it completes at once."""
    from ..effects.combat import creature_attack_eligible  # call-time: effects.combat sits above this package
    if not any(creature_attack_eligible(state, p) for p in state.battlefield):
        on_complete(state)
        return
    begin_resolution(state, "declare_attackers", on_complete)


def begin_declare_blockers(state, on_complete):
    """The defending player assigns 0+ of their own untapped creatures to
    block the active player's declared attackers, one assignment at a time
    -- each "Assign Blocker: <name> (slot j)" action pairs with a nested
    begin_choose_opponent_permanent picking which declared attacker it
    blocks -- until the defender chooses Done. Gang-blocking is allowed:
    many blockers may pile onto one attacker (blocked_by[attacker] is a
    LIST). Still at most one attacker per blocker, and no menace.

    Only ever entered with state.active_idx already flipped to the
    defender (game.turn._declare_blockers_gen) -- state.battlefield/
    state.opponent below only mean the right thing once that's true.

    Auto-completes immediately if the attacker declared no attackers at
    all -- nothing to block."""
    begin_resolution(state, "declare_blockers", on_complete)
    if not state.opponent.attackers:
        complete_resolution(state)


def declare_blocker_assignment(state, blocker, on_complete, extra_predicate=lambda p: True):
    """One "Assign Blocker: <name> (slot j)" action's actual effect: nests a
    begin_choose_opponent_permanent choosing which declared, not-yet-blocked
    attacker this blocker is assigned to (or None if none remain), appends
    the blocker to state.opponent.blocked_by[attacker] (a LIST --
    gang-blocking), then calls on_complete, which drl_env uses to re-open
    begin_declare_blockers.

    extra_predicate(attacker) -> bool: an additional restriction beyond "is
    a currently-unblocked attacker" (e.g. flying), supplied by the CALLER
    since this module stays effect-agnostic."""
    def _on_attacker_chosen(s, choice):
        if choice is not None:
            name, slot = choice
            attacker = next(p for p in s.opponent.attackers if p.card_def.name == name and p.slot == slot)
            s.opponent.blocked_by.setdefault(attacker, []).append(blocker)  # gang-blocking: one attacker, many blockers
            s.log_event(
                "block_assigned", blocker=(blocker.card_def.name, blocker.slot), attacker=(name, slot),
            )
            s.record_event("block", blocker=blocker, attacker=attacker)
        on_complete(s)

    # Gang-blocking: an already-blocked attacker is still a legal choice.
    begin_choose_opponent_permanent(
        state,
        lambda p: p in state.opponent.attackers and extra_predicate(p),
        _on_attacker_chosen,
    )


def begin_assign_combat_damage(state, attacker, blockers, power, has_trample, lethal_by_blocker, on_complete):
    """The attacking player divides a blocked attacker's `power` of combat
    damage among the creatures still blocking it as they choose (510.1c),
    one point at a time (assign_combat_damage_options ->
    execute_assign_combat_damage_option, (name, slot)-addressed): any point
    to any of them, so one may get more than lethal damage and another
    none. With trample a point may also go to the defending player
    (execute_assign_combat_damage_to_player) once every blocker has its
    lethal_by_blocker share assigned, which counts the damage already marked
    and makes any nonzero deathtouch damage lethal (702.19b, 702.2c,
    combat.lethal_damage_by_blocker). A point with only one place to go is
    placed at once: a lone blocker's lethal share before a trampler's
    choice. The finished division is stashed on
    attacker.flags['combat_damage_split'] = ({blocker: amount},
    player_amount) for combat_damage_step, which deals it at once (510.2) --
    NOT passed through complete_resolution's *args (a Permanent-keyed dict
    isn't loggable). Opened by game.turn._assign_combat_damage_gen at the
    start of the combat damage step (510.1), only when the controller has a
    choice (combat.forced_damage_assignment is None)."""
    begin_resolution(state, "assign_combat_damage", on_complete,
                     attacker=attacker, blockers=list(blockers), remaining=power, amounts={}, opponent=0,
                     has_trample=has_trample, lethal_by_blocker=dict(lethal_by_blocker))
    _place_forced_points(state)


def _player_open(pending):
    """702.19b: a trampler's next point may go to the player once every blocker has lethal damage assigned."""
    return pending["has_trample"] and all(
        pending["amounts"].get(b, 0) >= pending["lethal_by_blocker"][b] for b in pending["blockers"])


def _place_forced_points(state):
    """Places each point that has one place left to go (a lone blocker, the
    player not yet open to it), then finishes the division once no point is
    left."""
    pending = state.pending_resolution
    amounts = pending["amounts"]
    while pending["remaining"] > 0 and len(pending["blockers"]) == 1 and not _player_open(pending):
        blocker = pending["blockers"][0]
        amounts[blocker] = amounts.get(blocker, 0) + 1
        pending["remaining"] -= 1
    if pending["remaining"] <= 0:
        pending["attacker"].flags["combat_damage_split"] = (dict(amounts), pending["opponent"])
        complete_resolution(state)


def assign_combat_damage_options(state):
    """Every creature in the division, (name, slot)-addressed, while a point
    is left: any point may go to any of them (510.1c). The defending player
    is the other option (assign_combat_damage_to_player_legal)."""
    pending = state.pending_resolution
    if pending["remaining"] <= 0:
        return []
    return sorted((b.card_def.name, b.slot) for b in pending["blockers"])


def assign_combat_damage_to_player_legal(state):
    """May the next point go to the defending player? Only a trampler's, once
    every creature blocking it has lethal damage assigned (702.19b)."""
    pending = state.pending_resolution
    return (pending is not None and pending["kind"] == "assign_combat_damage" and pending["remaining"] > 0
            and _player_open(pending))


def execute_assign_combat_damage_option(state, name, slot):
    pending = state.pending_resolution
    blocker = next(b for b in pending["blockers"] if b.card_def.name == name and b.slot == slot)
    pending["amounts"][blocker] = pending["amounts"].get(blocker, 0) + 1
    pending["remaining"] -= 1
    _place_forced_points(state)


def execute_assign_combat_damage_to_player(state):
    pending = state.pending_resolution
    pending["opponent"] += 1
    pending["remaining"] -= 1
    _place_forced_points(state)
