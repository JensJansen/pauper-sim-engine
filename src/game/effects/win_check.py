"""Win-condition checking + the damage functions that can trigger it. A
shared leaf both casting.py and combat.py reach without needing each other."""

from . import stats


def _check_end_of_game(state):
    """Central end-of-game check, called wherever board state can change
    enough to matter. Two win paths (2-player only): the opponent's life
    hits 0, or the active player's own life hits 0 (opponent wins; a bare
    no-winner failure in 1-player). Both players at 0 life is a draw
    (104.4a): winner None, state.is_draw True.

    Sets state.turn_won / state.winner only; game.turn is what stops the
    game (no further decision, stack resolution or phase once turn_won is
    set). The effect that took a life total to 0 still finishes resolving
    first, so a later call in that same effect can turn a decided win into
    a draw -- the one case where a decided game is revisited. Otherwise a
    no-op once the game has ended.

    AUTHORIZED SIMPLIFICATION (D-73; owner, 2026-11-16, the id given
    2026-12-24): real Magic ends the game at the next state-based-action
    check (704.5a), and a later trigger could in principle bring a player
    back above 0 before it; here the game is over the moment an effect
    leaves a life total at 0 or less, and the first life total to get there loses (the other player
    wins) unless the same effect also takes the other player to 0 or less
    (draw). A combat damage step is one such effect: it makes this check
    once, after all of its damage and lifelink gains (510.2, 702.15b;
    game.effects.combat.combat_damage_step)."""
    if len(state.players) > 1 and all(p.life_total <= 0 for p in state.players):
        if state.turn_won is None:
            state.turn_won = state.turn_number
        state.winner = None
        state.is_draw = True
        return
    if state.turn_won is not None:
        return
    active_idx = state.active_idx
    active = state.players[active_idx]
    if len(state.players) > 1 and state.opponent.life_total <= 0:
        state.turn_won = state.turn_number
        state.winner = active_idx
        return
    # The active player's own life at 0 is only reachable via a paid cost or
    # a self-damage effect (combat never damages the active player under
    # this engine's whole-turn model).
    if active.life_total <= 0:
        state.turn_won = state.turn_number
        state.winner = 1 - active_idx if len(state.players) > 1 else None


def _apply_life(state, player_idx, delta, reason, record_reason=None):
    """Choke point every life-total change flows through; one log_event
    here captures all of them, and one "life" event in the public game
    record (game.record). `reason` ("gain"/"damage"/"cost"/...) lets a
    log reader tell them apart. record_reason: the record's reason when it
    is not the event log's ("loss": a "loses N life" the engine deals as
    damage, Vampire's Kiss and Alms of the Vein)."""
    if not delta:
        return  # skip logging a no-op 0-life change
    player = state.players[player_idx]
    player.life_total += delta
    state.log_event("life_change", player_idx=player_idx, amount=delta,
                    new_total=player.life_total, reason=reason)
    state.record_event("life", player=player_idx, amount=delta, total=player.life_total,
                       reason=record_reason or reason)


def gain_life(state, n, player_idx=None):
    """Every 'you gain N life' effect routes through here. Defaults to the
    active player; takes an explicit player_idx for the one case that
    credits someone else -- a blocker's lifelink, whose controller is the
    defending, non-active player. No _check_end_of_game call needed, since
    gaining life can never drop anyone's life to 0."""
    _apply_life(state, state.active_idx if player_idx is None else player_idx, n, "gain")


def lose_life(state, n, reason="cost"):
    """Every 'you lose / pay N life' effect routes through here -- the
    self-damage counterpart to deal_damage_to_opponent. Always the active
    player. Runs _check_end_of_game since paying life can be lethal."""
    _apply_life(state, state.active_idx, -n, reason)
    _check_end_of_game(state)


def deal_damage_to_opponent(state, n, record_reason=None, check=True):
    """'Deals N damage to the opponent' from a spell or combat -- a
    permanent's own damage goes through deal_damage, for its lifelink and
    deathtouch. A no-op in a 1-player state (beyond the end-of-game check).
    record_reason: _apply_life's. check=False: one part of a combat damage
    step, which makes the end-of-game check itself, once the whole
    simultaneous event is applied (combat.combat_damage_step)."""
    if len(state.players) > 1:
        _apply_life(state, 1 - state.active_idx, -n, "damage", record_reason=record_reason)
    if check:
        _check_end_of_game(state)


def deal_damage(state, source, n, player_idx=None, permanent=None, life_triggers=True):
    """`n` non-combat damage from the permanent `source` to a player
    (player_idx) or a permanent, with the source's damage keywords: any
    damage from a deathtouch source is lethal (702.2b; the "deathtouched"
    flag, read by the state-based check), and damage from a lifelink source
    gains its controller that much life (702.15b). An Armadillo Cloak on it
    triggers (queue_damage_life_triggers) -- unless life_triggers=False,
    for a caller splitting one damage event across several calls (Ram
    Through), which queues them once for the total. A source that has already left
    the battlefield (a Guttersnipe trigger) uses its last-known values
    (608.2h, recorded by state_based.leave_battlefield). Spells use the
    plain helpers below: none in this card pool has lifelink or deathtouch."""
    if n <= 0:
        return
    on_battlefield = stats.controller_idx(state, source) is not None
    if on_battlefield:
        deathtouch = stats.has_keyword(state, source, "deathtouch")
        lifelink = stats.has_keyword(state, source, "lifelink")
        controller = stats.controller_idx(state, source)
        if life_triggers:
            queue_damage_life_triggers(state, source, n)
    else:
        deathtouch = source.flags.get("last_known_deathtouch", False)
        lifelink = source.flags.get("last_known_lifelink", False)
        controller = source.flags.get("owner_idx", state.active_idx)
    if permanent is not None:
        permanent.damage_marked += n
        state.record_event("damage", source=source, target=permanent, amount=n)
        if deathtouch:
            permanent.flags["deathtouched"] = True
    else:
        _apply_life(state, player_idx, -n, "damage")
    if lifelink:
        gain_life(state, n, player_idx=controller)
    _check_end_of_game(state)


def queue_damage_life_triggers(state, source, n):
    """`source` just dealt `n` damage (one event: a combat damage step, or
    one effect): each Armadillo Cloak on it triggers -- "you gain that much
    life" -- queued for the Cloak's controller (603.2), to go on the stack
    the next time a player would receive priority."""
    if n <= 0:
        return
    for aura in stats.damage_life_auras(state, source):
        owner = state.players[stats.controller_idx(state, aura)]
        owner.trigger_queue.append({"type": "damage_life", "card_def": aura.card_def, "permanent": aura, "amount": n})


def deal_damage_to_player(state, player_idx, n, record_reason=None, check=True):
    """"N damage to target player" for an arbitrary player -- the opponent
    or yourself. Damaging the opponent routes through
    deal_damage_to_opponent; damaging yourself is pure life loss, same
    shape as lose_life but attributed as "damage". record_reason:
    _apply_life's (a "loses N life" card passes "loss"). check=False: one
    part of an effect that also gains life, whose caller makes the
    end-of-game check once the effect is done (Vampire's Kiss)."""
    if len(state.players) > 1 and player_idx == 1 - state.active_idx:
        deal_damage_to_opponent(state, n, record_reason=record_reason, check=check)
    else:
        _apply_life(state, player_idx, -n, "damage", record_reason=record_reason)
        if check:
            _check_end_of_game(state)
