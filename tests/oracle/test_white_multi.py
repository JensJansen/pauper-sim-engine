"""White and multicolor cards against their oracle text (tests/oracle/data/scryfall_oracle.json). Per card: castable
with the right resources and a legal target / not castable without / the result. A test marked deviation("D-xx")
fails while the engine deviates (REPORT.md)."""
import pytest

from game.effects.combat import combat_damage_step
from game.turn import Phase
from oracle.harness import Game, seat

XF = pytest.mark.deviation


def _swing(g, attacker, blockers=None):
    """Combat damage with `attacker` (active player's) attacking, optionally blocked by `blockers`."""
    g.state.attackers = [attacker]
    g.state.blocked_by = {attacker: list(blockers)} if blockers else {}
    combat_damage_step(g.state)


def _then_triggers(g, *choices):
    """Open the priority round after combat damage, putting its triggers (Armadillo Cloak's) on the stack, and resolve."""
    g._start_round()
    g.resolve(*choices)


def test_plains_taps_for_W():
    g = Game(me=seat(bf=["Plains"]))
    g.do("Tap Plains")
    assert g.me.mana_pool == {"W": 1}


# ---------------------------------------------------------------- Cartouche of Solidarity
# "Enchant creature you control / When this Aura enters, create a 1/1 white Warrior creature token with vigilance. /
#  Enchanted creature gets +1/+1 and has first strike."  {W}.
def test_cartouche_needs_a_creature_i_control():
    assert Game(me=seat(bf=["Plains", "Llanowar Elves"], hand=["Cartouche of Solidarity"])).can("Cast Cartouche of Solidarity")
    assert not Game(me=seat(bf=["Plains"], hand=["Cartouche of Solidarity"]), opp=seat(bf=["Guttersnipe"])).can("Cast Cartouche of Solidarity")
    assert not Game(me=seat(bf=["Island", "Llanowar Elves"], hand=["Cartouche of Solidarity"])).can("Cast Cartouche of Solidarity")
    assert not Game(me=seat(bf=["Plains", "Llanowar Elves"], hand=["Cartouche of Solidarity"]), phase=Phase.END).can("Cast Cartouche of Solidarity")


def test_cartouche_buff_first_strike_and_vigilant_warrior():
    g = Game(me=seat(bf=["Plains", "Llanowar Elves"], hand=["Cartouche of Solidarity"]))
    elf = g.perm("Llanowar Elves")
    g.cast("Cast Cartouche of Solidarity", elf)
    g.resolve()
    assert g.power(elf) == 2 and g.toughness(elf) == 2 and g.has_kw(elf, "first_strike")
    w = g.perm("Warrior")
    assert w is not None and g.power(w) == 1 and g.toughness(w) == 1 and g.has_kw(w, "vigilance")


# ---------------------------------------------------------------- Ethereal Armor
# "Enchant creature / Enchanted creature gets +1/+1 for each enchantment you control and has first strike."  {W}.
def test_ethereal_armor_counts_my_enchantments_including_itself():
    g = Game(me=seat(bf=["Plains", "Llanowar Elves", ("Rancor", {"aura_on": (0, 1)}), "Makeshift Munitions"], hand=["Ethereal Armor"]),
             opp=seat(bf=["Makeshift Munitions"]))
    elf = g.perm("Llanowar Elves")
    assert g.can("Cast Ethereal Armor")
    g.cast("Cast Ethereal Armor", elf)
    g.resolve()
    assert g.power(elf) == 1 + 2 + 3 and g.toughness(elf) == 1 + 3 and g.has_kw(elf, "first_strike")


def test_ethereal_armor_on_an_opponents_creature_counts_my_enchantments():
    g = Game(me=seat(bf=["Plains", "Makeshift Munitions"], hand=["Ethereal Armor"]), opp=seat(bf=["Guttersnipe"]))
    gs = g.opp_perm("Guttersnipe")
    g.cast("Cast Ethereal Armor", gs)
    g.resolve()
    assert g.power(gs) == 2 + 2 and g.toughness(gs) == 2 + 2


def test_ethereal_armor_needs_a_creature_and_W():
    assert not Game(me=seat(bf=["Plains"], hand=["Ethereal Armor"])).can("Cast Ethereal Armor")
    assert not Game(me=seat(bf=["Island", "Llanowar Elves"], hand=["Ethereal Armor"])).can("Cast Ethereal Armor")


# ---------------------------------------------------------------- Armadillo Cloak
# "Enchant creature / Enchanted creature gets +2/+2 and has trample. / Whenever enchanted creature deals damage, you
#  gain that much life."  {1}{G}{W}.
def test_armadillo_cloak_cast_buff_trample():
    assert not Game(me=seat(bf=["Forest", "Plains", "Island"], hand=["Armadillo Cloak"])).can("Cast Armadillo Cloak")
    assert not Game(me=seat(bf=["Forest", "Island", "Island", "Llanowar Elves"], hand=["Armadillo Cloak"])).can("Cast Armadillo Cloak")
    g = Game(me=seat(bf=["Forest", "Plains", "Island", "Llanowar Elves"], hand=["Armadillo Cloak"]))
    elf = g.perm("Llanowar Elves")
    assert g.can("Cast Armadillo Cloak")
    g.cast("Cast Armadillo Cloak", elf, taps=["Tap Forest", "Tap Plains", "Tap Island"])
    g.resolve()
    assert g.power(elf) == 3 and g.toughness(elf) == 3 and g.has_kw(elf, "trample")


def test_armadillo_cloak_life_from_combat_damage_attacking_and_blocking():
    g = Game(me=seat(bf=["Llanowar Elves", ("Armadillo Cloak", {"aura_on": (0, 0)})]), opp=seat(bf=["Guttersnipe"]))
    _swing(g, g.perm("Llanowar Elves"))
    _then_triggers(g)
    assert g.opp.life_total == 17 and g.me.life_total == 23
    g = Game(me=seat(bf=["Bramble Wurm"]), opp=seat(bf=["Llanowar Elves", ("Armadillo Cloak", {"aura_on": (1, 0)})]))
    _swing(g, g.perm("Bramble Wurm"), [g.opp_perm("Llanowar Elves")])
    _then_triggers(g)
    assert g.opp.life_total == 20 - 4 + 3  # 4 tramples over; the blocker's 3 damage is gained


def test_two_armadillo_cloaks_trigger_twice():
    g = Game(me=seat(bf=["Llanowar Elves", ("Armadillo Cloak", {"aura_on": (0, 0)}), ("Armadillo Cloak", {"aura_on": (0, 0)})]))
    _swing(g, g.perm("Llanowar Elves"))
    _then_triggers(g, "Choose: Armadillo Cloak", "Choose: Armadillo Cloak")  # two triggers of mine: I order them
    assert g.opp.life_total == 15 and g.me.life_total == 30


def test_armadillo_cloak_life_goes_to_the_cloaks_controller():
    """'you gain that much life': "you" is the Aura's controller, even on an opponent's creature."""
    g = Game(me=seat(bf=[("Armadillo Cloak", {"aura_on": (1, 0)})]), opp=seat(bf=["Guttersnipe"]))
    g.give_turn_to(1)
    _swing(g, g.opp_perm("Guttersnipe"))
    _then_triggers(g)
    assert g.me.life_total == 20 - 4 + 4 and g.opp.life_total == 20


def test_armadillo_cloak_life_is_a_trigger_on_the_stack():
    """603.2: 'Whenever enchanted creature deals damage' is a triggered ability; it goes on the stack, the life is
    gained when it resolves."""
    g = Game(me=seat(bf=["Llanowar Elves", ("Armadillo Cloak", {"aura_on": (0, 0)})]))
    _swing(g, g.perm("Llanowar Elves"))
    assert g.me.life_total == 20 and (g.state.trigger_queue or g.state.players[0].trigger_queue or g.state.stack)


def test_armadillo_cloak_life_from_noncombat_damage():
    """'deals damage' is any damage, e.g. Ram Through's."""
    g = Game(me=seat(bf=["Forest", "Island", "Llanowar Elves", ("Armadillo Cloak", {"aura_on": (0, 2)})], hand=["Ram Through"]),
             opp=seat(bf=["Guttersnipe"]))
    g.cast("Cast Ram Through", g.perm("Llanowar Elves"), g.opp_perm("Guttersnipe"))
    g.resolve()
    assert g.opp_perm("Guttersnipe") is None and g.opp.life_total == 19 and g.me.life_total == 23


# ---------------------------------------------------------------- Terminate
# "Destroy target creature. It can't be regenerated."  Instant {B}{R}.
def test_terminate():
    assert not Game(me=seat(bf=["Swamp", "Mountain"], hand=["Terminate"])).can("Cast Terminate")
    assert not Game(me=seat(bf=["Swamp", "Island"], hand=["Terminate"]), opp=seat(bf=["Guttersnipe"])).can("Cast Terminate")
    assert not Game(me=seat(bf=["Swamp", "Mountain"], hand=["Terminate"]), opp=seat(bf=["Gladecover Scout"])).can("Cast Terminate")
    g = Game(me=seat(bf=["Swamp", "Mountain"], hand=["Terminate"]), opp=seat(bf=["Guttersnipe"]), phase=Phase.END)
    assert g.can("Cast Terminate")
    g.cast("Cast Terminate", g.opp_perm("Guttersnipe"))
    g.resolve()
    assert g.opp_perm("Guttersnipe") is None and g.gy_names(1) == ["Guttersnipe"] and g.gy_names() == ["Terminate"]


def test_terminate_can_target_my_own_creature():
    g = Game(me=seat(bf=["Swamp", "Mountain", "Gladecover Scout"], hand=["Terminate"]))
    g.cast("Cast Terminate", g.perm("Gladecover Scout"))
    g.resolve()
    assert g.perm("Gladecover Scout") is None


# ---------------------------------------------------------------- Agony Warp
# "Target creature gets -3/-0 until end of turn. / Target creature gets -0/-3 until end of turn."  Instant {U}{B}.
def test_agony_warp_two_targets_or_the_same_one():
    assert not Game(me=seat(bf=["Island", "Swamp"], hand=["Agony Warp"])).can("Cast Agony Warp")
    assert not Game(me=seat(bf=["Island", "Island"], hand=["Agony Warp"]), opp=seat(bf=["Guttersnipe"])).can("Cast Agony Warp")
    g = Game(me=seat(bf=["Island", "Swamp", "Llanowar Elves"], hand=["Agony Warp"]), opp=seat(bf=["Bramble Wurm"]), phase=Phase.END)
    assert g.can("Cast Agony Warp")
    w = g.opp_perm("Bramble Wurm")
    g.cast("Cast Agony Warp", w, g.perm("Llanowar Elves"))
    g.resolve()
    assert g.power(w) == 4 and g.toughness(w) == 6 and g.perm("Llanowar Elves") is None
    g2 = Game(me=seat(bf=["Island", "Swamp"], hand=["Agony Warp"]), opp=seat(bf=["Bramble Wurm"]))
    w2 = g2.opp_perm("Bramble Wurm")
    g2.cast("Cast Agony Warp", w2, w2)
    g2.resolve()
    assert g2.power(w2) == 4 and g2.toughness(w2) == 3


def test_agony_warp_wears_off_at_end_of_turn():
    from game.effects.state_based import cleanup_step
    g = Game(me=seat(bf=["Island", "Swamp"], hand=["Agony Warp"]), opp=seat(bf=["Bramble Wurm"]))
    w = g.opp_perm("Bramble Wurm")
    g.cast("Cast Agony Warp", w, w)
    g.resolve()
    cleanup_step(g.state)
    assert g.power(w) == 7 and g.toughness(w) == 6


# ---------------------------------------------------------------- Slippery Bogle
# "Hexproof"  {G/U} (AUTHORIZED: cast as {G}) 1/1.
def test_slippery_bogle():
    g = Game(me=seat(bf=["Forest"], hand=["Slippery Bogle"]))
    assert g.can("Cast Slippery Bogle")
    g.cast("Cast Slippery Bogle")
    g.resolve()
    b = g.perm("Slippery Bogle")
    assert g.power(b) == 1 and g.toughness(b) == 1 and g.has_kw(b, "hexproof")
    assert not Game(me=seat(bf=["Swamp"], hand=["Slippery Bogle"])).can("Cast Slippery Bogle")
    assert not Game(me=seat(bf=["Forest"], hand=["Slippery Bogle"]), phase=Phase.END).can("Cast Slippery Bogle")


# ---------------------------------------------------------------- Sneaky Snacker
# "Flying / When you draw your third card in a turn, return this card from your graveyard to the battlefield tapped."
#  {U}{B} 2/1.
def test_sneaky_snacker_is_castable_for_UB():
    assert Game(me=seat(bf=["Island", "Swamp"], hand=["Sneaky Snacker"])).can("Cast Sneaky Snacker")


def test_sneaky_snacker_returns_tapped_on_the_third_draw():
    g = Game(me=seat(gy=["Sneaky Snacker"], library=["Plains"] * 5))
    g.me.draw(2)
    g.resolve()
    assert g.perm("Sneaky Snacker") is None
    g.me.draw(1)
    g.resolve()
    s = g.perm("Sneaky Snacker")
    assert s is not None and s.tapped and g.has_kw(s, "flying") and g.gy_names() == []
    g.me.draw(1)  # the fourth draw doesn't trigger anything new
    g.resolve()
    assert len(g.perms("Sneaky Snacker")) == 1


def test_sneaky_snacker_returns_on_my_third_draw_during_the_opponents_turn():
    g = Game(me=seat(gy=["Sneaky Snacker"], library=["Plains"] * 5))
    g.give_turn_to(1)
    g.state.players[0].draw(3)
    g.resolve()
    s = g.perm("Sneaky Snacker")
    assert s is not None and s.tapped


# ---------------------------------------------------------------- Writhing Chrysalis
# "Devoid / When you cast this spell, create two 0/1 colorless Eldrazi Spawn creature tokens with 'Sacrifice this
#  token: Add {C}.' / Reach / Whenever you sacrifice another Eldrazi, put a +1/+1 counter on this creature."
#  {2}{R}{G} 2/3.
def test_writhing_chrysalis_cast_spawns_and_reach():
    assert not Game(me=seat(bf=["Mountain", "Forest", "Forest"], hand=["Writhing Chrysalis"])).can("Cast Writhing Chrysalis")
    assert not Game(me=seat(bf=["Mountain", "Mountain", "Mountain", "Mountain"], hand=["Writhing Chrysalis"])).can("Cast Writhing Chrysalis")
    g = Game(me=seat(bf=["Mountain", "Forest", "Forest", "Forest"], hand=["Writhing Chrysalis"]))
    assert g.can("Cast Writhing Chrysalis")
    g.cast("Cast Writhing Chrysalis")
    g.resolve()
    c = g.perm("Writhing Chrysalis")
    assert c is not None and g.power(c) == 2 and g.toughness(c) == 3 and g.has_kw(c, "reach")
    assert len(g.perms("Eldrazi Spawn")) == 2


def test_writhing_chrysalis_grows_when_i_sacrifice_another_eldrazi():
    g = Game(me=seat(bf=["Mountain", "Forest", "Forest", "Forest"], hand=["Writhing Chrysalis"]))
    g.cast("Cast Writhing Chrysalis")
    g.resolve()
    g.do("Activate Eldrazi Spawn (sac)")
    g.resolve()
    c = g.perm("Writhing Chrysalis")
    assert c.counters.get("+1/+1") == 1 and g.power(c) == 3 and g.toughness(c) == 4


def test_writhing_chrysalis_ignores_a_non_eldrazi_sacrifice():
    g = Game(me=seat(bf=["Writhing Chrysalis", "Lotus Petal"]))
    g.do("Tap Lotus Petal for R")
    g.resolve()
    assert g.perm("Lotus Petal") is None
    assert not g.perm("Writhing Chrysalis").counters.get("+1/+1")


def test_writhing_chrysalis_cast_trigger_uses_the_stack():
    """'When you cast this spell' is a triggered ability (603.2): it goes on the stack above the spell; the Spawn exist
    only once it resolves."""
    g = Game(me=seat(bf=["Mountain", "Forest", "Forest", "Forest"], hand=["Writhing Chrysalis"]))
    g.cast("Cast Writhing Chrysalis")
    assert len(g.stack_names()) == 2 and g.perm("Eldrazi Spawn") is None
    g.resolve()
    assert len(g.perms("Eldrazi Spawn")) == 2 and g.perm("Writhing Chrysalis") is not None


# ---------------------------------------------------------------- lands
# Wooded Ridgeline: "({T}: Add {R} or {G}.) This land enters tapped."  Land — Mountain Forest.
# Contaminated Aquifer / Ice Tunnel: "({T}: Add {U} or {B}.) This land enters tapped."  Land — Island Swamp.
# Bridges: "This land enters tapped. / Indestructible / {T}: Add {X} or {Y}."  Artifact Land.
DUALS = {"Wooded Ridgeline": "RG", "Contaminated Aquifer": "UB", "Ice Tunnel": "UB", "Drossforge Bridge": "BR",
         "Mistvault Bridge": "UB", "Silverbluff Bridge": "UR", "Slagwoods Bridge": "RG", "Jagged Barrens": "BR"}


@pytest.mark.parametrize("land", sorted(DUALS))
def test_tapped_dual_enters_tapped_and_taps_for_either_color(land):
    g = Game(me=seat(hand=[land]))
    g.do(f"Play land: {land}")
    g.resolve()
    assert g.perm(land).tapped
    for color in DUALS[land]:
        g2 = Game(me=seat(bf=[land]))
        assert {lab for lab in g2.labels() if lab.startswith(f"Tap {land}")} == {f"Tap {land} for {c}" for c in DUALS[land]}
        g2.do(f"Tap {land} for {color}")
        assert g2.me.mana_pool == {color: 1}


@pytest.mark.parametrize("land", ["Drossforge Bridge", "Mistvault Bridge", "Silverbluff Bridge", "Slagwoods Bridge"])
def test_bridges_are_indestructible_artifacts(land):
    from game.effects.state_based import destroy_permanent
    g = Game(me=seat(bf=[land]))
    p = g.perm(land)
    from game.cards import is_artifact
    assert is_artifact(p.card_def)
    destroy_permanent(g.state, p)
    assert g.perm(land) is not None


# Jagged Barrens: "This land enters tapped. / When this land enters, it deals 1 damage to target opponent. /
#  {T}: Add {B} or {R}."  Land — Desert.
def test_jagged_barrens_pings_the_opponent_on_the_stack():
    g = Game(me=seat(hand=["Jagged Barrens"]))
    g.do("Play land: Jagged Barrens")
    assert g.stack_names() == ["Jagged Barrens"]
    g.resolve()
    assert g.opp.life_total == 19 and g.me.life_total == 20


# Rakdos Carnarium: "This land enters tapped. / When this land enters, return a land you control to its owner's hand.
#  / {T}: Add {B}{R}."
def test_rakdos_carnarium():
    g = Game(me=seat(bf=["Forest"], hand=["Rakdos Carnarium"]), opp=seat(bf=["Island"]))
    g.do("Play land: Rakdos Carnarium")
    assert g.perm("Rakdos Carnarium").tapped and g.stack_names() == ["Rakdos Carnarium"]
    g.resolve()
    picks = [lab for lab in g.labels() if lab.startswith("Choose target:")]
    assert {lab.split(": ")[1].split(" (")[0] for lab in picks} == {"Forest", "Rakdos Carnarium"}  # mine only, itself included
    g.resolve(next(lab for lab in picks if "Forest" in lab))
    assert g.hand_names() == ["Forest"] and g.perm("Rakdos Carnarium") is not None
    g2 = Game(me=seat(bf=["Rakdos Carnarium"]))
    g2.do("Tap Rakdos Carnarium")
    assert g2.me.mana_pool == {"B": 1, "R": 1}


def test_rakdos_carnarium_alone_returns_itself():
    g = Game(me=seat(hand=["Rakdos Carnarium"]))
    g.do("Play land: Rakdos Carnarium")
    g.resolve()
    g.resolve(next(lab for lab in g.labels() if lab.startswith("Choose target:")))
    assert g.hand_names() == ["Rakdos Carnarium"] and g.perm("Rakdos Carnarium") is None


@pytest.mark.skip(reason="AUTHORIZED SIMPLIFICATION (owner, 2026-12-23): mana abilities may be activated during a "
                         "non-payment resolution decision in the main-phase float window (REPORT.md D-41)")
def test_no_mana_abilities_during_a_resolution_decision():
    """605.3a: mana abilities only with priority or when a mana payment is asked for. Rakdos Carnarium's "return a land"
    is chosen while its trigger resolves, with no priority and no payment, so real Magic offers no "Tap" row then. The
    engine does, inside its authorized main-phase float window -- itself authorized by the owner 2026-12-23 (D-41), so
    this test is skipped, kept as the record of what the real rule would be."""
    g = Game(me=seat(bf=["Forest"], hand=["Rakdos Carnarium"]))
    g.do("Play land: Rakdos Carnarium")
    g.resolve()
    assert g.pending == "choose_permanent"
    assert not [lab for lab in g.labels() if lab.startswith("Tap ")], g.labels()


def test_mana_abilities_with_the_trigger_on_the_stack():
    """The window that does exist: Carnarium's trigger on the stack, I have priority, I may tap the Forest first."""
    g = Game(me=seat(bf=["Forest"], hand=["Rakdos Carnarium"]))
    g.do("Play land: Rakdos Carnarium")
    assert g.stack_names() == ["Rakdos Carnarium"] and g.can("Tap Forest")
    g.do("Tap Forest")
    g.resolve()
    g.resolve(next(lab for lab in g.labels() if lab.startswith("Choose target: Forest")))
    assert g.hand_names() == ["Forest"] and g.me.mana_pool == {"G": 1}
