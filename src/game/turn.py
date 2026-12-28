"""Turn loop: a fixed sequence of phases (game.turn.Phase), each running
its own turn-based automatic effect (if any), then a real priority round
where both players get a chance to act or respond -- except Untap (never
any priority) and Cleanup (priority only if something triggers)."""

import enum

from . import registry
from .effects.shared import set_tapped
from .effects.combat import (
    attackers_needing_damage_assignment, combat_damage_step, creature_block_eligible, end_combat, enforce_menace,
    first_strike_combatants, mark_first_strike_step, menace_block_incomplete,
)
from .effects.stack import finish_resolution, resolve_top_of_stack
from .effects.state_based import check_state_based_actions, cleanup_step
from .effects.triggers import promote_triggers_to_stack
from .mana import payment_in_progress
from .resolution import (
    begin_assign_combat_damage, begin_declare_attackers, begin_declare_blockers, begin_mulligan,
    refizzle_if_now_targetless,
)
from .state import DeckedOut, new_multiplayer_game_state


class Phase(enum.Enum):
    """One full turn's phases and steps, in order. Phases gate: (1) each
    phase's own turn-based automatic effect (if any), plus the declare
    attackers and declare blockers steps' own declarations, all running
    before that step's priority round; (2) what "Pass" advances past; and
    (3) via Speed/speed_legal, which top-level actions are legal at all --
    Speed.SORCERY is legal only during MAIN1/MAIN2 of your own turn. The
    combat phase is its five steps (506.1): BEGINNING_OF_COMBAT and
    END_OF_COMBAT have no turn-based action, only a priority round (507,
    511); FIRST_STRIKE_DAMAGE, the first of two combat damage steps, comes
    only when an attacking or blocking creature has first strike (510.4);
    with no attackers declared, DECLARE_BLOCKERS and both combat damage
    steps are skipped (508.8). END's effect (cleanup_step) is real, not a
    placeholder."""
    UNTAP = "untap"
    UPKEEP = "upkeep"
    DRAW = "draw"
    MAIN1 = "main1"
    BEGINNING_OF_COMBAT = "beginning_of_combat"
    DECLARE_ATTACKERS = "declare_attackers"
    DECLARE_BLOCKERS = "declare_blockers"
    FIRST_STRIKE_DAMAGE = "first_strike_damage"
    COMBAT_DAMAGE = "combat_damage"
    END_OF_COMBAT = "end_of_combat"
    MAIN2 = "main2"
    END = "end"


class Speed(enum.Enum):
    """When a top-level action (cast, activate, play a land) is legal
    relative to phase -- real Magic's casting-speed rules, without the
    stack. INSTANT is legal regardless of whose turn it structurally is;
    YOUR_TURN requires state.turn_player_idx with no phase/stack
    restriction of its own (unlike SORCERY, which needs both). No card
    currently sets Speed.YOUR_TURN -- every non-instant card falls
    through to SORCERY (drl_env._cast_speed's default).

    Only checked for a top-level action that WOULD initiate a resolution,
    never for a pending-resolution continuation -- those are governed
    purely by pending_resolution, and Pass is already illegal while one
    is open."""
    SORCERY = "sorcery"
    YOUR_TURN = "your_turn"
    INSTANT = "instant"


# Where Speed.SORCERY is legal -- both main phases (the stack half of
# "any time you could cast a sorcery" is checked separately). A deck
# with no MAIN2 (MINIMAL_PHASES) degrades to "MAIN1 only" for free.
SORCERY_SPEED_PHASES = {Phase.MAIN1, Phase.MAIN2}

# Rule 500.4 (unused mana empties at every step/phase boundary) applies with
# no exceptions -- see _empty_mana_pools below.


def _tally_mana_mistake(state, idx, player, burnt):
    """DENSE, narrower reward-facing signal for PlayerState.mana_mistake_burn
    (drained by a reward_fn tagged consumes_mana_mistake=True; none
    currently is). Called once per non-empty pool clear from
    _empty_mana_pools, only counting a burn as a genuine mistake once
    THREE exemptions have all failed: nothing was paid toward a
    cast/ability this phase (cost_paid_this_phase), no trigger was queued
    for this player this phase (triggers_fired_this_phase), and -- checked
    only in that residual case, via the optional state.on_mana_burn hook
    -- nothing was legally castable with the floating pool. A real payment
    or trigger exempts on its own, before ever consulting the hook."""
    if not player.cost_paid_this_phase and not player.triggers_fired_this_phase:
        hook = state.on_mana_burn
        if hook is not None and not hook(state, idx):
            player.mana_mistake_burn += burnt


def _empty_mana_pools(state):
    """Rule 500.4: at the end of each step/phase, all unused mana empties
    for BOTH players. Logs each non-empty emptying and tallies
    PlayerState.mana_burnt_total (raw diagnostic) by total pips lost.

    Drives PlayerState.mana_mistake_burn via _tally_mana_mistake, and
    resets cost_paid_this_phase/triggers_fired_this_phase for every player.
    Also tallies PlayerState.mana_burnt_this_turn (reset by _run_turn_gen,
    not here) and its single-pip-tagged subset
    mana_burnt_this_turn_single_pip (rl.rewards.with_dense_mana_burn_
    penalty's actual input) -- summed from PlayerState.mana_pool_single_pip
    at the moment of the burn, per-pip attribution rather than a
    whole-phase cut. Feeds mana_burnt_total_single_pip the same way.

    The logged event also carries pools_single_pip (idx -> pip count) as a
    per-CLEAR breakdown, letting a consumer reconstruct a per-turn burn
    timeline from game_logs alone.

    Fires state.on_single_pip_burn(state, idx, single_pip_burnt) for EVERY
    player, every call (0 when nothing was floating) -- the
    credit-assignment fix for with_dense_mana_burn_penalty, letting a
    consumer charge the penalty against the actual Tap actions instead of
    whatever's pending at the seat's next decision."""
    emptied, emptied_single_pip = {}, {}
    for idx, player in enumerate(state.players):
        single_pip_burnt = 0
        if player.mana_pool:
            emptied[idx] = dict(player.mana_pool)
            burnt = sum(player.mana_pool.values())
            single_pip_burnt = sum(player.mana_pool_single_pip.values())
            emptied_single_pip[idx] = single_pip_burnt
            player.mana_burnt_total += burnt
            player.mana_burnt_total_single_pip += single_pip_burnt
            player.mana_burnt_this_turn += burnt
            player.mana_burnt_this_turn_single_pip += single_pip_burnt
            _tally_mana_mistake(state, idx, player, burnt)
            player.mana_pool.clear()
            player.mana_pool_single_pip.clear()
        if state.on_single_pip_burn is not None:
            state.on_single_pip_burn(state, idx, single_pip_burnt)
        player.cost_paid_this_phase = False
        player.triggers_fired_this_phase = False
    if emptied:
        state.log_event("mana_emptied", pools=emptied, pools_single_pip=emptied_single_pip)


def speed_legal(state, speed):
    """The one gate every timing-restricted legal_fn in drl_env calls into.

    Real Magic's sorcery-speed rule is "your main phase, empty stack, you
    have priority" -- all three conditions: state.phase is a single shared
    field describing the TURN's phase, not whichever player is being
    asked, so a non-turn player holding priority during the turn player's
    MAIN1/MAIN2 must still be refused (checked via state.turn_player_idx;
    drl_env._actions_cast._land_drop_legal needs the identical check).
    YOUR_TURN carries the turn-ownership restriction alone, with no
    phase/stack restriction of its own."""
    if speed is Speed.SORCERY:
        return (
            state.active_idx == state.turn_player_idx
            and state.phase in SORCERY_SPEED_PHASES
            and not state.stack
        )
    if speed is Speed.YOUR_TURN:
        return state.active_idx == state.turn_player_idx
    return True


# Decks with combat_enabled=True get the full turn; everything else
# collapses to UNTAP/DRAW/MAIN1/END -- the phases that do anything without
# a combat step. Not skipped via a forced Pass; simply not in the sequence.
FULL_PHASES = tuple(Phase)
MINIMAL_PHASES = (Phase.UNTAP, Phase.DRAW, Phase.MAIN1, Phase.END)

# No action/iteration cap exists on these loops: a step/phase can only end
# when the stack is empty and all players have passed in succession (CR
# 500.3/405.4), so an artificial cap that advances early is a rules
# violation. This means a policy that never converges on a legal,
# progress-making action can hang these loops indefinitely -- deliberate:
# correctness of turn structure over that defense-in-depth. A recurrence
# should be fixed above this layer (e.g. a wall-clock timeout), not with
# another silent mid-resolution truncation here.


def start_turn(state):
    """The per-turn bookkeeping at a turn's start, before its untap step."""
    # Whoever active_idx is right now is the true turn owner for the
    # whole turn -- callers always invoke this before any priority
    # consult could flip it away. Set once, untouched until next turn.
    state.turn_player_idx = state.active_idx
    state.turn_number += 1
    state.turns_taken += 1  # this player's own turn count, distinct from turn_number once a 2nd player exists
    state.lands_played_this_turn = 0
    state.cards_drawn_this_turn = 0
    reset_once_each_turn(state)
    # BOTH players: the non-active player can float/burn mana too.
    for player in state.players:
        player.mana_burnt_this_turn = 0
        player.mana_burnt_this_turn_single_pip = 0
        player.mana_burn_penalty_credited = 0.0
    state.log_event("turn_start", turn_player_idx=state.turn_player_idx)
    state.record_event("turn", player=state.turn_player_idx)


def reset_once_each_turn(state):
    """ "Activate only once each turn" (Wall of Roots, Quirion Ranger, Barrels
    of Blasting Jelly) counts per turn, whoever's turn it is: at every turn's
    start, both players' permanents get their activation back."""
    for player in state.players:
        for permanent in player.battlefield:
            permanent.flags.pop("used_this_turn", None)


def untap_step(state):
    # `untapped` only records a permanent once its FINAL tapped state for
    # this step is known (after skip_next_untap has had its say).
    untapped = []
    for permanent in state.battlefield:
        was_tapped = permanent.tapped
        permanent.tapped = False
        permanent.summoning_sick = False
        # "doesn't untap during its controller's next untap step" (Sleep of
        # the Dead): skip this permanent's untap once, consuming the flag.
        if permanent.flags.pop("skip_next_untap", False):
            set_tapped(state, permanent, True, reason="skip_next_untap")
        elif was_tapped:
            untapped.append((permanent.card_def.name, permanent.slot))
    # The Initiative's "until your next turn" durations expire at their
    # owning player's turn start. Lazy import: undercity loads after turn.py.
    from .effects import undercity
    undercity.expire_until_next_turn(state)
    # Impulse cards past their "play until end of [this/your next] turn"
    # deadline lose that permission and stay in exile, face up (406.3, D-60).
    expired = [cd for (cd, u) in state.impulse if state.turn_number > u]
    if expired:
        state.impulse = [(cd, u) for (cd, u) in state.impulse if state.turn_number <= u]
        state.exile.extend((cd, None) for cd in expired)
        state.log_event("impulse_expired", cards=[cd.name for cd in expired])
    if untapped:
        state.log_event("untap_step", untapped=untapped)


def upkeep_step(state):
    """"At the beginning of your upkeep, ..." triggers (Delver of Secrets).
    Queues an "upkeep" trigger for each of the turn player's battlefield
    permanents whose registry has an "upkeep_trigger"; the following
    priority round promotes them onto the stack. A transformed permanent
    has only its back face's abilities (712.8e): Insectile Aberration
    shares Delver's registry entry but not its trigger (D-56)."""
    for permanent in state.battlefield:  # active_idx == turn player at UPKEEP
        if permanent.flags.get("transformed"):
            continue
        if registry.EFFECT_REGISTRY.get(permanent.card_def.effect_id, {}).get("upkeep_trigger") is not None:
            state.trigger_queue.append({"type": "upkeep", "card_def": permanent.card_def, "permanent": permanent})
    # The Initiative: venture into Undercity at the holder's own upkeep.
    if state.initiative_idx == state.turn_player_idx:
        from .effects import undercity
        undercity.queue_venture(state, state.turn_player_idx)


def draw_step(state):
    # Checked against this player's own turn count (turns_taken), not the
    # game's global turn_number -- P2's first turn is turn_number==2.
    if state.turns_taken == 1 and state.on_the_play:
        return
    state.draw(1)


_PHASE_AUTO_EFFECTS = {
    Phase.UNTAP: untap_step,
    Phase.UPKEEP: upkeep_step,
    Phase.DRAW: draw_step,
    # The combat damage steps have none: _combat_damage_step_gen, run by _run_turn_gen, opens the attacking
    # player's choices of how to divide damage first (510.1).
    # Phase.END has no entry -- cleanup_step runs explicitly, mid its own custom handling below.
}


def _run_mulligan_gen(state):
    """Pregame: every player decides keep-or-mulligan for their own opening
    hand (already dealt by new_multiplayer_game_state's eager draw(7)), one
    player fully at a time. APNAP order: whoever active_idx already points
    at goes first. Runs before turn 1, driven by game_coroutine rather than
    folded into _run_turn_gen."""
    starting_idx = state.active_idx
    order = [starting_idx] + [i for i in range(len(state.players)) if i != starting_idx]
    for idx in order:
        state.active_idx = idx
        begin_mulligan(state, on_complete=lambda s: None)
        while state.pending_resolution is not None:
            action = yield
            state.players[state.active_idx].actions_taken += 1
            action()  # keep/mulligan/bottom -- None (Pass) is never expected, same as _declare_blockers_gen
    state.active_idx = starting_idx


def _declare_attackers_gen(state):
    """The turn player's declaration of attackers (508.1), the declare
    attackers step's turn-based action: one "declare_attackers" decision,
    a pointer pick per attacker, closed by "Done attacking". It comes
    before the step's priority round (508.2), so no spell or ability is
    cast or activated while attackers are still being declared, and none
    can be declared once anyone has had priority. Picks and Done count
    toward actions_taken, as the blockers' do. No decision if no creature
    can attack (begin_declare_attackers)."""
    begin_declare_attackers(state, on_complete=lambda s: None)
    while state.pending_resolution is not None:
        action = yield
        state.players[state.active_idx].actions_taken += 1
        action()  # "Done attacking" is its own explicit action; None (Pass) is never expected here


def _declare_blockers_gen(state):
    """The defending player's own block-assignment decision, folded into
    _run_turn_gen's Phase.DECLARE_BLOCKERS handling. Declaring blockers
    belongs to the DEFENDER, not the turn player, so state.active_idx is
    temporarily flipped to them for its scope.

    Flips back to the attacker once the defender is done, before this
    phase's regular priority round runs (attacker gets it first).

    No-op if there's no real opponent (len(state.players) < 2).

    Unbounded: no iteration cap, since capping legal actions per priority
    round would itself be a rules deviation. Detection lives in the
    training harness instead (rl.training.train.collect_rollout raises past a
    decision budget).

    Runs until the defender is done, or a genuinely-stuck state is
    detected below (zero legal actions left). An action that is LEGAL but
    makes no progress spins here forever -- the fix for that is making
    legality and execution agree, not capping this loop."""
    if len(state.players) < 2:
        return
    attacker_idx = state.active_idx
    state.active_idx = 1 - attacker_idx
    state.log_event("priority_flip", reason="declare_blockers", to_idx=state.active_idx)
    try:
        begin_declare_blockers(state, on_complete=lambda s: None)
        while True:
            if state.pending_resolution is None:
                return
            if (state.pending_resolution["kind"] == "declare_blockers" and menace_block_incomplete(state)
                    and not any(creature_block_eligible(state, p) for p in state.battlefield)):
                # Genuinely stuck, not just unproductive: a menace attacker
                # has exactly one committed blocker ("Done" stays illegal)
                # and no creature remains to add as a second one -- zero
                # legal actions exist. Abandon now rather than loop forever;
                # enforce_menace drops the illegal lone block at combat
                # damage, so the OUTCOME doesn't change.
                state.log_event("declare_blockers_abandoned", pending_kind=state.pending_resolution["kind"])
                state.pending_resolution = None
                return
            action = yield
            state.players[state.active_idx].actions_taken += 1
            action()  # "Done" is its own explicit action; None (Pass) is never expected here
            if state.turn_won is not None:  # the game ended inside this action
                return
    finally:
        state.active_idx = attacker_idx
        state.log_event("priority_flip", reason="declare_blockers_done", to_idx=state.active_idx)


def _assign_combat_damage_gen(state, first_strike=False):
    """The attacking player's part of a combat damage step's assignment
    (510.1): for each blocked attacker that deals its damage in this step
    and leaves its controller a choice
    (combat.attackers_needing_damage_assignment), its division among the
    creatures blocking it right now, one point at a time
    (begin_assign_combat_damage). These picks are deliberately NOT counted
    toward actions_taken -- a mechanical consequence of a block, not a
    discretionary action. Needs no cap: each pick places one point, so an
    attacker's division ends within `power` picks."""
    for attacker, blockers, power, has_trample, lethal_by_blocker in attackers_needing_damage_assignment(
            state, first_strike):
        begin_assign_combat_damage(
            state, attacker, blockers, power, has_trample, lethal_by_blocker, on_complete=lambda s: None,
        )
        while state.pending_resolution is not None:
            action = yield
            action()


def _combat_damage_step_gen(state, first_strike=False):
    """A combat damage step's turn-based action (510.1-510.2):
    Phase.FIRST_STRIKE_DAMAGE (first_strike) or Phase.COMBAT_DAMAGE. The
    first-strike creatures are marked (510.4), the attacking player divides
    each blocked attacker's damage that is theirs to divide among the
    creatures blocking it at this moment (_assign_combat_damage_gen), and
    then all of the step's combat damage is dealt at once
    (combat_damage_step). No player has priority in between."""
    if first_strike:
        mark_first_strike_step(state)
    yield from _assign_combat_damage_gen(state, first_strike)
    combat_damage_step(state, first_strike)

def _run_priority_round_gen(state):
    """One or more rounds of real priority-passing, run at the start of
    every phase/step and repeated after every single stack resolution.

    Starts with priority at state.turn_player_idx (rule 1). Before each
    consultation: a resolution whose last decision has just been answered
    is finished (608.2n: its spell put into its graveyard --
    game.effects.stack.finish_resolution), state-based actions are
    checked (never while a resolution is open: D-85), any pending
    resolution whose options have emptied since it opened (a mana ability's
    sacrifice during it, D-41) is re-fizzled
    (refizzle_if_now_targetless), and any newly-queued triggers are
    promoted onto the stack (704.3's ordering: SBAs, then triggers, then
    priority) -- EXCEPT while state.casting_depth > 0, i.e. a spell/
    ability is still mid-cast/mid-activation (game.effects.stack.begin_cast
    / begin_activation or game.mana.begin_pay_cost opened,
    game.effects.stack.push_to_stack not yet reached; see
    casting_depth's own docstring on GameState). 601.2f-601.2i/602.2 pay a
    single spell/ability's total cost -- mana AND any additional cost's own
    choices, like which permanent to sacrifice -- as one atomic action with
    no intervening state-based-action or priority window; before this
    guard, an SBA firing between two actions of that SAME atomic payment
    (e.g. two mana-pool spends, or a pip-spend followed by the additional
    cost's own sacrifice choice) could silently invalidate a not-yet-paid
    additional cost -- if the caster's only qualifying permanent died
    mid-payment (lethal combat/burn damage claimed by the SBA check
    itself, not by anything the payment did), begin_choose_permanent found
    zero legal targets for the sacrifice and fizzled with None, which its
    on_complete never expected (2026-08-27 production crash -- see
    tests/unit/game/catalog/test_black_cards.py::
    test_sac_cost_fodder_dying_mid_payment_crashes_the_resolve for the
    proven repro, and test_sac_cost_fodder_survives_mid_payment_via_the_
    real_priority_loop for the fix driven through this exact generator).
    Suppressing SBAs for the casting/activating window matches real
    Magic's atomicity and is a no-op for every other pending kind, since
    nothing else opens while casting_depth is still counting down.

    Nor are SBAs checked or triggers promoted while a mana ability waits
    for its own choice (state.active_mana_subdecision: Chromatic Star's
    colour, chosen after its sacrifice). A mana ability resolves at once
    (605.3b) and no player receives priority until it has: Chromatic Star's
    draw trigger, queued by the sacrifice, goes on the stack only once the
    colour is chosen (603.3; D-87, owner 2026-12-25). Inside a payment the
    open pay_cost already holds it until the cast is complete.

    Nor are SBAs checked while any payment is open (mana.payment_in_progress):
    no player gets priority until it is done (601.2g, 116.3), and a special
    action's payment (plotting, 116.2k) never raises casting_depth. A Wall of
    Roots its own -0/-1 counter kills mid-payment stays on the battlefield
    until the payment is over, then dies at this check (D-100).

    Whoever holds priority either acts (stack grows, priority stays with
    them, rule 2) or passes (priority moves to the other player). Once
    every player has passed in a row: if the stack is non-empty, its top
    item resolves and priority resets to turn_player_idx (rule 1), and the
    round repeats; if empty, this generator ends and the phase can advance.

    The round also ends, at once, the moment the game is decided
    (state.turn_won set -- a life total reached 0): no one is asked for
    anything further and no further stack item resolves. The action or
    resolution that decided it has already run to completion. Priority is
    handed back to the turn player, as on a normal exit.

    Never called for Phase.UNTAP (rule 4). Phase.END calls this only
    conditionally; once entered, it behaves like any other phase."""
    state.active_idx = state.turn_player_idx
    # Self-healing backstop for casting_depth (see its own docstring): if
    # some as-yet-unknown begin_pay_cost path never reaches push_to_stack
    # and leaks a stuck count, this bounds the damage to "SBAs stayed
    # suppressed too long within the current phase/step" rather than "for
    # the rest of the game" -- a fresh priority round is never legitimately
    # entered mid-cast (casting only ever spans actions within one round).
    state.casting_depth = 0
    state.cast_in_flight = None
    if state.record_payment is not None:  # and the public game record's payment, closed unpaid (game.record)
        from . import record  # lazy, as GameState.record_event's
        record.close_unpaid(state)
    consecutive_passes = 0
    while True:
        if state.turn_won is not None:  # decided by the action/resolution that just finished: ask no one anything further
            state.active_idx = state.turn_player_idx
            return
        # 608.2n: a resolution whose last decision was just answered puts
        # its spell in the graveyard (or wherever it goes) before the
        # state-based check (704.3). While a resolution's decision is still
        # open, the check does nothing (no player receives priority then:
        # check_state_based_actions, D-85).
        finish_resolution(state)
        mana_ability_open = state.active_mana_subdecision is not None  # 605.3b: no priority until it is done
        # Nor during a payment (601.2g, 116.3: no player gets priority until it is done), a special action's too
        # (plotting, 116.2k, which never counts as a cast): a Wall of Roots its own counter kills stays until it is
        # over (D-100).
        if state.casting_depth <= 0 and not mana_ability_open and not payment_in_progress(state):
            check_state_based_actions(state)
            if refizzle_if_now_targetless(state):
                continue  # the fizzle may have ended a resolution: finish it, then check again
        # Move queued triggers onto the stack only at a genuine priority
        # point, never mid-resolution (704.3/603.3) nor mid-mana-ability
        # (D-87): promoting then could land a trigger under a not-yet-pushed
        # spell, or clobber an in-progress begin_order_triggers pending.
        # Deferred to the next pending-free iteration, picked up the instant
        # it clears.
        if state.pending_resolution is None and not mana_ability_open:
            promote_triggers_to_stack(state)
        action = yield
        if action is None:
            state.log_event("pass")
            state.record_event("pass", player=state.active_idx)
            consecutive_passes += 1
            if consecutive_passes >= len(state.players):
                if state.stack:
                    resolve_top_of_stack(state)
                    # Rule 1 only applies to handing out the NEXT priority
                    # window -- not if resolving the stack top opened a
                    # fresh pending_resolution (e.g. a Madness decision),
                    # which is the entry's own controller's forced decision
                    # and stays open past this yield. resolve_top_of_stack
                    # already restored active_idx to that controller;
                    # stomping it back to turn_player_idx here would
                    # reassign the decision to the wrong player.
                    if state.pending_resolution is None:
                        state.active_idx = state.turn_player_idx
                    consecutive_passes = 0
                    continue
                # Stack empty, everyone passed -- the phase/step is over.
                # Reset priority to the turn player: the next phase's
                # auto_effect requires active_idx == turn_player_idx by the
                # time this generator's caller resumes.
                state.active_idx = state.turn_player_idx
                return
            state.active_idx = 1 - state.active_idx  # the only other player, in a 2-player game
        else:
            state.players[state.active_idx].actions_taken += 1  # Pass doesn't count -- see PlayerState.actions_taken
            action()
            consecutive_passes = 0  # priority holder keeps priority (rule 2)


def _run_turn_gen(state, combat_enabled=False):
    """Generator form of one full turn, shared by run_turn's synchronous
    driver and the training pipeline's per-seat driver. Iterates
    FULL_PHASES or MINIMAL_PHASES depending on combat_enabled; for each
    phase, runs its own turn-based automatic effect (if any), then a real
    priority round -- except Untap (never any priority, rule 4).
    Phase.END packs two real-rules steps (513 end step, 514 cleanup) into
    one Phase value: a normal priority round, then cleanup_step's
    hand-size discard with no priority beyond a Madness decision (see its
    own handling below, and state.in_cleanup's docstring).
    Phase.DECLARE_ATTACKERS runs the turn player's declaration
    (_declare_attackers_gen) and Phase.DECLARE_BLOCKERS the defender's
    (_declare_blockers_gen), each before its own priority round, and each
    combat damage step its turn-based action (_combat_damage_step_gen: the
    attacking player's division of damage, then the damage) before its own.
    FIRST_STRIKE_DAMAGE is skipped unless an attacking or blocking creature
    has first strike as combat damage begins (510.4), and with no attacker
    declared, DECLARE_BLOCKERS and both combat damage steps are skipped
    (508.8): not begun, so no phase event, mana emptying or priority
    (500.11). Every creature is removed from combat as END_OF_COMBAT ends
    (511.3).

    Every yield uses the same protocol: the caller sends back None
    ("pass") or a zero-arg callable via gen.send(...). This generator is
    agnostic to WHO answers -- state.active_idx tells the caller that.
    Ends (StopIteration) once every phase has run its course.

    Wrapped in try/except DeckedOut: a draw in any phase can raise
    DeckedOut from arbitrarily deep in a resolution chain; catching it
    here ends the turn/generator immediately, with state.decked_out
    already set by draw() itself. A game already decided by life total
    (state.turn_won set earlier in the same effect) keeps its outcome.

    combat_enabled: per-deck opt-in (default off) -- only rakdos
    madness/mono red madness/boggles pass True."""
    try:
        start_turn(state)

        phases = FULL_PHASES if combat_enabled else MINIMAL_PHASES
        attacked = False  # 508.8: a creature was declared as an attacker this combat
        for phase in phases:
            if phase in (Phase.DECLARE_BLOCKERS, Phase.FIRST_STRIKE_DAMAGE, Phase.COMBAT_DAMAGE) and not attacked:
                continue
            if phase is Phase.FIRST_STRIKE_DAMAGE and not first_strike_combatants(state):
                continue  # 510.4: one combat damage step only
            from_phase = state.phase
            # Rule 500.4: unused mana empties at every step/phase boundary,
            # for both players. Logged BEFORE state.phase advances, tagged
            # with from_phase, matching real Magic's "at the end of X" timing.
            _empty_mana_pools(state)
            state.phase = phase
            state.log_event("phase_change", from_phase=from_phase.value if from_phase is not None else None)
            state.record_event("phase")
            auto_effect = _PHASE_AUTO_EFFECTS.get(phase)
            if auto_effect is not None:
                auto_effect(state)
            if state.turn_won is not None:
                return

            if phase is Phase.UNTAP:
                continue  # rule 4: no priority during Untap, full stop -- not even a check for it

            if phase is Phase.DECLARE_ATTACKERS:
                yield from _declare_attackers_gen(state)
                if state.turn_won is not None:
                    return
                attacked = bool(state.attackers)  # no one has had priority yet, so none has left combat

            if phase is Phase.DECLARE_BLOCKERS:
                yield from _declare_blockers_gen(state)
                if state.turn_won is not None:
                    return
                # Menace: a menace attacker left with exactly one blocker is
                # unblocked (enforce_menace), before any damage is assigned.
                enforce_menace(state)

            if phase in (Phase.FIRST_STRIKE_DAMAGE, Phase.COMBAT_DAMAGE):
                yield from _combat_damage_step_gen(state, first_strike=phase is Phase.FIRST_STRIKE_DAMAGE)
                if state.turn_won is not None:
                    return

            if phase is Phase.END:
                # Rule 513: the end step itself -- a normal priority round,
                # same shape as any other phase's trailing round (mana
                # abilities/instants/responses all legal).
                yield from _run_priority_round_gen(state)
                if state.turn_won is not None:
                    return

                # Rule 500.4: unused mana empties here too -- a genuine
                # sub-step boundary between the end step and cleanup, even
                # though both share one Phase.END value (state.phase never
                # becomes a distinct "cleanup" phase -- see
                # state.in_cleanup's docstring). Called explicitly since
                # state.phase not changing means the generic sweep above
                # never fires for this boundary on its own.
                _empty_mana_pools(state)

                # Rule 514: cleanup (hand-size discard + damage/until-EOT
                # clear), run explicitly rather than as this phase's auto_effect.
                cleanup_step(state)
                if state.turn_won is not None:
                    return

                # Normally no player receives priority at all during
                # cleanup (514.3). Mana abilities stay closed for this whole
                # cleanup portion: the 2026-08-10 simplification that revoked
                # them via state.in_cleanup is now part of D-75 (no speculative
                # floating outside the active player's own main phase, and no
                # payment is open here), so the flag itself gates nothing (see
                # its own docstring). Nothing here needs to float
                # mana it can never spend, and doing so was exactly what
                # let mana burnt during cleanup dodge the dense mana-burn
                # reward signal (rl.rewards.with_dense_mana_burn_penalty)
                # entirely (this engine has no interrupt window, so the
                # player who just finished their turn never gets another
                # decision before the NEXT turn's own reset silently
                # discards whatever got tallied here). The forced discard
                # picks themselves, and a discarded card's own Madness
                # cast-or-graveyard decision (game.resolution.
                # handlers_library._discard_one), are the ONLY things still
                # possible here: rule 514.3a's real "priority round if
                # something triggers" exception is kept (below) purely to
                # let that Madness decision resolve, not to reopen mana/
                # instant-speed play -- in_cleanup stays True through it.
                state.in_cleanup = True
                try:
                    while True:
                        while state.pending_resolution is not None:
                            action = yield
                            state.players[state.active_idx].actions_taken += 1
                            action()
                            if state.turn_won is not None:  # the game ended inside this action
                                return
                        if state.turn_won is not None:
                            return
                        if not state.trigger_queue:
                            break
                        # Only a Madness decision (queued by the discard
                        # picks above) is expected to reach here -- in_cleanup
                        # stays True through this round too, so nothing else
                        # newly legal can sneak in alongside it.
                        yield from _run_priority_round_gen(state)
                        if state.turn_won is not None:
                            return
                        cleanup_step(state)
                        if state.turn_won is not None:
                            return
                finally:
                    state.in_cleanup = False
                continue

            yield from _run_priority_round_gen(state)
            if state.turn_won is not None:
                return
            if phase is Phase.END_OF_COMBAT:
                end_combat(state)  # 511.3
    except DeckedOut:
        # Decking out is an instant loss for whoever draws from an empty
        # library. In 2-player the OTHER player wins outright; in 1-player
        # there's no one to award the win to, so turn_won/winner stay None.
        if len(state.players) > 1 and state.turn_won is None:
            state.turn_won = state.turn_number
            state.winner = 1 - state.active_idx
        return


def run_turn(state, choose_action, combat_enabled=False):
    """One full turn, pull-style: repeatedly calls choose_action(state) and
    feeds the result into _run_turn_gen (see its docstring for the actual
    turn logic). choose_action is called for EVERY yield regardless of
    whose decision it is -- a closure that acts differently per player
    reads state.active_idx itself."""
    gen = _run_turn_gen(state, combat_enabled=combat_enabled)
    try:
        next(gen)  # advance to first yield, or StopIteration if the turn ended during an automatic effect
        while True:
            gen.send(choose_action(state))
    except StopIteration:
        pass


def _yield_decisions(inner, state):
    """Adapts a choose_action-driven inner generator (_run_mulligan_gen /
    _run_turn_gen) into one that yields the live STATE outward and forwards
    the chosen action back in via .send()."""
    try:
        next(inner)
        while True:
            action = yield state
            inner.send(action)
    except StopIteration:
        pass


def game_coroutine(state, horizon=None, combat_enabled=False):
    """run_multiplayer_game's decision flow as a resumable generator: yields
    the state at every point a player must choose (pregame mulligan, then
    every turn's decisions) and expects the chosen action back via .send()
    -- the same value choose_action returns. run_multiplayer_game drives
    this synchronously."""
    yield from _yield_decisions(_run_mulligan_gen(state), state)
    # Baseline for gameplay-only action counts: everything counted up to
    # here is pregame mulligan/keep/bottom picks (PlayerState.pregame_actions).
    for player in state.players:
        player.pregame_actions = player.actions_taken
    first_turn = True
    while (horizon is None or state.turn_number < horizon) and state.turn_won is None and not state.decked_out:
        if not first_turn:
            state.active_idx = 1 - state.active_idx
        first_turn = False
        yield from _yield_decisions(_run_turn_gen(state, combat_enabled=combat_enabled), state)


def run_multiplayer_game(decklists, rng, starting_player_idx, choose_action,
                          horizon=None, combat_enabled=False, event_log=None, on_mana_burn=None,
                          on_single_pip_burn=None, stratify=None, record_log=None):
    """N-player entry point. Full sequential turns -- one player's whole
    turn runs to completion before active_idx flips to the next one.
    horizon=None (default) means uncapped: the loop ends only on an actual
    game-loss condition (state.turn_won). Turn count can't run away
    (draw_step draws one card per turn, bounding turns by combined library
    size), but a single priority round's own inner loop has no cap, so a
    policy that never converges on a legal action can still hang this
    indefinitely. Pass an int horizon to bound the turn count for a
    self-check; it doesn't protect against that inner case.

    Flips active_idx lazily -- right before the NEXT turn starts -- so
    state.active_idx always names whoever just played once this function
    returns, including on a horizon-capped exit.

    on_mana_burn/on_single_pip_burn: stamped straight onto the matching
    GameState attributes (see their docstrings). stratify, record_log (the
    public game record's list, game.record; None is off): passed straight
    through to new_multiplayer_game_state."""
    state = new_multiplayer_game_state(decklists, starting_player_idx, rng, event_log=event_log, stratify=stratify,
                                       record_log=record_log)
    state.on_mana_burn = on_mana_burn
    state.on_single_pip_burn = on_single_pip_burn
    # Drive the game via game_coroutine -- the single source of truth, so
    # the batched rollout collector can interleave many games over it.
    gen = game_coroutine(state, horizon=horizon, combat_enabled=combat_enabled)
    try:
        req_state = next(gen)
        while True:
            req_state = gen.send(choose_action(req_state))
    except StopIteration:
        pass
    return state

