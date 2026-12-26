"""Red cards against their oracle text (tests/oracle/data/scryfall_oracle.json). One section per card; each section
checks (1) every mode is castable/activatable with exactly the right resources and a legal target, (2) it is not when
one requirement is missing, (3) the result on resolution. A test marked deviation("D-xx") fails while the engine deviates (REPORT.md)."""
import pytest

from game.turn import Phase
from oracle.harness import Game, oracle_text, seat

XF = pytest.mark.deviation  # a deviation test: fails while the engine deviates (see conftest.py / REPORT.md)


# ---------------------------------------------------------------- Lightning Bolt
# "Lightning Bolt deals 3 damage to any target."
def test_lightning_bolt_oracle():
    assert oracle_text("Lightning Bolt") == "Lightning Bolt deals 3 damage to any target."


def test_lightning_bolt_castable_with_R_and_any_target():
    g = Game(me=seat(bf=["Mountain"], hand=["Lightning Bolt"]))
    assert g.can("Cast Lightning Bolt")  # players are always legal targets


def test_lightning_bolt_castable_at_instant_speed():
    g = Game(me=seat(bf=["Mountain"], hand=["Lightning Bolt"]), opp=seat(bf=["Mountain"]), active=1)
    g.pass_()  # opponent's main phase, I hold priority
    assert g.state.active_idx == 0 and g.can("Cast Lightning Bolt")
    g2 = Game(me=seat(bf=["Mountain"], hand=["Lightning Bolt"]), phase=Phase.END)
    assert g2.can("Cast Lightning Bolt")


def test_lightning_bolt_not_castable_without_red():
    assert not Game(me=seat(hand=["Lightning Bolt"])).can("Cast Lightning Bolt")
    assert not Game(me=seat(bf=["Island"], hand=["Lightning Bolt"])).can("Cast Lightning Bolt")
    assert not Game(me=seat(bf=[("Mountain", {"tapped": True})], hand=["Lightning Bolt"])).can("Cast Lightning Bolt")


def test_lightning_bolt_player_and_creature_targets():
    g = Game(me=seat(bf=["Mountain"], hand=["Lightning Bolt"]), opp=seat(bf=["Kitchen Imp", "Gladecover Scout"]))
    g.do("Cast Lightning Bolt")
    g.pay()
    assert g.pending == "choose_any_target"
    assert {"Target any: yourself", "Target any: opponent"} <= set(g.labels())
    assert g.can_target(g.opp_perm("Kitchen Imp"))
    assert not g.can_target(g.opp_perm("Gladecover Scout"))  # hexproof vs an opponent's spell


def test_lightning_bolt_can_target_my_own_hexproof_creature():
    g = Game(me=seat(bf=["Mountain", "Gladecover Scout"], hand=["Lightning Bolt"]))
    g.cast("Cast Lightning Bolt")
    assert g.can_target(g.perm("Gladecover Scout"))


def test_lightning_bolt_three_to_face():
    g = Game(me=seat(bf=["Mountain"], hand=["Lightning Bolt"]))
    g.cast("Cast Lightning Bolt", "Target any: opponent")
    assert g.stack_names() == ["Lightning Bolt"] and g.opp.life_total == 20  # on the stack, not yet resolved
    g.resolve()
    assert g.opp.life_total == 17 and g.gy_names() == ["Lightning Bolt"] and g.hand_names() == []


def test_lightning_bolt_kills_three_toughness_marks_damage_on_bigger():
    g = Game(me=seat(bf=["Mountain", "Mountain"], hand=["Lightning Bolt", "Lightning Bolt"]),
             opp=seat(bf=["Guttersnipe", "Murmuring Mystic"]))
    g.cast("Cast Lightning Bolt", g.opp_perm("Guttersnipe"))
    g.resolve()
    assert g.opp_perm("Guttersnipe") is None and "Guttersnipe" in g.gy_names(1)
    mystic = g.opp_perm("Murmuring Mystic")
    g.cast("Cast Lightning Bolt", mystic)
    g.resolve()
    assert g.opp_perm("Murmuring Mystic") is mystic and mystic.damage_marked == 3


def test_lightning_bolt_fizzles_if_target_creature_left():
    g = Game(me=seat(bf=["Mountain", "Mountain"], hand=["Lightning Bolt", "Lightning Bolt"]),
             opp=seat(bf=["Kitchen Imp"]))
    imp = g.opp_perm("Kitchen Imp")
    g.cast("Cast Lightning Bolt", imp)
    g.cast("Cast Lightning Bolt", imp)  # second bolt on top kills it first
    g.resolve()
    assert g.opp_perm("Kitchen Imp") is None
    assert g.gy_names().count("Lightning Bolt") == 2 and g.opp.life_total == 20


# ---------------------------------------------------------------- Chain Lightning
# "Chain Lightning deals 3 damage to any target. Then that player or that permanent's controller may pay {R}{R}. If the
#  player does, they may copy this spell and may choose a new target for that copy."  Sorcery {R}.
def test_chain_lightning_castable_sorcery_speed_only():
    g = Game(me=seat(bf=["Mountain"], hand=["Chain Lightning"]))
    assert g.can("Cast Chain Lightning")
    assert not Game(me=seat(bf=["Mountain"], hand=["Chain Lightning"]), phase=Phase.END).can("Cast Chain Lightning")
    g2 = Game(me=seat(bf=["Mountain"], hand=["Chain Lightning"]), opp=seat(bf=["Mountain"]), active=1)
    g2.pass_()
    assert g2.state.active_idx == 0 and not g2.can("Cast Chain Lightning")


def test_chain_lightning_not_castable_with_stack_nonempty():
    g = Game(me=seat(bf=["Mountain", "Mountain"], hand=["Chain Lightning", "Lightning Bolt"]))
    g.cast("Cast Lightning Bolt", "Target any: opponent")
    assert not g.can("Cast Chain Lightning")


def test_chain_lightning_not_castable_without_red():
    assert not Game(me=seat(bf=["Island"], hand=["Chain Lightning"])).can("Cast Chain Lightning")


def test_chain_lightning_opponent_declines_copy():
    g = Game(me=seat(bf=["Mountain"], hand=["Chain Lightning"]), opp=seat(bf=["Mountain", "Mountain"]))
    g.cast("Cast Chain Lightning", "Target any: opponent")
    g.resolve()
    if g.pending is not None:  # the affected player is offered the {R}{R}
        assert g.state.active_idx == 1
        g.resolve("Don't pay (unless)")
    assert g.opp.life_total == 17 and g.me.life_total == 20 and "Chain Lightning" in g.gy_names()


def test_chain_lightning_opponent_pays_RR_and_copies_back():
    g = Game(me=seat(bf=["Mountain"], hand=["Chain Lightning"]), opp=seat(bf=["Mountain", "Mountain"]))
    g.cast("Cast Chain Lightning", "Target any: opponent")
    g.resolve()
    assert g.state.active_idx == 1 and g.pending is not None, "opponent must be offered the {R}{R} payment"
    g.resolve("Pay (unless)", "Copy spell", "Target any: opponent")  # from the copier's seat, "opponent" is me
    assert g.opp.life_total == 17 and g.me.life_total == 17
    assert all(p.tapped for p in g.opp.battlefield)


def test_a_countered_chain_lightning_copy_ceases_to_exist():
    """A copy of a spell is no card: countered, it ceases to exist (707.10a) -- no Chain Lightning in any graveyard but
    the original's."""
    g = Game(me=seat(bf=["Mountain", "Island", "Island"], hand=["Chain Lightning", "Counterspell"]), opp=seat(bf=["Mountain", "Mountain"]))
    g.cast("Cast Chain Lightning", "Target any: opponent", taps=["Tap Mountain"])
    g.resolve("Pay (unless)", "Copy spell")
    g.choose("Target any: opponent")
    assert g.state.active_idx == 0 and g.stack_names() == ["Chain Lightning"]
    g.cast("Cast Counterspell", g.state.stack[-1])
    g.resolve()
    assert g.me.life_total == 20 and g.gy_names().count("Chain Lightning") == 1 and g.gy_names(1) == []


def test_chain_lightning_no_offer_without_RR():
    g = Game(me=seat(bf=["Mountain"], hand=["Chain Lightning"]), opp=seat(bf=["Mountain", "Island"]))
    g.cast("Cast Chain Lightning", "Target any: opponent")
    g.resolve()
    if g.pending is not None:
        assert "Pay (unless)" not in g.labels()
        g.resolve("Don't pay (unless)")
    assert g.opp.life_total == 17


def test_chain_lightning_creature_target_offers_its_controller():
    g = Game(me=seat(bf=["Mountain"], hand=["Chain Lightning"]), opp=seat(bf=["Mountain", "Mountain", "Murmuring Mystic"]))
    g.cast("Cast Chain Lightning", g.opp_perm("Murmuring Mystic"))
    g.resolve()
    assert g.state.active_idx == 1 and "Pay (unless)" in g.labels()
    g.resolve("Pay (unless)", "Copy spell", "Target any: opponent")
    assert g.me.life_total == 17 and g.opp_perm("Murmuring Mystic").damage_marked == 3


def test_chain_lightnings_copy_may_target_the_creature_it_has_just_dealt_lethal_damage():
    """704.3: state-based actions are checked only when a player would receive priority, never partway through a
    resolution. The creature Chain Lightning has just dealt lethal damage is still on the battlefield while its
    controller pays {R}{R} and copies the spell, so it is a legal new target for the copy; it dies once Chain
    Lightning is in its graveyard (608.2n), and the copy, its only target gone, then does nothing (608.2b). D-85,
    fixed on memory-record (owner, 2026-12-25)."""
    g = Game(me=seat(bf=["Mountain"], hand=["Chain Lightning"]), opp=seat(bf=["Mountain", "Mountain", "Kitchen Imp"]))
    imp = g.opp_perm("Kitchen Imp")
    g.cast("Cast Chain Lightning", imp)
    g.resolve("Pay (unless)", "Copy spell")
    assert g.pending == "choose_any_target" and g.state.active_idx == 1
    assert imp.damage_marked == 3 and imp in g.opp.battlefield and g.can_target(imp)
    g.pick(imp)
    assert g.gy_names() == ["Chain Lightning"] and g.gy_names(1) == ["Kitchen Imp"] and g.opp.battlefield[-1] is not imp
    assert g.stack_names() == ["Chain Lightning"]  # the copy
    g.resolve()
    assert g.stack_names() == [] and g.me.life_total == 20 and g.opp.life_total == 20


# ---------------------------------------------------------------- Fiery Temper
# "Fiery Temper deals 3 damage to any target. / Madness {R}"  Instant {1}{R}{R}.
def test_fiery_temper_castable_and_not():
    assert Game(me=seat(bf=["Mountain", "Mountain", "Island"], hand=["Fiery Temper"])).can("Cast Fiery Temper")
    assert not Game(me=seat(bf=["Mountain", "Island", "Island"], hand=["Fiery Temper"])).can("Cast Fiery Temper")
    assert not Game(me=seat(bf=["Mountain", "Mountain"], hand=["Fiery Temper"])).can("Cast Fiery Temper")


def test_fiery_temper_three_damage():
    g = Game(me=seat(bf=["Mountain", "Mountain", "Mountain"], hand=["Fiery Temper"]))
    g.cast("Cast Fiery Temper", "Target any: opponent")
    g.resolve()
    assert g.opp.life_total == 17 and g.gy_names() == ["Fiery Temper"]


def test_fiery_temper_madness_cast_for_R_after_discard():
    # Faithless Looting: draw 2, discard 2 -- discard Fiery Temper -> exile -> may cast for {R}.
    g = Game(me=seat(bf=["Mountain", "Mountain"], hand=["Faithless Looting", "Fiery Temper"], library=["Plains", "Plains"]))
    g.cast("Cast Faithless Looting")
    g.resolve("Choose: Fiery Temper", "Choose: Plains")
    # the madness trigger: cast it or put it in the graveyard
    g.resolve("Cast (madness)", "Target any: opponent")
    assert g.opp.life_total == 17
    assert "Fiery Temper" in g.gy_names() and all(p.tapped for p in g.perms("Mountain"))


def test_fiery_temper_madness_declined_goes_to_graveyard():
    g = Game(me=seat(bf=["Mountain", "Mountain"], hand=["Faithless Looting", "Fiery Temper"], library=["Plains", "Plains"]))
    g.cast("Cast Faithless Looting")
    g.resolve("Choose: Fiery Temper", "Choose: Plains", "Decline (madness)")
    assert g.opp.life_total == 20 and "Fiery Temper" in g.gy_names() and "Fiery Temper" not in g.exile_names()


def test_fiery_temper_madness_not_offered_without_R():
    g = Game(me=seat(bf=["Mountain"], hand=["Faithless Looting", "Fiery Temper"], library=["Plains", "Plains"]))
    g.cast("Cast Faithless Looting")
    g.resolve("Choose: Fiery Temper", "Choose: Plains")
    if g.pending is not None:
        assert "Cast (madness)" not in g.labels()
        g.resolve("Decline (madness)")
    assert "Fiery Temper" in g.gy_names()


# ---------------------------------------------------------------- Fireblast
# "You may sacrifice two Mountains rather than pay this spell's mana cost. / Fireblast deals 4 damage to any target."
def test_fireblast_hard_cast_needs_4RR():
    assert Game(me=seat(bf=["Mountain"] * 2 + ["Island"] * 4, hand=["Fireblast"])).can("Cast Fireblast")
    assert not Game(me=seat(bf=["Mountain"] * 1 + ["Island"] * 5, hand=["Fireblast"])).can("Cast Fireblast")
    assert not Game(me=seat(bf=["Mountain"] * 5, hand=["Fireblast"])).can("Cast Fireblast")


def test_fireblast_alt_cost_needs_two_mountains_tapped_or_not():
    g = Game(me=seat(bf=[("Mountain", {"tapped": True}), ("Mountain", {"tapped": True})], hand=["Fireblast"]))
    assert g.can("Cast Fireblast (free)")
    assert not Game(me=seat(bf=["Mountain", "Island"], hand=["Fireblast"])).can("Cast Fireblast (free)")


def test_fireblast_alt_cost_at_instant_speed():
    g = Game(me=seat(bf=["Mountain", "Mountain"], hand=["Fireblast"]), phase=Phase.END)
    assert g.can("Cast Fireblast (free)")


def test_fireblast_wooded_ridgeline_is_a_mountain():
    g = Game(me=seat(bf=["Mountain", "Wooded Ridgeline"], hand=["Fireblast"]))
    assert g.can("Cast Fireblast (free)")


def test_fireblast_alt_cost_sacrifices_two_mountains_and_deals_four():
    g = Game(me=seat(bf=["Mountain", "Mountain", "Mountain"], hand=["Fireblast"]))
    m1, m2 = g.perms("Mountain")[:2]
    g.cast("Cast Fireblast (free)", "Target any: opponent", m1, m2)
    g.resolve()
    assert g.opp.life_total == 16
    assert len(g.perms("Mountain")) == 1 and g.gy_names().count("Mountain") == 2 and "Fireblast" in g.gy_names()


def test_fireblast_alt_cost_is_on_the_stack_until_it_resolves():
    """Cast for its alternative cost, Fireblast is still a spell on the stack (601.2a), not in the graveyard, until it
    resolves."""
    g = Game(me=seat(bf=["Mountain", "Mountain"], hand=["Fireblast"]))
    m1, m2 = g.perms("Mountain")
    g.cast("Cast Fireblast (free)", "Target any: opponent", m1, m2)
    assert g.stack_names() == ["Fireblast"] and "Fireblast" not in g.gy_names() and g.hand_names() == []
    g.resolve()
    assert g.gy_names().count("Fireblast") == 1 and g.opp.life_total == 16


# ---------------------------------------------------------------- Galvanic Blast
# "Galvanic Blast deals 2 damage to any target. / Metalcraft — ... 4 damage instead if you control three or more artifacts."
def test_galvanic_blast_castable_and_not():
    assert Game(me=seat(bf=["Great Furnace"], hand=["Galvanic Blast"])).can("Cast Galvanic Blast")
    assert not Game(me=seat(bf=["Seat of the Synod"], hand=["Galvanic Blast"])).can("Cast Galvanic Blast")


def test_galvanic_blast_two_without_metalcraft():
    g = Game(me=seat(bf=["Great Furnace", "Seat of the Synod"], hand=["Galvanic Blast"]))
    g.cast("Cast Galvanic Blast", "Target any: opponent")
    g.resolve()
    assert g.opp.life_total == 18


def test_galvanic_blast_four_with_three_artifacts():
    g = Game(me=seat(bf=["Great Furnace", "Seat of the Synod", "Vault of Whispers"], hand=["Galvanic Blast"]))
    g.cast("Cast Galvanic Blast", "Target any: opponent")
    g.resolve()
    assert g.opp.life_total == 16


def test_galvanic_blast_metalcraft_checked_on_resolution():
    # Three artifacts when cast; one is destroyed in response (opponent's Cleansing Wildfire can't, so use Krark-Clan
    # Shaman: sacrifice an artifact in response) -> two artifacts at resolution -> 2 damage.
    g = Game(me=seat(bf=["Great Furnace", "Seat of the Synod", "Chromatic Star", "Krark-Clan Shaman"], hand=["Galvanic Blast"]))
    g.cast("Cast Galvanic Blast", "Target any: opponent", taps=["Tap Great Furnace"])
    g.activate("Activate Krark-Clan Shaman (sweep)", g.perm("Chromatic Star"))
    g.resolve()
    assert g.opp.life_total == 18


def test_galvanic_blast_counts_artifact_creature_golem():
    g = Game(me=seat(bf=["Great Furnace", "Seat of the Synod", "Boulderbranch Golem"], hand=["Galvanic Blast"]))
    g.cast("Cast Galvanic Blast", "Target any: opponent")
    g.resolve()
    assert g.opp.life_total == 16


# ---------------------------------------------------------------- Lava Dart
# "Lava Dart deals 1 damage to any target. / Flashback—Sacrifice a Mountain."  Instant {R}.
def test_lava_dart_cast_and_flashback_availability():
    assert Game(me=seat(bf=["Mountain"], hand=["Lava Dart"])).can("Cast Lava Dart")
    assert not Game(me=seat(bf=["Island"], hand=["Lava Dart"])).can("Cast Lava Dart")
    assert Game(me=seat(bf=[("Mountain", {"tapped": True})], gy=["Lava Dart"])).can("Flashback Lava Dart")
    assert not Game(me=seat(bf=["Island"], gy=["Lava Dart"])).can("Flashback Lava Dart")
    assert not Game(me=seat(bf=["Mountain"], hand=["Lava Dart"])).can("Flashback Lava Dart")  # not from hand


def test_lava_dart_one_damage_then_flashback_and_exile():
    g = Game(me=seat(bf=["Mountain", "Mountain"], hand=["Lava Dart"]), opp=seat(bf=["Llanowar Elves"]))
    g.cast("Cast Lava Dart", g.opp_perm("Llanowar Elves"), taps=["Tap Mountain"])
    g.resolve()
    assert g.opp_perm("Llanowar Elves") is None and g.gy_names() == ["Lava Dart"]
    g.cast("Flashback Lava Dart", "Target any: opponent", g.perm("Mountain"))
    g.resolve()
    assert g.opp.life_total == 19 and len(g.perms("Mountain")) == 1
    assert "Lava Dart" not in g.gy_names() and "Mountain" in g.gy_names()


def test_lava_dart_flashback_is_exiled_on_resolution():
    g = Game(me=seat(bf=["Mountain"], gy=["Lava Dart"]))
    g.cast("Flashback Lava Dart", "Target any: opponent", g.perm("Mountain"))
    g.resolve()
    assert g.opp.life_total == 19 and g.exile_names() == ["Lava Dart"]


def test_lava_dart_flashback_at_instant_speed():
    g = Game(me=seat(bf=["Mountain"], gy=["Lava Dart"]), phase=Phase.END)
    assert g.can("Flashback Lava Dart")


def test_lava_dart_flashback_by_sacrificing_wooded_ridgeline():
    assert Game(me=seat(bf=["Wooded Ridgeline"], gy=["Lava Dart"])).can("Flashback Lava Dart")
