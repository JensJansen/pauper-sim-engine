"""Attack/block declaration, eligibility, and combat damage. Depends on
stats.py for effective power/toughness/keywords, state_based.py for the
state-based-action check combat damage triggers, and win_check.py for the
opponent-facing damage effect (and, for "lifelink", the life-gaining one).
Non-combat damage from a permanent is win_check.deal_damage's."""

from . import stats, state_based
from .win_check import _check_end_of_game, deal_damage_to_opponent, gain_life, queue_damage_life_triggers
from ..cards import CardType


def creature_attack_eligible(state, permanent):
    """Untapped, not a Defender (which can never attack regardless of
    tapped/summoning-sick status), and not summoning sick unless it has
    haste (stats.has_haste). Checked per creature so a model can declare
    some eligible creatures as attackers and hold others back.

    Also excludes anything already in state.attackers: vigilance
    (Cartouche of Solidarity's Warrior token) skips the declare-time tap,
    so without this explicit guard a vigilant creature could be declared
    an attacker repeatedly, multiplying its power in combat_damage_step's
    unblocked-damage total. Mirrors creature_block_eligible's identical
    guard."""
    return (
        permanent.card_type == CardType.CREATURE and not permanent.tapped
        and not permanent.card_def.extra.get("defender", False)
        and permanent not in state.attackers
        and (not permanent.summoning_sick or stats.has_haste(state, permanent))
    )


def _blocked_by_creatures(blocked_by):
    """Flatten a blocked_by dict ({attacker: [blockers]}) to the flat set
    of creatures currently committed as blockers. Gang-blocking makes the
    values lists, so this is a union, not a `.values()` membership test."""
    return {b for blockers in blocked_by.values() for b in blockers}


def remove_from_combat(state, permanent):
    """506.4: a permanent removed from the battlefield stops being an
    attacking, blocking, blocked and/or unblocked creature, simultaneously.
    Call this from every battlefield-exit path that can move a creature
    (death, sacrifice, bounce, exile) -- there is no single zone-change
    choke point in this engine.

    Idempotent, and safe to call for a permanent that was never in combat.

    Scope note: this removes `permanent` itself from combat but does not
    drop the blocked_by entry keyed by a removed attacker -- dropping it
    would free that attacker's already-declared blockers for a second
    block, and real Magic declares blockers once, simultaneously (509.1)."""
    for player in state.players:
        if permanent in player.attackers:
            player.attackers.remove(permanent)
        for blockers in player.blocked_by.values():
            if permanent in blockers:
                blockers.remove(permanent)  # 506.4: a removed blocker stops being a blocking creature


def can_block(state, blocker, attacker):
    """Whether `blocker` is allowed to block `attacker`. Two evasion rules
    modeled: a flying attacker may be blocked only by a creature with
    flying or reach (702.9b, 702.17b); Silhana Ledgewalker's "can't be
    blocked except by creatures with flying" only by one with flying --
    reach doesn't help there. Menace isn't a per-blocker
    restriction, so it plays no part here -- see menace_block_incomplete
    and enforce_menace below.

    Shared by creature_block_eligible and drl_env._assign_blocker_execute's
    extra_predicate, so the rule lives in one place -- any future evasion
    rule belongs here, never re-derived by a caller."""
    blocker_flies = stats.has_keyword(state, blocker, "flying")
    if stats.has_keyword(state, attacker, "cant_be_blocked_except_by_flying") and not blocker_flies:
        return False
    if stats.has_keyword(state, attacker, "flying"):
        return blocker_flies or stats.has_keyword(state, blocker, "reach")
    return True


def creature_block_eligible(state, permanent):
    """A creature untapped, not already committed as a blocker, and with
    at least one attacker it's actually allowed to block right now. Reads
    state.opponent.blocked_by/attackers, not the defending player's own,
    since those are keyed by the attacking player's permanents. Not the
    same eligibility as creature_attack_eligible: real Magic lets a
    Defender block and lets a summoning-sick creature block.

    The "has at least one legal target" clause stops a blocker with
    nothing it can legally block (e.g. a non-flying blocker when every
    attacker has flying) from being offered as a legal 'Assign Blocker'
    action that would be a no-op."""
    if not (permanent.card_type == CardType.CREATURE and not permanent.tapped
            and permanent not in _blocked_by_creatures(state.opponent.blocked_by)):
        return False
    return any(can_block(state, permanent, attacker) for attacker in state.opponent.attackers)


def declare_attacker(state, permanent):
    """Model chose to attack with this specific creature. Tapped here, at
    declaration, same as real Magic -- an attacking creature is unavailable
    for the rest of combat, not just as a side effect of dealing damage
    later -- unless it has vigilance (Cartouche of Solidarity's Warrior
    token), which doesn't tap on attack at all."""
    if not stats.has_keyword(state, permanent, "vigilance"):
        permanent.tapped = True
    state.attackers.append(permanent)
    state.log_event("attack_declared", attacker=(permanent.card_def.name, permanent.slot), tapped=permanent.tapped)
    state.record_event("attack", attacker=permanent, tapped=permanent.tapped)


def end_combat(state):
    """511.3: as the end of combat step ends, every creature is removed
    from combat -- no attackers and no blocks are left, for either player,
    and no creature is marked as having dealt first-strike damage."""
    for player in state.players:
        player.attackers = []
        player.blocked_by = {}
        for permanent in player.battlefield:
            permanent.flags.pop("first_strike_step", None)


def first_strike_combatants(state):
    """The attacking and blocking creatures with first strike (510.4) --
    every blocking creature, including one whose attacker has left
    combat."""
    out = []
    for player in state.players:
        for p in [*player.attackers, *(b for blockers in player.blocked_by.values() for b in blockers)]:
            if p not in out and stats.has_keyword(state, p, "first_strike"):
                out.append(p)
    return out


def _is_alive(state, permanent):
    return any(permanent in player.battlefield for player in state.players)


def _attacker_deal_damage(state, attacker, blockers, amounts, opponent_amount, attacker_facts):
    """Attacker deals its combat damage across a list of `blockers` per the
    parallel `amounts` list, plus `opponent_amount` trample-spilled to the
    defending player. state.opponent, from the attacker's active
    perspective, is the defender throughout combat_damage_step.

    lifelink gains the attacker's controller the total at once (702.15b);
    each Armadillo Cloak on it triggers for that total instead
    (win_check.queue_damage_life_triggers), a stack object for the Cloak's
    controller.

    attacker_facts: combat_damage_step's pre-fetched {power, toughness,
    trample, deathtouch, lifelink} dict for this attacker,
    avoiding a re-scan of state.players' Auras on every blocked pair."""
    # amounts[i] is the damage assigned to blockers[i]: the attacking
    # player's own division, or the one the rules leave them
    # (_damage_assignment_for).
    assigned = 0
    for blocker, amount in zip(blockers, amounts):
        if amount <= 0:
            continue
        blocker.damage_marked += amount
        if attacker_facts["deathtouch"]:
            blocker.flags["deathtouched"] = True  # any damage from a deathtouch source is lethal (SBA)
        assigned += amount
        state.log_event(
            "combat_damage", source=(attacker.card_def.name, attacker.slot),
            target=(blocker.card_def.name, blocker.slot), amount=amount, trample_excess_to_opponent=0,
        )
        state.record_event("combat_damage", source=attacker, target=blocker, amount=amount)
    if opponent_amount > 0:  # trample (attacker's controller assigned this share to the defending player)
        state.record_event("combat_damage", source=attacker, target=state.opponent, amount=opponent_amount)
        deal_damage_to_opponent(state, opponent_amount, check=False)  # the step checks once, after all of it
        state.log_event(
            "combat_damage", source=(attacker.card_def.name, attacker.slot),
            target="opponent", amount=opponent_amount, trample_excess_to_opponent=opponent_amount,
        )
    if attacker_facts["lifelink"]:
        gain_life(state, assigned + opponent_amount)
    queue_damage_life_triggers(state, attacker, assigned + opponent_amount)


def _blocker_deal_damage(state, blocker, attacker, blocker_facts):
    """Blocker deals its combat damage to the attacker it's blocking --
    never tramples through to a player: trample is attacker-only, and this
    engine doesn't model a blocker-side equivalent.

    lifelink: the blocker's controller is the defending player
    (players[1 - active_idx]), not the active player, so this passes
    gain_life that index explicitly. Armadillo Cloak triggers as on the
    attacker side.

    blocker_facts: see _attacker_deal_damage's docstring -- same
    pre-fetched dict, the blocker's own this time."""
    power = blocker_facts["power"]
    attacker.damage_marked += power
    if power > 0 and blocker_facts["deathtouch"]:
        attacker.flags["deathtouched"] = True  # any damage from a deathtouch source is lethal (SBA)
    state.log_event(
        "combat_damage", source=(blocker.card_def.name, blocker.slot), target=(attacker.card_def.name, attacker.slot),
        amount=power, trample_excess_to_opponent=0,
    )
    state.record_event("combat_damage", source=blocker, target=attacker, amount=power)  # none stored for power <= 0
    if blocker_facts["lifelink"]:
        gain_life(state, power, player_idx=1 - state.active_idx)
    queue_damage_life_triggers(state, blocker, power)


def _lethal_amount(deathtouch, toughness, damage_marked):
    """The combat damage that counts as lethal for a blocker (120.6, 702.19b): its toughness minus the damage
    already marked on it, or from a deathtouch source any nonzero amount (702.2c), so 1 -- either way 0 once the
    damage already marked is lethal."""
    lethal = max(toughness - damage_marked, 0)
    return min(lethal, 1) if deathtouch else lethal


def lethal_damage_by_blocker(state, attacker, blockers):
    """{blocker: the combat damage from `attacker` that is lethal to it} (_lethal_amount), computed live: a
    trampler's controller may assign damage to the player only once every blocker has this much assigned (702.19b,
    handlers_combat.begin_assign_combat_damage)."""
    deathtouch = stats.has_keyword(state, attacker, "deathtouch")
    return {b: _lethal_amount(deathtouch, stats.permanent_toughness(state, b), b.damage_marked) for b in blockers}


def creatures_blocking(state, attacker):
    """The creatures still blocking `attacker`, in declaration order: one that has left the battlefield is no longer
    blocking (506.4), though the attacker stays blocked (509.1h)."""
    return [b for b in state.blocked_by.get(attacker, ()) if _is_alive(state, b)]


def forced_damage_assignment(power, trample, blockers, lethal_by_blocker):
    """(amounts parallel to `blockers`, damage to the defending player) for a blocked attacker whose controller the
    rules leave no choice, else None. Power 0 or less assigns nothing (510.1a). With no creature still blocking it,
    nothing (510.1c), but a trampler assigns all of it to the player (702.19d). With exactly one, all of it to that
    creature (510.1c), unless it tramples with more power than that creature's lethal damage (702.19b: the excess may
    go to the player). Two or more, or that trampler: the controller divides it
    (handlers_combat.begin_assign_combat_damage)."""
    if power <= 0:
        return [0] * len(blockers), 0
    if not blockers:
        return [], power if trample else 0
    if len(blockers) == 1 and not (trample and power > lethal_by_blocker[blockers[0]]):
        return [power], 0
    return None


def _damage_assignment_for(attacker, living, attacker_facts, facts_by_id):
    """The (amounts parallel to `living`, damage to the player) this blocked attacker deals: its controller's
    division (attacker.flags['combat_damage_split'], popped here), recorded by game.turn._assign_combat_damage_gen at
    the start of this same step among these same blockers (510.1), or else the assignment the rules leave them
    (forced_damage_assignment)."""
    split = attacker.flags.pop("combat_damage_split", None)
    if split is not None:
        amounts_by_blocker, opponent_amount = split
        return [amounts_by_blocker.get(b, 0) for b in living], opponent_amount
    deathtouch = attacker_facts["deathtouch"]
    lethal_by_blocker = {b: _lethal_amount(deathtouch, facts_by_id[id(b)]["toughness"], b.damage_marked) for b in living}
    forced = forced_damage_assignment(attacker_facts["power"], attacker_facts["trample"], living, lethal_by_blocker)
    assert forced is not None, "the attacking player's division (game.turn._assign_combat_damage_gen) is missing"
    return forced


def attackers_needing_damage_assignment(state, first_strike=False):
    """(attacker, blockers, power, trample, lethal_by_blocker) for each blocked attacker that deals its combat damage
    in this step (deals_combat_damage) and whose controller chooses how to divide it among the creatures still
    blocking it (forced_damage_assignment is None)."""
    out = []
    for attacker in state.attackers:
        if attacker not in state.blocked_by or not deals_combat_damage(attacker, first_strike):
            continue
        blockers = creatures_blocking(state, attacker)
        power = stats.permanent_power(state, attacker)
        trample = stats.has_keyword(state, attacker, "trample")
        lethal_by_blocker = lethal_damage_by_blocker(state, attacker, blockers)
        if forced_damage_assignment(power, trample, blockers, lethal_by_blocker) is None:
            out.append((attacker, blockers, power, trample, lethal_by_blocker))
    return out


def mark_first_strike_step(state):
    """510.4: as the first-strike combat damage step begins, mark every attacking or blocking creature with first
    strike (flags["first_strike_step"], until end_combat). They deal combat damage in this step and the unmarked ones
    in the second, so gaining or losing first strike in between changes neither (702.7c). Idempotent."""
    for p in first_strike_combatants(state):
        p.flags["first_strike_step"] = True


def deals_combat_damage(permanent, first_strike):
    """Does this combatant deal its combat damage in this step (510.4)? In the first-strike step the marked ones
    (mark_first_strike_step), in the regular one the rest."""
    return permanent.flags.get("first_strike_step", False) == first_strike


def combat_damage_step(state, first_strike=False):
    """One combat damage step (510): game.turn.Phase.FIRST_STRIKE_DAMAGE
    (first_strike=True) or Phase.COMBAT_DAMAGE. With an attacking or
    blocking creature that has first strike as combat damage begins, the
    phase has two such steps (510.4): in the first only the creatures with
    first strike assign combat damage -- marked here
    (flags["first_strike_step"], until end_combat) -- and in the second only
    the ones not marked, so gaining or losing first strike in between
    changes neither (702.7c). Without one, COMBAT_DAMAGE is the only step
    and every creature deals its damage in it.

    In its step an unblocked attacker (in state.attackers, not in
    state.blocked_by) deals its power to the defending player; a blocked
    one deals its damage as assigned among the creatures still blocking it
    (_damage_assignment_for: the attacking player's division, made at the
    start of this step by game.turn._assign_combat_damage_gen, or the one
    the rules leave them), and each of those deals its power to the
    attacker it blocks -- all of it at once (510.2), then a state-based
    check (the one the step's priority round would begin with).

    lifelink on an unblocked attacker is gained here, batched; an
    Armadillo Cloak on one triggers for its power.

    Every combatant's {power, toughness, trample, deathtouch, lifelink} is
    fetched once up front and reused, avoiding redundant per-pair Aura
    scans. Safe since nothing here casts or (de)attaches an Aura
    mid-resolution."""
    if first_strike:
        mark_first_strike_step(state)  # game.turn marked them already as the step began; idempotent

    def deals(p):  # 510.4: in its own step only
        return deals_combat_damage(p, first_strike)

    # The Initiative: keyed on combat damage actually dealt to the
    # defending player (unblocked hits + trample overflow), tracked below
    # as damage_dealt_to_defender -- not a net life-total delta, which
    # would miss the transfer whenever life gained elsewhere this step
    # (a lifelink blocker) offsets it.
    defender_idx = 1 - state.active_idx if len(state.players) > 1 else None
    damage_dealt_to_defender = 0

    # Both halves derive from state.attackers, the one authority on what is
    # still attacking (not blocked_by.items(), which can retain a stale
    # entry after 506.4 removes an attacker from combat).
    unblocked = [p for p in state.attackers if p not in state.blocked_by and deals(p)]
    groups = [(a, state.blocked_by[a]) for a in state.attackers if a in state.blocked_by]  # gang-blocking: list-valued
    all_combatants = set(state.attackers) | {b for _a, blockers in groups for b in blockers}

    # Scan taken once and reused for every combatant checked below -- see
    # stats.enchanting_by_target's own docstring for why this is safe.
    enchanting_by_target = stats.enchanting_by_target(state) if all_combatants else {}

    def _facts(permanent):
        auras = enchanting_by_target.get(id(permanent), ())
        keywords = stats.creature_keywords(state, permanent, enchanting_auras=auras)
        return {
            # the combat damage it assigns: none for negative power (510.1a), which other effects still read as negative
            "power": max(stats.permanent_power(state, permanent, enchanting_auras=auras), 0),
            "toughness": stats.permanent_toughness(state, permanent, enchanting_auras=auras),
            "trample": "trample" in keywords,
            "deathtouch": "deathtouch" in keywords,
            "lifelink": "lifelink" in keywords,
        }

    creature_facts = {id(p): _facts(p) for p in all_combatants}

    unblocked_total = sum(creature_facts[id(p)]["power"] for p in unblocked)
    lifelink_total = sum(creature_facts[id(p)]["power"] for p in unblocked if creature_facts[id(p)]["lifelink"])
    if unblocked_total:
        state.log_event(
            "combat_damage", source=[(p.card_def.name, p.slot) for p in unblocked], target="opponent",
            amount=unblocked_total,
        )
    if defender_idx is not None:
        for p in unblocked:  # the record: one event per attacker (none for power <= 0), then one life event for all
            state.record_event("combat_damage", source=p, target=state.opponent, amount=creature_facts[id(p)]["power"])
    # A combat damage step is one simultaneous event (510.2), a lifelink source's gain part of it (702.15b): the life
    # totals are applied in parts here -- this unblocked total, each blocked pair's trample excess, the gains -- and
    # judged once, after all of them (the end-of-game check below).
    deal_damage_to_opponent(state, unblocked_total, check=False)
    damage_dealt_to_defender += unblocked_total
    if lifelink_total:
        gain_life(state, lifelink_total)
    for p in unblocked:
        queue_damage_life_triggers(state, p, creature_facts[id(p)]["power"])

    # Gang-blocking: the attacker splits damage across its living blockers,
    # and every blocker deals its own power back to the attacker.
    for attacker, blockers in groups:
        living = [b for b in blockers if _is_alive(state, b)]  # a first-strike step's kills are already gone
        if deals(attacker):
            # Unconditional even when living is empty: a non-trampler then
            # assigns no damage (510.1c), a trampler all of it to the
            # defending player (702.19d) -- forced_damage_assignment.
            amounts, opp = _damage_assignment_for(attacker, living, creature_facts[id(attacker)], creature_facts)
            damage_dealt_to_defender += opp
            _attacker_deal_damage(state, attacker, living, amounts, opp, creature_facts[id(attacker)])
        for blocker in living:
            if deals(blocker):
                _blocker_deal_damage(state, blocker, attacker, creature_facts[id(blocker)])
    _check_end_of_game(state)  # once, for the whole event (510.2, 704.5a; D-73's timing)
    state_based.check_state_based_actions(state)

    # The Initiative transfer: if the current holder was the defender and
    # any of the attacker's creatures dealt combat damage to them this
    # step, queue the holder's "attacker takes the initiative" trigger (CR 727.2's
    # second one) -- state.initiative_idx only flips once it resolves off
    # the stack. Skipped if the game already ended. Lazy import: undercity
    # pulls in casting/tokens, and combat sits underneath those.
    if (defender_idx is not None and state.turn_won is None and state.initiative_idx == defender_idx
            and damage_dealt_to_defender > 0):
        from . import undercity
        undercity.queue_take_initiative(state, state.active_idx)


def menace_block_incomplete(state):
    """True while some menace attacker has exactly one blocker committed --
    an illegal block declaration (509.1c: 0 or 2+, never 1). drl_env
    forbids the defender from finishing ("Done blocking") while this
    holds -- declaration-time enforcement, not a post-hoc correction. No
    undo exists (D-76, the AUTHORIZED SIMPLIFICATION in drl_env/_actions_table.py),
    so the only way forward once a menace attacker has one committed
    blocker is to add a second.

    If none is available, game.turn._declare_blockers_gen's own zero-
    legal-actions check abandons the declaration; enforce_menace below then
    drops the illegal lone block at combat damage. Called only during the
    declare-blockers step, where active_idx is the defender, so the
    attacker's own blocked_by/attackers are reached via state.opponent."""
    return any(
        len(blockers) == 1 and stats.has_keyword(state, attacker, "menace")
        for attacker, blockers in state.opponent.blocked_by.items()
    )


def enforce_menace(state):
    """Backstop, not the primary rule: the declaration-time gate
    (menace_block_incomplete) already makes the defender declare 0 or 2+
    blockers on a menace attacker whenever they can, so at combat damage no
    menace attacker should have exactly one blocker on the common path.
    Fires when a declaration is abandoned (action-cap) or stays illegal
    (no second blocker available, and no Unassign Blocker action to
    reconsider a commitment). Either way, drops any lone menace-block so
    the outcome stays faithful. active_idx is back on the attacker here,
    so state.blocked_by is the attacker's own. The public game record
    (game.record) shows the drop as a "block" event with no blocker."""
    for attacker, blockers in list(state.blocked_by.items()):
        if len(blockers) == 1 and stats.has_keyword(state, attacker, "menace"):
            del state.blocked_by[attacker]
            state.log_event("menace_unblocked", attacker=(attacker.card_def.name, attacker.slot))
            state.record_event("block", blocker=None, attacker=attacker)


def has_unfulfilled_goad(state):
    """True if the turn player, declaring attackers, controls a goaded
    creature that can attack but isn't yet declared -- goad's "attacks
    each combat if able" forbids ending the declaration (drl_env's "Done
    attacking" is gated on this). creature_attack_eligible already
    excludes creatures that can't attack and ones already declared, so
    those never block it.

    Gated on active_idx == turn_player_idx: the declaration is a turn-based
    action of the turn player alone, and goad binds a creature's controller
    on that controller's own combat."""
    if state.active_idx != state.turn_player_idx:
        return False
    return any(
        p.flags.get("goaded_by") is not None and creature_attack_eligible(state, p)
        for p in state.battlefield
    )
