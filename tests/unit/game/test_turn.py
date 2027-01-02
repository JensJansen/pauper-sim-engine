"""Tests for game.turn: the 2-player engine end to end -- turn alternation,
on_the_play/turns_taken, life_total loss, deck-out-as-instant-loss, a real
game played through actual cards (not a synthetic no-op deck), the
_declare_blockers_gen flip-drive-restore shape, the turn-owner vs
priority-holder split in speed_legal, and rule 500.5's per-phase-boundary
mana clear."""

import contextlib
import random

import pytest

from drl_env._actions_mana import _mana_ability_legal
from game import mana, registry, resolution
from game.cards import CardDef, CardType, EffectId
from game.catalog.blue_cards import cast_brainstorm, cast_spell_pierce
from game.effects.casting import play_land_from_hand
from game.effects.stack import push_to_stack
from game.effects.win_check import deal_damage_to_opponent
from game.resolution.handlers_casting import execute_madness_decline
from game.state import GameState, Permanent, PlayerState
from game.turn import (
    Phase, Speed, _declare_blockers_gen, _run_mulligan_gen, _run_priority_round_gen, new_multiplayer_game_state,
    run_multiplayer_game, run_turn, speed_legal, start_turn,
)


def test_two_player_construction():
    # construction: opening hands, on_the_play, starting life
    state = new_multiplayer_game_state(
        decklists=[[("Mountain", 20)], [("Mountain", 20)]],
        starting_player_idx=0,
        rng=random.Random(0),
    )
    assert len(state.players) == 2
    assert state.active_idx == 0
    assert state.players[0].on_the_play and not state.players[1].on_the_play
    assert len(state.players[0].hand) == 7 and len(state.players[1].hand) == 7
    assert state.players[0].life_total == 20 and state.players[1].life_total == 20


def test_stratify_forces_opening_land_count():
    # stratify=(seat, land_count): only that seat's opening hand is forced;
    # the other seat gets a plain, unforced shuffle.
    decklist = [("Mountain", 33), ("Lightning Bolt", 27)]
    state = new_multiplayer_game_state(
        decklists=[decklist, decklist],
        starting_player_idx=0,
        rng=random.Random(0),
        stratify=(0, 0),
    )
    assert all(c.name != "Mountain" for c in state.players[0].hand)
    assert len(state.players[0].hand) == 7

    state = new_multiplayer_game_state(
        decklists=[decklist, decklist],
        starting_player_idx=0,
        rng=random.Random(0),
        stratify=(1, 3),
    )
    assert sum(1 for c in state.players[1].hand if c.name == "Mountain") == 3


def test_turn_alternation_and_on_the_play():
    def _pass_except_discard(state):
        # Always Pass -- pure alternation -- except cleanup_step's own
        # hand-size discard is mandatory, and Pass is illegal while a
        # resolution is pending.
        if state.pending_resolution is not None:
            # Pregame mulligan phase runs before turn 1 -- always keep.
            if state.pending_resolution["kind"] == "mulligan_decision":
                return lambda: resolution.execute_mulligan_keep(state)
            name = resolution.discard_options(state)[0]
            return lambda: resolution.execute_discard_option(state, name)
        return None

    state = run_multiplayer_game(
        decklists=[[("Mountain", 20)], [("Mountain", 20)]],
        rng=random.Random(0),
        starting_player_idx=0,
        choose_action=_pass_except_discard,
        horizon=6,
    )
    assert state.turn_number == 6
    assert state.active_idx == 1  # player 1 played turn 6 last -- lazy-flip means this must still say so, not have advanced past it
    assert state.players[0].turns_taken == 3 and state.players[1].turns_taken == 3  # turns 1/3/5 vs 2/4/6
    # Player 0 (on the play) skips their first draw; cleanup_step discards
    # back down to HAND_SIZE_LIMIT (7), so both settle at exactly 7.
    assert len(state.players[0].hand) == 7
    assert len(state.players[1].hand) == 7
    assert state.turn_won is None and state.winner is None  # horizon reached, no win condition ever fired


def test_life_total_loss_direct_damage():
    # life_total loss (direct deal_damage_to_opponent call)
    state = GameState(
        on_the_play=True,
        players=[PlayerState(on_the_play=True), PlayerState(on_the_play=False)],
    )
    assert state.active_idx == 0
    deal_damage_to_opponent(state, 15)
    assert state.players[1].life_total == 5  # 20 - 15
    assert state.turn_won is None  # not lethal yet
    deal_damage_to_opponent(state, 5)
    assert state.players[1].life_total == 0
    assert state.turn_won == state.turn_number and state.winner == 0  # opponent's life hit 0 -- active player (0) wins


def test_deck_out_is_instant_loss_for_drawing_player():
    # on_the_play=False for the drawing player so draw_step's
    # skip-first-draw rule doesn't interfere -- isolates the deck-out check.
    state = GameState(
        on_the_play=False,
        players=[PlayerState(on_the_play=False), PlayerState(on_the_play=True)],
    )
    state.active_idx = 0
    state.players[0].library = []  # empty -- draw_step will immediately deck this player out
    state.players[1].library = [CardDef("Mountain", CardType.LAND, None, EffectId.MOUNTAIN)]

    run_turn(state, lambda state: None, combat_enabled=False)  # UNTAP has no auto-effect; DRAW's draw_step raises DeckedOut immediately
    assert state.players[0].decked_out
    assert state.turn_won == state.turn_number and state.winner == 1  # the OTHER player wins outright


def test_real_two_player_game_through_actual_cards():
    # A real 2-player game through actual cards. Player 0: Mountain +
    # Lightning Bolt racing to burn player 1 to 0 via the normal
    # cast/mana-payment/stack path. Player 1: Mountain only, never acts.
    bolt_def = registry.CARD_DEFS["Lightning Bolt"]

    # Bolt's production "cast" resolve opens a choose_any_target pending
    # this toy policy doesn't model, so use a local direct-to-opponent
    # resolve to keep this a turn/priority/stack test, decoupled from targeting.
    def bolt_resolve(s, cd):  # the Bolt left hand at push_to_stack; a copy still in hand is another card
        s.move_card(cd, s.graveyard)
        deal_damage_to_opponent(s, 3)

    def _bolts_available(state):  # a cast copy left hand at push_to_stack
        return sum(1 for c in state.hand if c.name == "Lightning Bolt")

    def _burn_policy(state):
        if state.pending_resolution is not None and state.pending_resolution["kind"] == "mulligan_decision":
            return lambda: resolution.execute_mulligan_keep(state)  # both players always keep
        if state.pending_resolution is not None and state.pending_resolution["kind"] == "discard":
            # cleanup_step's discard can happen to EITHER player at the end
            # of their own turn, so this is checked before "player 1 never
            # acts" below.
            name = resolution.discard_options(state)[0]
            return lambda: resolution.execute_discard_option(state, name)
        if state.active_idx != 0:
            return None  # player 1 never acts otherwise
        if state.pending_resolution is not None:
            # Only ever a pay_cost here (paying Lightning Bolt's {R}).
            # Cast-then-pay: tap a source when the pool can't cover the
            # remainder, then spend what's floating.
            options = mana.pool_spend_options(state)
            if options:
                return lambda: mana.execute_pool_spend(state, options[0])
            mtn = next((p for p in state.battlefield if p.card_def.name == "Mountain" and not p.tapped), None)
            return (lambda: mana.activate_mana_source(state, mtn)) if mtn is not None else None
        if state.lands_played_this_turn == 0 and any(c.name == "Mountain" for c in state.hand):
            return lambda: play_land_from_hand(state, registry.CARD_DEFS["Mountain"])
        if _bolts_available(state) > 0 and mana.plan_payment(state, bolt_def.cast_cost) is not None:
            def _cast_bolt():
                mana.begin_pay_cost(state, bolt_def.cast_cost, on_complete=lambda s: push_to_stack(s, bolt_def, bolt_resolve))
            return _cast_bolt
        return None  # Pass -- resolves the stack if non-empty, else advances the phase

    state = run_multiplayer_game(
        decklists=[[("Mountain", 20), ("Lightning Bolt", 10)], [("Mountain", 20)]],
        rng=random.Random(0),
        starting_player_idx=0,
        choose_action=_burn_policy,
        horizon=60,  # safety cap only -- the game is expected to end well before this via life_total, not by hitting it
    )
    assert state.winner == 0
    assert state.players[1].life_total <= 0  # burned out (10 Bolts * 3 available; only ~7 needed for lethal)
    assert state.turn_won is not None and state.turn_won < 60  # ended on life_total, not the safety cap


def test_declare_blockers_gen_flips_active_idx_to_defender_and_restores():
    # _declare_blockers_gen: the defender's own consult, active_idx flip.
    # test_handlers_combat.py covers begin_declare_blockers/
    # declare_blocker_assignment directly; this one is about the
    # flip-drive-restore shape unique to this generator.
    bear = Permanent(CardDef("Bear", CardType.CREATURE, None, None))
    grizzly = Permanent(CardDef("Grizzly Bears", CardType.CREATURE, None, None))
    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    state.players[0].battlefield = [bear]
    state.players[1].battlefield = [grizzly]
    state.players[0].attackers = [bear]  # declared, bypassing the declare attackers step itself
    state.active_idx = 0  # the attacker's own turn, before the consult ever starts

    active_idx_during_consult = []

    def _defender_policy(state):
        active_idx_during_consult.append(state.active_idx)
        pending = state.pending_resolution
        if pending["kind"] == "declare_blockers":
            if state.players[0].blocked_by:
                return lambda: resolution.complete_resolution(state)  # "Done blocking" -- already assigned my one blocker
            outer_on_complete = pending["on_complete"]
            return lambda: resolution.declare_blocker_assignment(
                state, grizzly, on_complete=lambda s: resolution.begin_declare_blockers(s, outer_on_complete),
            )
        name, slot = resolution.choose_opponent_permanent_options(state)[0]
        return lambda: resolution.execute_choose_opponent_permanent_option(state, name, slot)

    gen = _declare_blockers_gen(state)
    try:
        next(gen)
        while True:
            gen.send(_defender_policy(state))
    except StopIteration:
        pass
    assert state.active_idx == 0  # flipped back to the attacker once the consult is done
    assert active_idx_during_consult and all(idx == 1 for idx in active_idx_during_consult)  # the defender's own seat throughout
    assert state.players[0].blocked_by == {bear: [grizzly]}
    assert state.pending_resolution is None


def test_declare_blockers_gen_noop_with_fewer_than_two_players():
    # No-op guard: fewer than 2 players -- never starts a resolution
    # (StopIteration on the very first next()).
    state_1p = GameState(on_the_play=True)  # len(state.players) == 1
    gen_1p = _declare_blockers_gen(state_1p)
    with contextlib.suppress(StopIteration):
        next(gen_1p)
    assert state_1p.pending_resolution is None


def test_declare_blockers_gen_abandons_stuck_menace_instead_of_deadlocking():
    # A menace attacker with exactly ONE committed blocker makes "Done"
    # illegal (509.1c is 0 or 2+, never 1). If the defender has no OTHER
    # creature to add as a second blocker, "Assign Blocker" is also
    # illegal -- a genuine zero-legal-action deadlock, the only case
    # _declare_blockers_gen proactively abandons. This proves the
    # generator detects it and abandons instead of hanging; the OUTCOME
    # (dropping the lone menace block) is enforce_menace's job, covered by
    # test_menace_block_incomplete_and_enforce_menace in test_combat.py.
    _fb = registry.EFFECT_REGISTRY[EffectId.FILLER]
    registry.EFFECT_REGISTRY[EffectId.FILLER] = {"keywords": {"menace"}}
    try:
        bear = Permanent(CardDef("Menacer", CardType.CREATURE, None, EffectId.FILLER, power=4, toughness=1))
        grizzly = Permanent(CardDef("Grizzly Bears", CardType.CREATURE, None, None))
        state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
        state.players[0].battlefield = [bear]
        state.players[1].battlefield = [grizzly]  # the defender's ONLY creature -- no second blocker exists
        state.players[0].attackers = [bear]
        state.active_idx = 0

        def _defender_policy(state):
            pending = state.pending_resolution
            if pending["kind"] == "declare_blockers":
                # Only ever reached once -- the second time, the proactive
                # stuck-check fires first and abandons before yielding again.
                outer_on_complete = pending["on_complete"]
                return lambda: resolution.declare_blocker_assignment(
                    state, grizzly, on_complete=lambda s: resolution.begin_declare_blockers(s, outer_on_complete),
                )
            name, slot = resolution.choose_opponent_permanent_options(state)[0]  # the nested "which attacker" pick -- only bear
            return lambda: resolution.execute_choose_opponent_permanent_option(state, name, slot)

        gen = _declare_blockers_gen(state)
        try:
            next(gen)
            while True:
                gen.send(_defender_policy(state))
        except StopIteration:
            pass  # reached cleanly, no RuntimeError

        assert state.pending_resolution is None  # abandoned, not left stuck open
        assert state.active_idx == 0  # flipped back to the attacker via the generator's own finally
        # The lone illegal block is still recorded -- dropping it is
        # enforce_menace's job at combat damage, not this generator's.
        assert state.players[0].blocked_by == {bear: [grizzly]}
    finally:
        registry.EFFECT_REGISTRY[EffectId.FILLER] = _fb


def test_priority_round_has_no_iteration_cap():
    """The bug this closes (2026-08-19): a since-removed
    PRIORITY_ROUND_ACTION_CAP=20 could silently end a priority round --
    letting the phase/step advance -- with real spells still on the stack.
    No cap exists in this loop now: this drives a priority round through
    more real stack activity than the old cap ever allowed (25 casts) and
    confirms it only ever ends with an empty stack, never truncates
    mid-resolution."""
    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    state.turn_player_idx = 0
    state.active_idx = 0

    ITEMS = 25  # comfortably past the old cap of 20
    pushed = []

    def _push(name):
        card_def = CardDef(name, CardType.INSTANT, None, None)

        def _resolve(s, cd):
            pushed.append(cd.name)

        def _do():
            push_to_stack(state, card_def, _resolve)
        return _do

    # P0 casts ITEMS filler spells in a row (retaining priority, rule 2),
    # then both players pass in pairs to resolve each stack item, then a
    # final pair to end the round on the now-empty stack.
    plan = [_push(f"filler{i}") for i in range(ITEMS)] + [None] * (ITEMS * 2 + 2)

    gen = _run_priority_round_gen(state)
    yields = 0
    try:
        next(gen)
        yields = 1
        for step in plan:
            gen.send(step)
            yields += 1
    except StopIteration:
        pass

    assert yields > 20, f"only {yields} yields -- test didn't actually exceed the old cap"
    assert state.stack == [], "priority round returned with the stack still non-empty"
    assert pushed == [f"filler{i}" for i in reversed(range(ITEMS))]  # LIFO: last pushed resolves first
    assert state.active_idx == state.turn_player_idx  # rule 1 invariant restored on clean exit


def test_speed_legal_turn_owner_vs_priority_holder():
    # speed_legal's Speed.SORCERY (and Speed.YOUR_TURN) branches must
    # refuse the non-turn player even when state.phase/state.stack alone
    # would say "legal" -- state.phase describes the TURN's phase, not
    # whichever player is being asked. Simulates a priority consult
    # (active_idx flipped away from turn_player_idx) without the full
    # priority round.
    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    state.phase = Phase.MAIN1
    state.turn_player_idx = 0
    state.active_idx = 0
    assert speed_legal(state, Speed.SORCERY)  # the turn player's own MAIN1, empty stack -- legal
    assert speed_legal(state, Speed.YOUR_TURN)
    assert speed_legal(state, Speed.INSTANT)  # always legal, regardless of turn ownership

    state.active_idx = 1  # simulating a priority consult of the OTHER player, mid the turn player's own MAIN1
    assert not speed_legal(state, Speed.SORCERY)  # refused -- not their turn, even though phase/stack still say MAIN1/empty
    assert not speed_legal(state, Speed.YOUR_TURN)
    assert speed_legal(state, Speed.INSTANT)  # unaffected -- instant speed never cares whose turn it is


def test_rule_500_4_mana_pool_clears_at_every_phase_boundary():
    # Rule 500.5: unused mana empties at every step/phase boundary for BOTH
    # players, with no exceptions.
    #
    # The policy below calls activate_mana_source DIRECTLY, bypassing the
    # action mask, so it still floats in DECLARE_ATTACKERS to prove the
    # ENGINE clears it there (the mask's own refusal to offer that float is
    # covered separately by test_speculative_mana_ability_is_main_phase_only).
    # Two pre-placed, already-untapped Mountains let this float mana at two
    # different phases and check it against every boundary in between.
    mana_pool_log = []  # one (phase, player0_pool, player1_pool) entry per NEW phase seen
    floated_at = set()

    def _mana_clear_policy(state):
        phase = state.phase
        if not mana_pool_log or mana_pool_log[-1][0] is not phase:
            mana_pool_log.append((phase, dict(state.players[0].mana_pool), dict(state.players[1].mana_pool)))
        if state.active_idx != 0:
            return None  # player 1 never acts; its float (below) is injected directly, not via an action
        mtn = next((p for p in state.battlefield if p.card_def.name == "Mountain" and not p.tapped), None)
        if mtn is None:
            return None
        if phase is Phase.MAIN1 and "main1" not in floated_at:
            floated_at.add("main1")
            state.players[1].mana_pool["W"] = 1  # the NON-active player's own float, checked alongside player 0's
            return lambda: mana.activate_mana_source(state, mtn)
        if phase is Phase.DECLARE_ATTACKERS and "declare_attackers" not in floated_at:
            floated_at.add("declare_attackers")
            return lambda: mana.activate_mana_source(state, mtn)
        return None

    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    state.active_idx = 0
    state.players[0].battlefield = [
        Permanent(CardDef("Mountain", CardType.LAND, None, EffectId.MOUNTAIN)),
        Permanent(CardDef("Mountain", CardType.LAND, None, EffectId.MOUNTAIN)),
    ]
    run_turn(state, _mana_clear_policy, combat_enabled=True)
    by_phase = {phase: (p0, p1) for phase, p0, p1 in mana_pool_log}
    assert by_phase[Phase.MAIN1] == ({}, {})  # nothing floated yet
    assert by_phase[Phase.BEGINNING_OF_COMBAT] == ({}, {})  # MAIN1's float (both players') cleared crossing into combat
    assert by_phase[Phase.DECLARE_ATTACKERS] == ({}, {})
    # No creature attacked, so the declare blockers and combat damage steps are skipped (508.8); DECLARE_ATTACKERS'
    # float is gone at the end of combat step -- 500.5 applies between combat steps
    assert Phase.DECLARE_BLOCKERS not in by_phase and Phase.COMBAT_DAMAGE not in by_phase
    assert by_phase[Phase.END_OF_COMBAT][0] == {}
    assert by_phase[Phase.MAIN2] == ({}, {})
    assert floated_at == {"main1", "declare_attackers"}  # both floats actually happened
    # player 0 lost MAIN1 R + DECLARE_ATTACKERS R (two clears) -> 2; player 1 lost only its MAIN1 W -> 1.
    assert state.players[0].mana_burnt_total == 2
    assert state.players[1].mana_burnt_total == 1
    # player 0's taps were tagged via real float_mana; player 1's W was injected directly, so never tagged.
    assert state.players[0].mana_burnt_total_single_pip == 2
    assert state.players[1].mana_burnt_total_single_pip == 0


def test_mana_mistake_burn_three_way_exemption():
    # PlayerState.mana_mistake_burn only counts a burn once
    # cost_paid_this_phase, triggers_fired_this_phase, AND the
    # on_mana_burn hook (if any) have all failed to justify it. Called
    # directly since this is pure conditional bookkeeping over already-set
    # flags.
    from game.turn import _empty_mana_pools

    def fresh_state(on_mana_burn=None):
        state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
        state.on_mana_burn = on_mana_burn
        return state

    # 1) Paid for something this phase -> exempt. Hook deliberately raises
    # if called, proving it's skipped entirely.
    state = fresh_state(on_mana_burn=lambda s, idx: (_ for _ in ()).throw(AssertionError("hook should not run")))
    state.players[0].mana_pool = {"R": 2}
    state.players[0].cost_paid_this_phase = True
    _empty_mana_pools(state)
    assert state.players[0].mana_mistake_burn == 0
    assert state.players[0].mana_burnt_total == 2  # unconditional diagnostic still tallies regardless
    assert state.players[0].cost_paid_this_phase is False  # reset for the next phase

    # 2) A trigger fired this phase (Writhing Chrysalis-style combat trick)
    # -> exempt, same hook-skipped guarantee as above.
    state = fresh_state(on_mana_burn=lambda s, idx: (_ for _ in ()).throw(AssertionError("hook should not run")))
    state.players[0].mana_pool = {"C": 1}
    state.players[0].triggers_fired_this_phase = True
    _empty_mana_pools(state)
    assert state.players[0].mana_mistake_burn == 0
    assert state.players[0].triggers_fired_this_phase is False  # reset for the next phase

    # 3) Nothing paid, nothing triggered, hook says something WAS legally
    # castable (e.g. declining a legal-but-suboptimal card) -> exempt.
    state = fresh_state(on_mana_burn=lambda s, idx: True)
    state.players[0].mana_pool = {"B": 1}
    _empty_mana_pools(state)
    assert state.players[0].mana_mistake_burn == 0

    # 4) Nothing paid, nothing triggered, hook says nothing was legally
    # castable -> genuine mistake, tallied.
    state = fresh_state(on_mana_burn=lambda s, idx: False)
    state.players[0].mana_pool = {"B": 2}
    _empty_mana_pools(state)
    assert state.players[0].mana_mistake_burn == 2

    # 5) No hook at all -> never tallies a mistake.
    state = fresh_state(on_mana_burn=None)
    state.players[0].mana_pool = {"G": 3}
    _empty_mana_pools(state)
    assert state.players[0].mana_mistake_burn == 0

    # The hook receives the right player_idx even when it's the non-active
    # player's pool being cleared.
    seen = []
    def hook(s, idx):
        seen.append((idx, dict(s.players[idx].mana_pool)))
        return False
    state = fresh_state(on_mana_burn=hook)
    state.active_idx = 0
    state.players[1].mana_pool = {"U": 1}  # the NON-active player's own pool
    _empty_mana_pools(state)
    assert seen == [(1, {"U": 1})]
    assert state.players[1].mana_mistake_burn == 1


def test_mana_burnt_this_turn_unconditional():
    # PlayerState.mana_burnt_this_turn is DELIBERATELY unconditional, unlike
    # mana_mistake_burn -- it tallies every burnt pip even when
    # cost_paid_this_phase would exempt mana_mistake_burn.
    from game.turn import _empty_mana_pools

    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    state.players[0].mana_pool = {"R": 2}
    state.players[0].cost_paid_this_phase = True  # would exempt mana_mistake_burn
    _empty_mana_pools(state)
    assert state.players[0].mana_mistake_burn == 0  # exempted, as before
    assert state.players[0].mana_burnt_this_turn == 2  # NOT exempted -- unconditional like mana_burnt_total

    # Accumulates across multiple phase-boundary clears within the same
    # turn -- reset only at turn start, not per-phase.
    state.players[0].mana_pool = {"U": 1}
    _empty_mana_pools(state)
    assert state.players[0].mana_burnt_this_turn == 3


def test_mana_burnt_this_turn_single_pip_per_pip_attribution():
    # rl.rewards.with_dense_mana_burn_penalty's actual input: sums whatever
    # remains TAGGED in mana_pool_single_pip at the moment of the burn, per
    # pip, not a whole-phase exclusion.
    from game.turn import _empty_mana_pools

    # (a) A single-pip source (Mountain): tagged, and burning it counts.
    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    state.active_idx = 0
    mountain = Permanent(registry.CARD_DEFS["Mountain"])
    state.players[0].battlefield = [mountain]
    mana.activate_mana_source(state, mountain)
    assert state.players[0].mana_pool_single_pip == {"R": 1}
    _empty_mana_pools(state)
    assert state.players[0].mana_burnt_this_turn == 1
    assert state.players[0].mana_burnt_this_turn_single_pip == 1
    assert state.players[0].mana_pool_single_pip == {}  # cleared alongside mana_pool

    # (b) Priest of Titania's burst, with another Elf out: a multi-symbol
    # event, never tagged, so burning it never counts.
    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    state.active_idx = 0
    priest = Permanent(registry.CARD_DEFS["Priest of Titania"])
    elves = Permanent(registry.CARD_DEFS["Llanowar Elves"])
    state.players[0].battlefield = [priest, elves]
    mana.activate_mana_source(state, priest)  # 2 G: itself + the other Elf
    assert state.players[0].mana_pool == {"G": 2}
    assert state.players[0].mana_pool_single_pip == {}
    _empty_mana_pools(state)
    assert state.players[0].mana_burnt_this_turn == 2
    assert state.players[0].mana_burnt_this_turn_single_pip == 0

    # (b2) Confirmed edge case (owner-approved): Priest ALONE, no other
    # Elves out, resolves to exactly 1 G -- a genuine 1-symbol event, so IS
    # tagged, same as any other single-pip source. Not a bug to guard
    # against.
    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    state.active_idx = 0
    priest = Permanent(registry.CARD_DEFS["Priest of Titania"])
    state.players[0].battlefield = [priest]
    mana.activate_mana_source(state, priest)  # 1 G: just itself
    assert state.players[0].mana_pool_single_pip == {"G": 1}
    _empty_mana_pools(state)
    assert state.players[0].mana_burnt_this_turn_single_pip == 1

    # (c) MIXED phase: Priest's multi-symbol burst AND a Mountain both
    # tapped and burnt the same phase -- only the Mountain's 1 tagged pip
    # is counted.
    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    state.active_idx = 0
    priest = Permanent(registry.CARD_DEFS["Priest of Titania"])
    elves = Permanent(registry.CARD_DEFS["Llanowar Elves"])
    mountain = Permanent(registry.CARD_DEFS["Mountain"])
    state.players[0].battlefield = [priest, elves, mountain]
    mana.activate_mana_source(state, priest)   # 2 G (untagged)
    mana.activate_mana_source(state, mountain)  # 1 R (tagged)
    _empty_mana_pools(state)
    assert state.players[0].mana_burnt_this_turn == 3
    assert state.players[0].mana_burnt_this_turn_single_pip == 1  # only the Mountain's pip

    # (d) Spend-order: Priest's burst (untagged) plus 2 avoidable
    # single-pip taps (tagged) float together; spending what the burst
    # alone covers consumes untagged pips first, leaving the 2 tagged
    # pips correctly blamed.
    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    state.active_idx = 0
    mana.float_mana(state, ["G", "G", "G"])  # simulates Priest's 3-symbol burst -- untagged
    mana.float_mana(state, ["G"])  # 2 separate single-pip taps -- tagged
    mana.float_mana(state, ["G"])
    assert state.players[0].mana_pool == {"G": 5}
    assert state.players[0].mana_pool_single_pip == {"G": 2}
    for _ in range(3):  # spend exactly what Priest's burst alone covered
        mana.spend_one_pip(state, "G")
    assert state.players[0].mana_pool == {"G": 2}
    assert state.players[0].mana_pool_single_pip == {"G": 2}  # untouched -- untagged spent first
    _empty_mana_pools(state)
    assert state.players[0].mana_burnt_this_turn == 2
    assert state.players[0].mana_burnt_this_turn_single_pip == 2  # both avoidable taps blamed


def test_mana_burn_state_resets_at_turn_boundary():
    # _run_turn_gen resets all three per-turn mana-burn tracking fields for
    # BOTH players at the start of every new turn. run_turn drives exactly
    # ONE turn directly (no pregame phase), so a plain "always pass"
    # choose_action is safe for the whole turn. This test is specifically
    # about the RESET, not accumulation (covered elsewhere).
    state = new_multiplayer_game_state(
        decklists=[[("Mountain", 20)], [("Mountain", 20)]],
        starting_player_idx=0, rng=random.Random(0),
    )
    # Fabricated leftover values -- the only question here is whether
    # _run_turn_gen's turn-start block zeroes them for BOTH players.
    state.players[0].mana_burnt_this_turn = 5
    state.players[0].mana_burnt_this_turn_single_pip = 5
    state.players[0].mana_burn_penalty_credited = 0.3
    state.players[1].mana_burnt_this_turn = 2
    state.players[1].mana_burnt_this_turn_single_pip = 2
    state.players[1].mana_burn_penalty_credited = 0.1

    seen_at_first_yield = {}

    def _pass_and_snoop(state):
        if not seen_at_first_yield:
            seen_at_first_yield["p0"] = state.players[0].mana_burnt_this_turn
            seen_at_first_yield["p0_single_pip"] = state.players[0].mana_burnt_this_turn_single_pip
            seen_at_first_yield["p0_credited"] = state.players[0].mana_burn_penalty_credited
            seen_at_first_yield["p1"] = state.players[1].mana_burnt_this_turn
            seen_at_first_yield["p1_single_pip"] = state.players[1].mana_burnt_this_turn_single_pip
            seen_at_first_yield["p1_credited"] = state.players[1].mana_burn_penalty_credited
        return  # always pass -- nothing to play from a bare opening hand

    run_turn(state, choose_action=_pass_and_snoop, combat_enabled=False)
    assert seen_at_first_yield == {
        "p0": 0, "p0_single_pip": 0, "p0_credited": 0.0,
        "p1": 0, "p1_single_pip": 0, "p1_credited": 0.0,
    }, (
        "both players' per-turn mana-burn tracking must already be reset by the very first "
        "decision point of the new turn, for both players, not just the turn owner"
    )


def test_mana_floated_in_real_end_step_swept_same_turn():
    # Phase.END runs a REAL end-step priority round (rule 513) before
    # cleanup, so mana floated there is swept by the SAME turn's
    # _empty_mana_pools rather than persisting unswept into the next turn's
    # reset. Proves the float is counted for the SAME turn.
    state = new_multiplayer_game_state(
        decklists=[[("Mountain", 20)], [("Mountain", 20)]],
        starting_player_idx=0, rng=random.Random(0),
    )
    mountain = Permanent(registry.CARD_DEFS["Mountain"])
    state.players[0].battlefield = [mountain]

    floated = {"done": False}

    def _float_once_in_end_step_then_pass(state):
        if state.pending_resolution is not None:
            name = resolution.discard_options(state)[0]
            return lambda: resolution.execute_discard_option(state, name)
        if not floated["done"] and state.phase is Phase.END and not state.in_cleanup:
            floated["done"] = True
            return lambda: mana.activate_mana_source(state, mountain)
        return None  # always pass otherwise -- nothing else to play from a bare opening hand

    run_turn(state, choose_action=_float_once_in_end_step_then_pass, combat_enabled=False)
    assert floated["done"]
    assert state.players[0].mana_burnt_this_turn_single_pip == 1
    assert state.players[0].mana_pool_single_pip == {}  # cleared alongside mana_pool


def test_speculative_mana_ability_is_main_phase_only():
    # AUTHORIZED SIMPLIFICATION (D-75; owner-approved 2026-08-17, see
    # drl_env._actions_mana._mana_timing_legal): SPECULATIVE floating -- a mana
    # ability activated with no payment open -- is restricted to the active
    # player's own main phase. Real 605.1a/605.3b allows it in any priority
    # window. Payment-time activation (601.2g) stays legal in every phase and is
    # covered by test_mana_ability_legal_mid_pay_unless.
    #
    # This REPLACES the old test_mana_ability_illegal_during_cleanup and its own
    # separate 2026-08-10 simplification (mana abilities revoked while
    # state.in_cleanup, so floated mana could not dodge the burn signal there).
    # Cleanup is not a main phase and no payment is open in it, so the new rule
    # already excludes it -- the flag check is gone, one deviation fewer, and the
    # cleanup case is asserted below as a consequence rather than a special case.
    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    mountain = Permanent(registry.CARD_DEFS["Mountain"])
    state.battlefield = [mountain]
    legal = _mana_ability_legal("Mountain", None)

    # Ground truth (mana_ability_options) says the source is available in
    # every case below -- only the drl_env-facing timing gate differs.
    for phase in (Phase.MAIN1, Phase.MAIN2):
        state.phase = phase
        assert legal(state), f"speculative float must be legal in {phase}"
        assert ("Mountain", None) in mana.mana_ability_options(state)

    for phase in (Phase.UPKEEP, Phase.DRAW, Phase.DECLARE_ATTACKERS,
                  Phase.COMBAT_DAMAGE, Phase.END):
        state.phase = phase
        assert not legal(state), f"speculative float must be illegal in {phase}"
        assert ("Mountain", None) in mana.mana_ability_options(state), "source availability is unchanged"

    # Not the opponent's main phase either -- "the ACTIVE player's own main
    # phase" is turn ownership, not merely the phase.
    state.phase = Phase.MAIN1
    state.active_idx = 1
    assert not legal(state), "the non-turn player may not speculatively float in the turn player's main phase"

    # Cleanup, now a consequence of the phase rule rather than its own flag.
    state.active_idx = 0
    state.in_cleanup = True
    state.phase = Phase.END
    assert not legal(state)


def test_madness_decision_from_forced_cleanup_discard_still_resolves():
    # A card discarded via cleanup's forced hand-size discard queues a
    # Madness cast-or-graveyard decision like any other discard.
    # No one gets priority in cleanup otherwise; the trigger gives a priority
    # round (514.3a), in which this decision resolves. Declines the cast -- this test is about the decision
    # reaching a real pending_resolution, not completing a cast (see
    # test_kitchen_imp_madness_cast_from_discard for that).
    state = new_multiplayer_game_state(
        decklists=[[("Mountain", 20)], [("Mountain", 20)]],
        starting_player_idx=0, rng=random.Random(0),
    )
    state.players[0].hand = [registry.CARD_DEFS["Mountain"]] * 7 + [registry.CARD_DEFS["Kitchen Imp"]]
    assert len(state.players[0].hand) == 8  # 1 over HAND_SIZE_LIMIT -- cleanup must force exactly 1 discard

    madness_decision_seen = {"done": False}

    def _discard_kitchen_imp_then_decline_madness(state):
        pending = state.pending_resolution
        if pending is not None and pending["kind"] == "discard":
            return lambda: resolution.execute_discard_option(state, "Kitchen Imp")
        if pending is not None and pending["kind"] == "madness_decision":
            madness_decision_seen["done"] = True
            return lambda: execute_madness_decline(state)
        return None  # always pass otherwise

    run_turn(state, choose_action=_discard_kitchen_imp_then_decline_madness, combat_enabled=False)
    assert madness_decision_seen["done"]
    assert not any(c.name == "Kitchen Imp" for c in state.players[0].hand)
    assert any(c.name == "Kitchen Imp" for c in state.players[0].graveyard)  # declined -> exile to graveyard


def test_mana_left_in_a_cleanup_step_empties_before_the_next_one():
    """514.3a's priority round ends that cleanup step, so its unspent mana is gone (500.5) when another begins."""
    state = new_multiplayer_game_state(
        decklists=[[("Mountain", 20)], [("Mountain", 20)]],
        starting_player_idx=0, rng=random.Random(0),
    )
    state.players[0].hand = [registry.CARD_DEFS["Mountain"]] * 7 + [registry.CARD_DEFS["Kitchen Imp"]]
    pools = []  # player 0's {R} at each cleanup discard

    def choose(state):
        pending = state.pending_resolution
        if pending is not None and pending["kind"] == "discard":
            pools.append(state.players[0].mana_pool.get("R", 0))
            name = "Kitchen Imp" if len(pools) == 1 else "Mountain"
            return lambda: resolution.execute_discard_option(state, name)
        if pending is not None and pending["kind"] == "madness_decision":
            def leave_mana_and_an_eighth_card():
                execute_madness_decline(state)
                state.players[0].mana_pool["R"] = 1
                state.players[0].hand.append(registry.CARD_DEFS["Mountain"])
            return leave_mana_and_an_eighth_card
        return None

    run_turn(state, choose_action=choose, combat_enabled=False)
    assert pools == [0, 0]


def test_a_game_plays_full_turns_unless_told_otherwise():
    """Every step of the turn that gives priority comes up with no argument asking for it: upkeep, combat and main 2."""
    seen = []

    def choose(state):
        if state.pending_resolution is not None and state.pending_resolution["kind"] == "mulligan_decision":
            return lambda: resolution.execute_mulligan_keep(state)
        if state.pending_resolution is not None:  # cleanup's discard
            return lambda: resolution.execute_discard_option(state, "Mountain")
        if state.phase not in seen:
            seen.append(state.phase)
        return None

    run_multiplayer_game([[("Mountain", 20)], [("Mountain", 20)]], random.Random(0), 0, choose, horizon=2)
    assert {Phase.UPKEEP, Phase.DRAW, Phase.MAIN1, Phase.BEGINNING_OF_COMBAT, Phase.MAIN2, Phase.END} <= set(seen)


def test_on_mana_burn_hook_wired_through_run_multiplayer_game():
    # Integration check that run_multiplayer_game's on_mana_burn kwarg
    # really reaches _empty_mana_pools. Mono-Mountain deck, no spells: play
    # a land, tap it once in MAIN1, then always Pass -- the float is a live
    # candidate mistake the moment it clears.
    tapped_once = []
    calls = []

    def _play_then_tap_then_pass(state):
        if state.pending_resolution is not None and state.pending_resolution["kind"] == "mulligan_decision":
            return lambda: resolution.execute_mulligan_keep(state)  # both players always keep
        if state.active_idx != 0:
            return None
        if state.lands_played_this_turn == 0 and any(c.name == "Mountain" for c in state.hand):
            return lambda: play_land_from_hand(state, registry.CARD_DEFS["Mountain"])
        if not tapped_once:
            mtn = next((p for p in state.battlefield if p.card_def.name == "Mountain" and not p.tapped), None)
            if mtn is not None:
                tapped_once.append(True)
                return lambda: mana.activate_mana_source(state, mtn)
        return None

    def _hook(state, player_idx):
        calls.append(player_idx)
        return False  # a mono-land deck has nothing to cast, ever

    state = run_multiplayer_game(
        decklists=[[("Mountain", 20)], [("Mountain", 20)]],
        rng=random.Random(0), starting_player_idx=0,
        choose_action=_play_then_tap_then_pass, horizon=1, on_mana_burn=_hook,
    )
    assert tapped_once  # the tap actually happened
    assert 0 in calls  # the hook was actually consulted for player 0's own burn
    assert state.players[0].mana_mistake_burn == 1


def test_cast_then_pay_end_to_end_with_an_empty_pool():
    # The headline sequence, through the REAL action table: with NOTHING
    # floating and two untapped Mountains, casting Lightning Bolt is
    # already legal (601.2e); its target is chosen first (601.2c), with no
    # mana ability legal meanwhile; then the payment window is where the
    # Mountain gets tapped (601.2g), and the pool spend finishes it (601.2h).
    from drl_env import build_action_table, legal_action_mask
    from game.resolution import execute_choose_any_target_player

    actions = build_action_table([("Mountain", 4), ("Lightning Bolt", 2)], registry.EFFECT_REGISTRY)
    cast_idx = next(i for i, (n, _l, _e) in enumerate(actions) if n == "Cast Lightning Bolt")
    tap_idx = next(i for i, (n, _l, _e) in enumerate(actions) if n == "Tap Mountain")

    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    state.phase = Phase.MAIN1
    state.battlefield = [Permanent(registry.CARD_DEFS["Mountain"]),
                         Permanent(registry.CARD_DEFS["Mountain"])]
    state.hand = [registry.CARD_DEFS["Lightning Bolt"]]
    assert state.mana_pool == {}

    assert legal_action_mask(state, actions)[cast_idx], "castable off untapped lands, nothing floating"
    actions[cast_idx][2](state)
    assert state.pending_resolution["kind"] == "choose_any_target"
    assert not legal_action_mask(state, actions)[tap_idx], "no mana ability while the target is chosen"
    execute_choose_any_target_player(state, 1)
    assert state.pending_resolution["kind"] == "pay_cost"
    assert state.pending_resolution["remaining"] == {"R": 1}
    assert state.pending_resolution["announced"] == {"R": 1}, "announced is stashed for the strand bug report"

    # The mana ability is legal DURING the payment.
    assert legal_action_mask(state, actions)[tap_idx]
    actions[tap_idx][2](state)
    assert state.mana_pool == {"R": 1}

    # Spend it. Nothing reached the stack before this point (601.2i).
    assert not state.stack, "nothing reaches the stack until the cost is paid"
    mana.execute_pool_spend(state, "R")
    assert state.mana_pool == {}
    assert state.pending_resolution is None and [e["card_def"].name for e in state.stack] == ["Lightning Bolt"]


def test_opponent_never_acts_inside_the_cast_window():
    # CR 601.2 is atomic: no player receives priority between announcing a
    # spell and it becoming cast, so the opponent cannot respond until it
    # is ON THE STACK (601.2i, 117.3c). Cast-then-pay makes that window
    # much longer (it now contains every tap), so the invariant is pinned
    # explicitly.
    #
    # Two mechanisms hold it: a player who takes an ACTION keeps priority
    # (only a Pass flips active_idx), and Pass is illegal while a
    # resolution is pending.
    from drl_env import build_action_table, legal_action_mask
    from game.resolution import execute_choose_any_target_player

    actions = build_action_table([("Mountain", 4), ("Lightning Bolt", 2)], registry.EFFECT_REGISTRY)
    cast_idx = next(i for i, (n, _l, _e) in enumerate(actions) if n == "Cast Lightning Bolt")
    pass_idx = next(i for i, (n, _l, _e) in enumerate(actions) if n == "Pass")

    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    state.phase = Phase.MAIN1
    state.battlefield = [Permanent(registry.CARD_DEFS["Mountain"])]
    state.hand = [registry.CARD_DEFS["Lightning Bolt"]]
    caster = state.active_idx

    actions[cast_idx][2](state)
    assert state.pending_resolution["kind"] == "choose_any_target"
    assert state.active_idx == caster, "announcing must not hand priority to anyone"
    assert not legal_action_mask(state, actions)[pass_idx], "Pass is illegal while the target is chosen"
    execute_choose_any_target_player(state, 1)
    assert state.pending_resolution["kind"] == "pay_cost"
    assert state.active_idx == caster
    assert not legal_action_mask(state, actions)[pass_idx], (
        "Pass is illegal mid-payment, which is what stops the phase -- and priority -- "
        "advancing out from under an in-flight cast"
    )

    # Take the whole payment; priority never leaves the caster at any point.
    tap_idx = next(i for i, (n, _l, _e) in enumerate(actions) if n == "Tap Mountain")
    actions[tap_idx][2](state)
    assert state.active_idx == caster
    assert not legal_action_mask(state, actions)[pass_idx], "still sealed mid-payment"
    mana.execute_pool_spend(state, "R")
    assert state.pending_resolution is None and len(state.stack) == 1
    assert state.active_idx == caster, "priority never left the caster for the whole cast"


def _third_draw_triggers(player):
    """Draw three cards, one at a time: how many Sneaky Snackers are waiting to return after each."""
    player.graveyard.append(registry.CARD_DEFS["Sneaky Snacker"])
    queued = []
    for _ in range(3):
        player.draw(1)
        queued.append(len(player.trigger_queue))
    return queued


@pytest.mark.parametrize("drawn_last_turn", [1, 2, 3])
def test_draws_on_your_own_turn_do_not_count_on_the_opponents(drawn_last_turn):
    # "your third card in a turn": each turn counts its own draws, for both players
    island = registry.CARD_DEFS["Island"]
    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    me = state.players[0]
    me.library = [island] * 10
    start_turn(state)
    me.draw(drawn_last_turn)

    state.active_idx = 1
    start_turn(state)  # the opponent's turn
    assert _third_draw_triggers(me) == [0, 0, 1]


def test_the_opening_hand_does_not_count_on_the_opponents_first_turn():
    state = new_multiplayer_game_state([[("Island", 20)]] * 2, starting_player_idx=0, rng=random.Random(0))
    start_turn(state)  # the starting player's turn
    assert _third_draw_triggers(state.players[1]) == [0, 0, 1]


def _seats_asked(state, answers):
    """Run a priority round, giving these answers in turn (None is a pass): the seat asked for each, and for the next."""
    gen = _run_priority_round_gen(state)
    next(gen)
    asked = [state.active_idx]
    for answer in answers:
        gen.send(answer)
        asked.append(state.active_idx)
    return asked


@pytest.mark.parametrize("turn_player", [0, 1])
def test_the_turn_player_has_priority_after_a_resolution_that_asked_its_caster(turn_player):
    # 117.3b: the active player receives priority after a spell or ability resolves, whoever answered its last choice
    caster = 1 - turn_player
    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    state.turn_player_idx, state.active_idx = turn_player, caster
    state.hand = [registry.CARD_DEFS["Brainstorm"]]
    state.library = [registry.CARD_DEFS["Island"]] * 5
    push_to_stack(state, registry.CARD_DEFS["Brainstorm"], cast_brainstorm)

    def put_back():
        resolution.execute_put_on_top_option(state, "Island")

    asked = _seats_asked(state, [None, None, put_back, put_back])
    assert asked == [turn_player, caster, caster, caster, turn_player]


def test_the_turn_player_has_priority_after_declining_to_pay_for_spell_pierce():
    state = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    state.turn_player_idx = 0
    state.players[1].hand = [registry.CARD_DEFS["Spell Pierce"]]
    push_to_stack(state, CardDef("Spell", CardType.SORCERY, None, None), lambda s, cd: None)  # the turn player's
    state.active_idx = 1
    cast_spell_pierce(state, registry.CARD_DEFS["Spell Pierce"])
    resolution.execute_choose_stack_target_option(state, state.stack[0])

    asked = _seats_asked(state, [None, None, lambda: resolution.pay_unless_decline(state)])
    assert asked == [0, 1, 0, 0] and state.stack == []


def _play_mulligans(wanted):
    """Plays the pregame, seat i mulliganing wanted[i] times: [(seat, kind of decision, its hand size)], and the state."""
    state = new_multiplayer_game_state([[("Mountain", 20)], [("Mountain", 20)]], starting_player_idx=0, rng=random.Random(0))
    asked = []
    for s in _pregame_decisions(state):
        kind = s.pending_resolution["kind"]
        asked.append((s.active_idx, kind.removeprefix("mulligan_"), len(s.hand)))
        if kind == "mulligan_bottom":
            resolution.execute_bottom_option(s, "Mountain")
        elif s.mulligans_taken < wanted[s.active_idx]:
            resolution.execute_mulligan_take(s)
        else:
            resolution.execute_mulligan_keep(s)
    return asked, state


def _pregame_decisions(state):
    gen = _run_mulligan_gen(state)
    with contextlib.suppress(StopIteration):
        next(gen)
        while True:
            yield state
            gen.send(lambda: None)


def test_mulligan_declarations_alternate_and_every_hand_decided_on_has_seven_cards():
    # 103.5: both declare before either mulligans; a mulligan's cards go on the bottom only once the new hand is kept
    asked, state = _play_mulligans([1, 1])
    assert asked == [
        (0, "decision", 7), (1, "decision", 7), (0, "decision", 7), (0, "bottom", 7), (1, "decision", 7), (1, "bottom", 7),
    ]
    assert [len(p.hand) for p in state.players] == [6, 6] and state.active_idx == 0


def test_a_player_who_kept_is_not_asked_again():
    asked, state = _play_mulligans([0, 2])
    assert [(seat, kind) for seat, kind, _hand in asked] == [
        (0, "decision"), (1, "decision"), (1, "decision"), (1, "decision"), (1, "bottom"), (1, "bottom"),
    ]
    assert [len(p.hand) for p in state.players] == [7, 5]


def test_the_owners_example_of_one_and_two_mulligans():
    asked, state = _play_mulligans([1, 2])
    assert asked == [
        (0, "decision", 7), (1, "decision", 7),  # both mulligan
        (0, "decision", 7), (0, "bottom", 7),  # player 1 keeps: 1 card on the bottom
        (1, "decision", 7),  # player 2 mulligans again
        (1, "decision", 7), (1, "bottom", 7), (1, "bottom", 6),  # and keeps: 2 cards on the bottom
    ]
    assert [len(p.hand) for p in state.players] == [6, 5]


def test_no_hand_is_drawn_until_both_players_have_declared():
    state = new_multiplayer_game_state([[("Mountain", 20)], [("Mountain", 20)]], starting_player_idx=0, rng=random.Random(0))
    first_hand = state.players[0].hand
    decisions = _pregame_decisions(state)
    resolution.execute_mulligan_take(next(decisions))
    assert next(decisions).active_idx == 1
    assert state.players[0].hand is first_hand


def test_there_is_no_eighth_mulligan():
    # 103.5: after the seventh the opening hand is zero cards, so there is nothing left to decide
    asked, state = _play_mulligans([99, 0])
    assert state.players[0].mulligans_taken == 7 and state.players[0].hand == []
    assert [kind for seat, kind, _hand in asked if seat == 0] == ["decision"] * 7 + ["bottom"] * 7


def test_the_player_on_the_play_has_no_first_draw_step():
    # 103.8a, 500.11: skipped as though it didn't exist -- no phase, no priority for either player, no draw
    prompted, log = set(), []

    def choose_action(state):
        if state.pending_resolution is not None:
            if state.pending_resolution["kind"] == "mulligan_decision":
                return lambda: resolution.execute_mulligan_keep(state)
            return lambda: resolution.execute_discard_option(state, resolution.discard_options(state)[0])
        prompted.add((state.turn_number, state.phase))
        return None

    run_multiplayer_game([[("Mountain", 20)], [("Mountain", 20)]], random.Random(0), 0, choose_action, horizon=3,
                         combat_enabled=True, event_log=log)
    assert {turn for turn, phase in prompted if phase is Phase.UPKEEP} == {1, 2, 3}
    assert {turn for turn, phase in prompted if phase is Phase.DRAW} == {2, 3}
    began = [e["turn"] for e in log if e["kind"] == "phase_change" and e["phase"] == "draw"]
    drew = [e["turn"] for e in log if e.get("reason") == "draw" and e["turn"] > 0]
    assert began == drew == [2, 3]
