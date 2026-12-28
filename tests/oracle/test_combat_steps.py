"""The combat phase's steps (506.1), driven through the engine's own turn loop (game.turn._run_turn_gen): the beginning
of combat (507) and end of combat (511) steps with their priority, 508.8's skipped steps, the declaration of attackers
as the declare attackers step's turn-based action (508.1, before its priority, 508.2) and 511.3's removal from combat.
Rules of the turn, not of a card: the cards here only give the players something to attack with or to cast."""
from .harness import Game, Phase, seat


def _step(g, seen=None):
    """Answer one decision: a declaration is closed with nothing declared, anything else is passed. `seen` collects the
    steps in which a decision came, in order."""
    if seen is not None and (not seen or seen[-1] is not g.state.phase):
        seen.append(g.state.phase)
    if g.pending == "declare_attackers":
        g.do("Done attacking")
    elif g.pending == "declare_blockers":
        g.do("Done blocking")
    else:
        g.pass_()


def _to(g, phase, seen=None):
    while g.state.phase is not phase:
        _step(g, seen)


def test_combat_has_a_beginning_and_an_end_step_with_priority():
    """507.1-507.2 and 511.1: the beginning of combat and end of combat steps have no turn-based action (in a two-player
    game), only priority, so an instant can be cast in each, by either player. An attacking creature stays in combat
    through the end of combat step and is removed from combat as it ends (511.3)."""
    g = Game(me=seat(bf=["Mountain", "Mountain", "Guttersnipe"], hand=["Lightning Bolt"]),
             opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]))
    g.play_turn()
    _to(g, Phase.BEGINNING_OF_COMBAT)
    assert g.pending is None and g.state.active_idx == 0 and g.can("Cast Lightning Bolt")
    g.pass_()
    assert g.state.active_idx == 1 and g.can("Cast Lightning Bolt")
    g.pass_()
    assert g.state.phase is Phase.DECLARE_ATTACKERS and g.pending == "declare_attackers"
    snipe = g.perm("Guttersnipe")
    g.pick(snipe)
    g.do("Done attacking")
    _to(g, Phase.END_OF_COMBAT)
    assert g.opp.life_total == 18 and g.me.attackers == [snipe] and g.can("Cast Lightning Bolt")
    g.pass_()
    assert g.state.active_idx == 1 and g.can("Cast Lightning Bolt")
    g.pass_()
    assert g.state.phase is Phase.MAIN2 and g.me.attackers == [] and g.me.blocked_by == {}


def test_with_no_attackers_the_declare_blockers_and_combat_damage_steps_are_skipped():
    """508.8: "If no creatures are declared as attackers or put onto the battlefield attacking, skip the declare blockers
    and combat damage steps." The end of combat step is not skipped."""
    g = Game(me=seat(bf=["Guttersnipe"]))
    seen = []
    g.play_turn()
    while not g.round_over:
        _step(g, seen)
    assert seen == [Phase.UPKEEP, Phase.DRAW, Phase.MAIN1, Phase.BEGINNING_OF_COMBAT, Phase.DECLARE_ATTACKERS,
                    Phase.END_OF_COMBAT, Phase.MAIN2, Phase.END]


def test_an_attacker_removed_from_combat_before_blocks_still_leaves_the_blockers_and_damage_steps():
    """508.8 skips the steps only if no creature was declared as an attacker: one declared and then removed from combat
    (Bolted in the declare attackers step, 506.4) still leaves the declare blockers and combat damage steps."""
    g = Game(me=seat(bf=["Guttersnipe"]), opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]))
    seen = []
    g.play_turn()
    _to(g, Phase.DECLARE_ATTACKERS, seen)
    g.pick(g.perm("Guttersnipe"))
    g.do("Done attacking")
    g.pass_()  # to the opponent
    g.cast("Cast Lightning Bolt", g.perm("Guttersnipe"))
    g.resolve()
    assert g.perm("Guttersnipe") is None and g.me.attackers == []
    while not g.round_over:
        _step(g, seen)
    assert seen[seen.index(Phase.DECLARE_ATTACKERS) + 1:] == [Phase.DECLARE_BLOCKERS, Phase.COMBAT_DAMAGE,
                                                              Phase.END_OF_COMBAT, Phase.MAIN2, Phase.END]


def test_attackers_are_declared_before_priority_and_never_after_it():
    """508.1 and 508.2: as the declare attackers step begins the turn player declares attackers, a turn-based action, and
    only then gets priority. While attackers are being declared nothing else can be done, and once anyone has had
    priority no attacker can be added, not even after the opponent acts (D-99)."""
    g = Game(me=seat(bf=["Mountain", "Guttersnipe", "Kitchen Imp"], hand=["Lightning Bolt"]),
             opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]))
    g.play_turn()
    _to(g, Phase.DECLARE_ATTACKERS)
    snipe, imp = g.perm("Guttersnipe"), g.perm("Kitchen Imp")
    assert set(g.labels()) == {"Attack: Guttersnipe (slot 1)", "Attack: Kitchen Imp (slot 1)", "Done attacking"}  # no Bolt
    assert g.can_target(snipe) and g.can_target(imp)
    g.pick(snipe)
    g.do("Done attacking")
    assert g.pending is None and g.can("Cast Lightning Bolt") and g.targets() == [] and not g.can("Attack: Kitchen Imp (slot 1)")
    g.pass_()  # to the opponent, who acts
    g.cast("Cast Lightning Bolt", "Target any: opponent")
    g.resolve()
    assert g.state.phase is Phase.DECLARE_ATTACKERS and g.state.active_idx == 0 and g.me.life_total == 17
    assert g.targets() == [] and not [lab for lab in g.labels() if lab.startswith("Attack: ")] and g.me.attackers == [snipe]
