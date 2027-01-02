"""Per-card record scenarios, board state: stats diffs, mana, taps, life, damage and combat, each public (seat 0 acts).

A stats event is a permanent's board state after it changed (one diff over both battlefields at each state-based
check); an Aura has no keyword of its own, the creature it enchants has what it grants. State-based actions are
checked only when a player would receive priority (704.3), so a spell's last step, going to its graveyard (608.2n),
comes before a creature it killed dies (D-85); and a trigger a mana ability set off waits for its mana (605.3b,
D-87). A player's life lost by damage, lost outright (Vampire's Kiss) and gained are three reasons."""
from game import resolution, scenario as S
from game import turn as T
from game.effects import combat as CB
from game.effects.stack import resolve_top_of_stack
from game.effects.state_based import check_state_based_actions
from game.resolution.handlers_combat import declare_blocker_assignment
from game.turn import Phase
from support import record_check as RC
from support.record_scenes import ability, act, board, cast, check, enter, ev, move, pay, resolve, rows, stats

ELVES = ("Llanowar Elves", 1, 0)


def test_rancor_pumps_and_grants_trample_and_unexpected_fangs_adds_counters():
    st = board(S.seat(hand=["Rancor", "Unexpected Fangs"], bf=["Llanowar Elves"]), pool0={"G": 1, "B": 2})
    table = rows("Rancor", "Unexpected Fangs", "Llanowar Elves")
    for label in ("Cast Rancor", "Cast Unexpected Fangs"):
        act(st, table, label)
        resolution.execute_choose_any_target_creature(st, 0, "Llanowar Elves", 1)
        pay(st)
        resolve_top_of_stack(st)
        check_state_based_actions(st)
    check(st, [
        cast("Rancor", 0, targets=[("perm", *ELVES)]), resolve("Rancor", 0), enter("Rancor", 0, "stack"),
        stats(ELVES, 3, 1, keywords=["trample"]),
        stats(("Rancor", 1, 0), creature=False, attached=ELVES),
        cast("Unexpected Fangs", 0, targets=[("perm", *ELVES)]), resolve("Unexpected Fangs", 0),
        move("Unexpected Fangs", 0, "stack", "graveyard", "resolve"),
        stats(ELVES, 4, 2, keywords=["lifelink", "trample"], counters={"+1/+1": 1, "lifelink": 1}),
    ])


def test_mana_made_with_no_payment_open_is_a_mana_event():
    st = board(S.seat(bf=["Mountain"]))
    act(st, rows("Mountain"), "Tap Mountain")
    check(st, [ev("mana", source=("Mountain", 1, 0), produced=["R"], tapped=True)])
    assert st.players[0].mana_pool["R"] == 1


def test_chromatic_stars_draw_trigger_waits_for_its_mana():
    """D-87: a mana ability resolves at once (605.3b) and no player receives priority until it has, so Chromatic
    Star's draw trigger, queued by its sacrifice, goes on the stack only once its colour is chosen: the mana's event
    comes first. Driven through the engine's own priority round (game.turn), which puts triggers on the stack."""
    st = board(S.seat(bf=["Chromatic Star", "Island"]), lib0=["Plains"])
    table = rows("Chromatic Star", "Island")
    loop = T._run_priority_round_gen(st)
    next(loop)
    for label in ("Tap Island", "Filter Chromatic Star, paying U", "Produce R"):
        loop.send(lambda label=label: act(st, table, label))
    check(st, [
        ev("mana", source=("Island", 1, 0), produced=["U"], tapped=True),
        move("Chromatic Star", 0, "battlefield", "graveyard", "sacrifice", slot=1),
        ev("mana", source=("Chromatic Star", 1, 0), produced=["R"], tapped=True),
        ability("Chromatic Star", 0, True, slot=1),
    ])
    assert [e["card_def"].name for e in st.stack] == ["Chromatic Star"] and st.players[0].mana_pool["R"] == 1


def test_vampires_kiss_is_a_loss_for_its_target_and_a_gain_for_its_caster():
    st = board(S.seat(hand=["Vampire's Kiss"]), pool0={"B": 1, "C": 1})
    act(st, rows("Vampire's Kiss"), "Cast Vampire's Kiss")
    resolution.execute_choose_target_player_option(st, 1)
    pay(st)
    resolve_top_of_stack(st)
    check(st, [
        cast("Vampire's Kiss", 0, targets=[("player", 1)]), resolve("Vampire's Kiss", 0),
        ev("life", player=1, amount=-2, total=18, reason="loss"),
        ev("life", player=0, amount=2, total=22, reason="gain"),
        enter("Blood", 0, None), enter("Blood", 0, None, slot=2),
        move("Vampire's Kiss", 0, "stack", "graveyard", "resolve"),
    ])


def test_sleep_of_the_dead_taps_and_its_creature_stays_tapped_through_the_next_untap_step():
    """The untap step is the turn event's; its stats event before says which creature doesn't untap (skip_untap)."""
    st = board(S.seat(hand=["Sleep of the Dead"]), S.seat(bf=["Llanowar Elves"]), pool0={"U": 3})
    elves = ("Llanowar Elves", 1, 1)
    act(st, rows("Sleep of the Dead"), "Cast Sleep of the Dead")
    resolution.execute_choose_any_target_creature(st, 1, "Llanowar Elves", 1)
    pay(st)
    resolve_top_of_stack(st)
    check_state_based_actions(st)
    st.active_idx = 1
    T.start_turn(st)
    T.untap_step(st)
    check_state_based_actions(st)
    check(st, [
        cast("Sleep of the Dead", 0, targets=[("perm", *elves)]), resolve("Sleep of the Dead", 0),
        ev("tap", perm=elves, tapped=True, reason="sleep_of_the_dead"),
        move("Sleep of the Dead", 0, "stack", "graveyard", "resolve"),
        stats(elves, 1, 1, skip_untap=True),
        ev("turn", player=1),
        stats(elves, 1, 1),
    ])
    assert [(e["turn"], e["phase"], e["tp"]) for e in st.record_log] == [(3, "main1", 0)] * 5 + [(4, "main1", 1)] * 2
    assert st.players[1].battlefield[0].tapped
    rebuild = RC.Rebuild(0, [60, 60])
    rebuild.battlefield[1][elves[:2]], rebuild.tapped[elves] = 1, False
    for event in st.record_log:
        if event["kind"] in ("tap", "stats", "turn"):
            rebuild.apply(event)
    assert rebuild.tapped[elves], "a reader of the record knows it stayed tapped"
    rebuild.apply(ev("turn", player=1))
    assert not rebuild.tapped[elves], "and that it untaps in the untap step after"


def test_damage_to_a_creature_is_a_damage_event():
    st = board(S.seat(hand=["Lightning Bolt"]), S.seat(bf=["Gurmag Angler"]), pool0={"R": 1})
    act(st, rows("Lightning Bolt"), "Cast Lightning Bolt")
    resolution.execute_choose_any_target_creature(st, 1, "Gurmag Angler", 1)
    pay(st)
    resolve_top_of_stack(st)
    check(st, [
        cast("Lightning Bolt", 0, targets=[("perm", "Gurmag Angler", 1, 1)]), resolve("Lightning Bolt", 0),
        ev("damage", source="Lightning Bolt", target=("Gurmag Angler", 1, 1), amount=3),
        move("Lightning Bolt", 0, "stack", "graveyard", "resolve"),
    ])


def test_a_creature_dealt_lethal_damage_dies_after_the_spell_has_resolved():
    st = board(S.seat(hand=["Lightning Bolt"]), S.seat(bf=["Llanowar Elves"]), pool0={"R": 1})
    act(st, rows("Lightning Bolt"), "Cast Lightning Bolt")
    resolution.execute_choose_any_target_creature(st, 1, "Llanowar Elves", 1)
    pay(st)
    resolve_top_of_stack(st)
    check_state_based_actions(st)
    check(st, [
        cast("Lightning Bolt", 0, targets=[("perm", "Llanowar Elves", 1, 1)]), resolve("Lightning Bolt", 0),
        ev("damage", source="Lightning Bolt", target=("Llanowar Elves", 1, 1), amount=3),
        move("Lightning Bolt", 0, "stack", "graveyard", "resolve"),
        move("Llanowar Elves", 1, "battlefield", "graveyard", "sba", slot=1),
    ])


def test_combat_attack_block_damage_and_life():
    st = board(S.seat(bf=["Kitchen Imp", "Guttersnipe"]), S.seat(bf=["Llanowar Elves"]))
    st.phase = Phase.DECLARE_ATTACKERS
    imp, snipe = st.players[0].battlefield
    CB.declare_attacker(st, imp)
    CB.declare_attacker(st, snipe)
    st.active_idx = 1
    declare_blocker_assignment(st, st.players[1].battlefield[0], lambda s: None)
    resolution.execute_choose_opponent_permanent_option(st, "Guttersnipe", 1)
    st.active_idx = 0
    CB.combat_damage_step(st)
    imp_ref, snipe_ref, elves = ("Kitchen Imp", 1, 0), ("Guttersnipe", 1, 0), ("Llanowar Elves", 1, 1)
    check(st, [
        ev("attack", attacker=imp_ref, tapped=True), ev("attack", attacker=snipe_ref, tapped=True),
        ev("block", blocker=elves, attacker=snipe_ref),
        ev("combat_damage", source=imp_ref, target=("player", 1), amount=2),
        ev("life", player=1, amount=-2, total=18, reason="damage"),
        ev("combat_damage", source=snipe_ref, target=elves, amount=2),
        ev("combat_damage", source=elves, target=snipe_ref, amount=1),
        move("Llanowar Elves", 1, "battlefield", "graveyard", "sba", slot=1),
    ])
