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


def _attack_with(g, *names):
    _to(g, Phase.DECLARE_ATTACKERS)
    for name in names:
        g.pick(g.perm(name))
    g.do("Done attacking")


def test_without_a_first_striker_there_is_one_combat_damage_step():
    """510.4: the first-strike combat damage step comes only if an attacking or blocking creature has first strike as
    combat damage begins. Guttersnipe attacks alone: the declare blockers step is followed by the one combat damage
    step."""
    g = Game(me=seat(bf=["Guttersnipe"]))
    seen = []
    g.play_turn()
    _attack_with(g, "Guttersnipe")
    _to(g, Phase.END_OF_COMBAT, seen)
    assert seen == [Phase.DECLARE_ATTACKERS, Phase.DECLARE_BLOCKERS, Phase.COMBAT_DAMAGE] and g.opp.life_total == 18


def test_a_bolt_between_the_two_combat_damage_steps_kills_the_regular_attacker():
    """510.4 and 510.3: with a first striker in combat there are two combat damage steps, and the first ends with
    priority. Reckless Lackey (first strike) and Guttersnipe attack unblocked: the Lackey's 1 is dealt first, and a
    Lightning Bolt cast then kills Guttersnipe before the second step, where it would have dealt its 2 (D-88)."""
    g = Game(me=seat(bf=["Reckless Lackey", "Guttersnipe"]), opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]))
    seen = []
    g.play_turn()
    _attack_with(g, "Reckless Lackey", "Guttersnipe")
    _to(g, Phase.FIRST_STRIKE_DAMAGE, seen)
    assert g.opp.life_total == 19
    g.pass_()  # to the opponent
    g.cast("Cast Lightning Bolt", g.perm("Guttersnipe"))
    g.resolve()
    assert g.perm("Guttersnipe") is None and g.state.phase is Phase.FIRST_STRIKE_DAMAGE
    _to(g, Phase.END_OF_COMBAT, seen)
    assert g.opp.life_total == 19 and Phase.COMBAT_DAMAGE in seen


def test_armadillo_cloak_triggers_and_resolves_between_the_two_combat_damage_steps():
    """510.3: each combat damage step ends with triggers put on the stack and priority. Armadillo Cloak's "whenever
    enchanted creature deals damage, you gain that much life" on a first-striking Reckless Lackey resolves in the
    first-strike step, before Guttersnipe deals its damage in the second (D-88)."""
    g = Game(me=seat(bf=["Reckless Lackey", ("Armadillo Cloak", {"aura_on": (0, 0)}), "Guttersnipe"]))
    g.play_turn()
    _attack_with(g, "Reckless Lackey", "Guttersnipe")
    _to(g, Phase.FIRST_STRIKE_DAMAGE)
    assert g.opp.life_total == 17 and g.me.life_total == 20 and len(g.state.stack) == 1  # the Cloak's trigger
    g.resolve()
    assert g.state.phase is Phase.FIRST_STRIKE_DAMAGE and g.me.life_total == 23 and g.opp.life_total == 17
    _to(g, Phase.COMBAT_DAMAGE)
    assert g.opp.life_total == 15


def test_a_blocking_first_striker_kills_its_attacker_before_it_deals_damage():
    """510.4: a blocker with first strike deals its damage in the first combat damage step; an attacker it kills is
    gone before the second, so it never deals its own. The opponent's Llanowar Elves wear Cartouche of Solidarity
    (+1/+1, first strike) and block my Guttersnipe (2/2)."""
    g = Game(me=seat(bf=["Guttersnipe"]), opp=seat(bf=["Llanowar Elves", ("Cartouche of Solidarity", {"aura_on": (1, 0)})]))
    seen = []
    g.play_turn()
    _attack_with(g, "Guttersnipe")
    snipe = g.perm("Guttersnipe")
    _to(g, Phase.DECLARE_BLOCKERS, seen)
    g.do("Assign Blocker: Llanowar Elves (slot 1)")
    g.pick(snipe)
    g.do("Done blocking")
    elves = g.opp_perm("Llanowar Elves")
    _to(g, Phase.END_OF_COMBAT, seen)
    assert g.perm("Guttersnipe") is None and elves.damage_marked == 0 and g.opp.life_total == 20
    assert seen[seen.index(Phase.DECLARE_BLOCKERS):] == [Phase.DECLARE_BLOCKERS, Phase.FIRST_STRIKE_DAMAGE,
                                                         Phase.COMBAT_DAMAGE]


def _block_with_all(g, attacker):
    """The opponent blocks `attacker` with every creature they control, one pointer pick each."""
    _to(g, Phase.DECLARE_BLOCKERS)
    for blocker in list(g.opp.battlefield):
        g.pick(blocker)
        g.pick(attacker)
    g.do("Done blocking")


def test_a_multi_blocked_attackers_damage_is_divided_in_the_combat_damage_step():
    """510.1: combat damage is assigned as the combat damage step begins, not when blockers are declared. My Gurmag
    Angler (5/5), blocked by two 2/2 Guttersnipes, divides its damage there, as I choose (510.1c): all 5 on the first,
    and the second lives (D-80, D-95)."""
    g = Game(me=seat(bf=["Gurmag Angler"]), opp=seat(bf=["Guttersnipe", "Guttersnipe"]))
    g.play_turn()
    _attack_with(g, "Gurmag Angler")
    angler = g.perm("Gurmag Angler")
    _block_with_all(g, angler)
    first, second = g.opp_perm("Guttersnipe"), g.opp_perm("Guttersnipe", n=1)
    while g.pending != "assign_combat_damage":
        assert g.state.phase is Phase.DECLARE_BLOCKERS
        _step(g)
    assert g.state.phase is Phase.COMBAT_DAMAGE and g.state.active_idx == 0
    for _ in range(5):
        g.pick(first)
    assert g.pending is None and g.opp_perm("Guttersnipe") is second and second.damage_marked == 0
    assert angler.damage_marked == 4


def test_a_blocker_destroyed_before_damage_leaves_all_of_it_to_the_survivor():
    """510.1c: damage is divided among the creatures blocking as the step begins; with exactly one left, it gets all of
    it. A Lightning Bolt in the declare blockers step kills one of the two Guttersnipes blocking my Gurmag Angler: the
    other takes all 5, and no division is asked of me (D-95)."""
    g = Game(me=seat(bf=["Gurmag Angler", "Mountain"], hand=["Lightning Bolt"]), opp=seat(bf=["Guttersnipe", "Guttersnipe"]))
    g.play_turn()
    _attack_with(g, "Gurmag Angler")
    angler = g.perm("Gurmag Angler")
    _block_with_all(g, angler)
    first, second = g.opp_perm("Guttersnipe"), g.opp_perm("Guttersnipe", n=1)
    g.cast("Cast Lightning Bolt", first)
    g.resolve()
    assert g.opp_perm("Guttersnipe") is second and g.state.phase is Phase.DECLARE_BLOCKERS
    while g.state.phase is not Phase.END_OF_COMBAT:
        assert g.pending != "assign_combat_damage"
        _step(g)
    assert g.opp_perm("Guttersnipe") is None and angler.damage_marked == 2 and g.opp.life_total == 20
