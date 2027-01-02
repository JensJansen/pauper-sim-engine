"""Green cards against their oracle text (tests/oracle/data/scryfall_oracle.json). Per card: castable with the right
resources and a legal target / not castable without / the result. A test marked deviation("D-xx") fails while the
engine deviates (REPORT.md)."""
import pytest

from game.effects.stats import has_haste
from game.effects.tokens import SKELETON_TOKEN_CARD_DEF, create_token
from game.turn import Phase
from oracle.harness import Game, seat

XF = pytest.mark.deviation
T = {"tapped": True}


def test_forest_taps_for_G():
    g = Game(me=seat(hand=["Forest"]))
    g.do("Play land: Forest")
    g.do("Tap Forest")
    assert g.me.mana_pool == {"G": 1}


# ---------------------------------------------------------------- mana creatures
# Llanowar Elves / Fyndhorn Elves: "{T}: Add {G}."  {G} 1/1.
@pytest.mark.parametrize("elf", ["Llanowar Elves", "Fyndhorn Elves"])
def test_elf_mana_and_summoning_sickness(elf):
    g = Game(me=seat(bf=[elf]))
    assert g.can(f"Tap {elf}")
    g.do(f"Tap {elf}")
    assert g.me.mana_pool == {"G": 1}
    assert not Game(me=seat(bf=[(elf, {"sick": True})])).can(f"Tap {elf}")
    assert Game(me=seat(bf=["Forest"], hand=[elf])).can(f"Cast {elf}")
    assert not Game(me=seat(bf=["Island"], hand=[elf])).can(f"Cast {elf}")


# Priest of Titania: "{T}: Add {G} for each Elf on the battlefield."  {1}{G} 1/1.
def test_priest_of_titania_counts_every_elf_on_the_battlefield():
    g = Game(me=seat(bf=["Priest of Titania", "Llanowar Elves"]), opp=seat(bf=["Fyndhorn Elves", "Guttersnipe"]))
    g.do("Tap Priest of Titania")
    assert g.me.mana_pool == {"G": 3}
    assert not Game(me=seat(bf=[("Priest of Titania", {"sick": True})])).can("Tap Priest of Titania")


def test_priest_of_titania_counts_silhana_ledgewalker():
    g = Game(me=seat(bf=["Priest of Titania", "Silhana Ledgewalker"]))
    g.do("Tap Priest of Titania")
    assert g.me.mana_pool == {"G": 2}


def test_priest_of_titania_counts_changeling_rooftop_percher():
    g = Game(me=seat(bf=["Priest of Titania", "Rooftop Percher"]))
    g.do("Tap Priest of Titania")
    assert g.me.mana_pool == {"G": 2}


def test_priest_of_titania_counts_changeling_masked_vandal():
    g = Game(me=seat(bf=["Priest of Titania", "Masked Vandal"]))
    g.do("Tap Priest of Titania")
    assert g.me.mana_pool == {"G": 2}


# Overgrown Battlement: "Defender / {T}: Add {G} for each creature you control with defender."  {1}{G} 0/4.
def test_overgrown_battlement_counts_my_defenders():
    g = Game(me=seat(bf=["Overgrown Battlement", "Wall of Roots", "Llanowar Elves"]), opp=seat(bf=["Saruli Caretaker"]))
    g.do("Tap Overgrown Battlement")
    assert g.me.mana_pool == {"G": 2}


# Wall of Roots: "Defender / Put a -0/-1 counter on this creature: Add {G}. Activate only once each turn."  {1}{G} 0/5.
def test_wall_of_roots_no_tap_once_per_turn_and_summoning_sick_ok():
    g = Game(me=seat(bf=[("Wall of Roots", {"sick": True, "tapped": True})]))
    assert g.can("Tap Wall of Roots")  # no {T} in the cost: tapped / summoning sick don't matter
    g.do("Tap Wall of Roots")
    w = g.perm("Wall of Roots")
    assert g.me.mana_pool == {"G": 1} and w.counters.get("-0/-1") == 1 and g.toughness(w) == 4
    assert not g.can("Tap Wall of Roots")


def test_wall_of_roots_again_on_the_opponents_turn():
    """'Once each turn': used on my turn, it can be used again during the opponent's turn (here to pay for an instant:
    floating mana outside my own main phase is an authorized simplification, D-75)."""
    g = Game(me=seat(bf=["Wall of Roots", ("Plains", T)], hand=["Crop Rotation"]), opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]))
    g.do("Tap Wall of Roots")
    g.state.players[0].mana_pool.clear()
    g.start_turn(1)
    g.give_turn_to(1)
    g.cast("Cast Lightning Bolt", "Target any: opponent")
    g.pass_()
    assert g.state.active_idx == 0
    g.do("Cast Crop Rotation")
    assert g.can("Tap Wall of Roots")
    g.pay(taps=["Tap Wall of Roots"])
    assert g.perm("Wall of Roots").counters.get("-0/-1") == 2


# Saruli Caretaker: "Defender / {T}, Tap an untapped creature you control: Add one mana of any color."  {G} 0/3.
def test_saruli_caretaker_taps_itself_and_another_creature_even_a_summoning_sick_one():
    g = Game(me=seat(bf=["Saruli Caretaker", ("Llanowar Elves", {"sick": True})]))
    assert g.can("Tap Saruli Caretaker")
    g.do("Tap Saruli Caretaker")
    g.pick(g.perm("Llanowar Elves"))
    g.do("Produce B")
    assert g.me.mana_pool == {"B": 1} and g.perm("Saruli Caretaker").tapped and g.perm("Llanowar Elves").tapped
    assert not Game(me=seat(bf=["Saruli Caretaker"])).can("Tap Saruli Caretaker")  # no other creature
    assert not Game(me=seat(bf=[("Saruli Caretaker", {"sick": True}), "Llanowar Elves"])).can("Tap Saruli Caretaker")


def test_saruli_caretaker_pays_for_a_spell_in_a_colour_only_it_can_make():
    """Saruli's ability is a mana ability like any other (605.1a), so a spell whose colour only Saruli can make is
    castable: with Saruli and Llanowar Elves, Lightning Bolt's {R} comes from Saruli tapping itself and the Elves during
    the payment (601.2g). D-82, fixed 2026-12-28 (the engine never counted Saruli when it judged a cost payable)."""
    g = Game(me=seat(bf=["Saruli Caretaker", "Llanowar Elves"], hand=["Lightning Bolt"]))
    assert g.can("Cast Lightning Bolt"), "D-82: Saruli is the only source of {R}"


def test_a_wall_of_roots_its_own_counter_kills_mid_payment_is_there_until_the_payment_is_over():
    """No player gets priority during a payment (601.2), so state-based actions wait until it is over (704.3): a Wall of
    Roots that its own ability gives a lethal -0/-1 counter mid-payment is still on the battlefield, and Overgrown
    Battlement still counts it. Lead the Stampede's {2}{G} from the Battlement ({G}{G}, two defenders) and a Wall on its
    last counter ({G}) can be paid in either order; the Wall dies once the spell is cast. D-100, fixed 2026-12-28 (the
    engine judged the Wall gone at once and refused its tap first)."""
    g = Game(me=seat(bf=["Overgrown Battlement", ("Wall of Roots", {"counters": {"-0/-1": 4}})], hand=["Lead the Stampede"]))
    g.do("Cast Lead the Stampede")
    assert g.paying()
    assert g.can("Tap Wall of Roots"), "D-100: the Wall stays until the payment is over, and the Battlement counts it"
    g.do("Tap Wall of Roots")
    wall = g.perm("Wall of Roots")
    assert g.toughness(wall) == 0 and wall in g.me.battlefield
    g.pay()
    assert g.stack_names() == ["Lead the Stampede"]
    assert "Wall of Roots" in g.gy_names()  # the state-based check once the spell is cast


def test_a_wall_of_roots_its_own_counter_kills_while_plotting_is_there_until_the_cost_is_paid():
    """Plotting is a special action (116.2k): no player gets priority until it is done (116.3), so state-based actions
    wait until its cost is paid (704.3). D-100's sibling, fixed with it: plotting never counts as a cast, so the engine
    checked them between the payment's mana abilities."""
    g = Game(me=seat(bf=["Mountain", ("Wall of Roots", {"counters": {"-0/-1": 4}})], hand=["Highway Robbery"]))
    g.do("Plot Highway Robbery")
    assert g.paying()
    g.do("Tap Wall of Roots")
    assert g.perm("Wall of Roots") in g.me.battlefield, "D-100: the Wall stays until the plot's cost is paid"
    g.pay()
    assert "Highway Robbery" in g.exile_names() and "Wall of Roots" in g.gy_names()


# ---------------------------------------------------------------- Wellwisher / Timberwatch Elf
# Wellwisher: "{T}: You gain 1 life for each Elf on the battlefield."  {1}{G} 1/1.
def test_wellwisher():
    g = Game(me=seat(bf=["Wellwisher", "Llanowar Elves"]), opp=seat(bf=["Fyndhorn Elves"]))
    assert g.can("Activate Wellwisher (lifegain)")
    g.activate("Activate Wellwisher (lifegain)")
    g.resolve()
    assert g.me.life_total == 23
    assert not Game(me=seat(bf=[("Wellwisher", {"sick": True})])).can("Activate Wellwisher (lifegain)")


# Timberwatch Elf: "{T}: Target creature gets +X/+X until end of turn, where X is the number of Elves on the battlefield."
def test_timberwatch_elf():
    g = Game(me=seat(bf=["Timberwatch Elf", "Llanowar Elves"]), opp=seat(bf=["Guttersnipe", "Gladecover Scout"]))
    assert g.can("Activate Timberwatch Elf (pump)")
    g.do("Activate Timberwatch Elf (pump)")
    assert not g.can_target(g.opp_perm("Gladecover Scout")) and g.can_target(g.opp_perm("Guttersnipe"))
    gs = g.opp_perm("Guttersnipe")
    g.pick(gs)
    g.resolve()
    assert g.power(gs) == 2 + 3 and g.toughness(gs) == 2 + 3  # 3 Elves: Timberwatch, Llanowar, Gladecover Scout
    assert not Game(me=seat(bf=[("Timberwatch Elf", {"sick": True})])).can("Activate Timberwatch Elf (pump)")


# ---------------------------------------------------------------- Quirion Ranger
# "Return a Forest you control to its owner's hand: Untap target creature. Activate only once each turn."  {G} 1/1.
def test_quirion_ranger_bounces_forest_untaps_creature_once_per_turn():
    g = Game(me=seat(bf=[("Quirion Ranger", {"sick": True}), ("Forest", T), ("Llanowar Elves", T)]))
    assert g.can("Activate Quirion Ranger (untap)")
    g.activate("Activate Quirion Ranger (untap)", g.perm("Llanowar Elves"), g.perm("Forest"))  # the target, then the cost
    assert g.perm("Forest") is None and g.hand_names() == ["Forest"]  # cost paid on activation
    g.resolve()
    assert not g.perm("Llanowar Elves").tapped
    g.state.players[0].battlefield.append(__import__("game").state.Permanent(__import__("game").CARD_DEFS["Forest"]))
    assert not g.can("Activate Quirion Ranger (untap)")
    assert not Game(me=seat(bf=["Quirion Ranger", "Island"])).can("Activate Quirion Ranger (untap)")
    assert not Game(me=seat(bf=["Quirion Ranger"]), opp=seat(bf=["Forest"])).can("Activate Quirion Ranger (untap)")


def test_quirion_ranger_can_return_a_nonbasic_forest():
    assert Game(me=seat(bf=["Quirion Ranger", "Gingerbread Cabin"])).can("Activate Quirion Ranger (untap)")


def test_quirion_ranger_once_each_turn_including_the_opponents():
    g = Game(me=seat(bf=["Quirion Ranger", "Forest", "Forest", ("Llanowar Elves", T)]), opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]))
    g.activate("Activate Quirion Ranger (untap)", g.perm("Llanowar Elves"), g.perm("Forest"))
    g.resolve()
    g.start_turn(1)
    g.give_turn_to(1)
    g.cast("Cast Lightning Bolt", "Target any: opponent")
    g.pass_()
    assert g.state.active_idx == 0 and g.can("Activate Quirion Ranger (untap)")


# ---------------------------------------------------------------- Gladecover Scout / Silhana Ledgewalker / Slippery Bogle
def test_hexproof_creatures_untargetable_by_opponent_only():
    for name in ("Gladecover Scout", "Silhana Ledgewalker"):
        g = Game(me=seat(bf=["Mountain"], hand=["Lightning Bolt"]), opp=seat(bf=[name]))
        g.cast("Cast Lightning Bolt")
        assert not g.can_target(g.opp_perm(name)), name
        g2 = Game(me=seat(bf=["Mountain", name], hand=["Lightning Bolt"]))
        g2.cast("Cast Lightning Bolt")
        assert g2.can_target(g2.perm(name)), name


def test_silhana_ledgewalker_only_blocked_by_flyers():
    from game.effects.combat import can_block
    g = Game(me=seat(bf=["Silhana Ledgewalker"]), opp=seat(bf=["Llanowar Elves", "Kitchen Imp"]))
    s = g.perm("Silhana Ledgewalker")
    assert not can_block(g.state, g.opp_perm("Llanowar Elves"), s)
    assert can_block(g.state, g.opp_perm("Kitchen Imp"), s)


def test_silhana_ledgewalker_not_blockable_by_reach():
    """'can't be blocked except by creatures with flying' -- reach doesn't qualify (unlike blocking a flyer)."""
    from game.effects.combat import can_block
    g = Game(me=seat(bf=["Silhana Ledgewalker"]), opp=seat(bf=["Bramble Wurm"]))
    assert not can_block(g.state, g.opp_perm("Bramble Wurm"), g.perm("Silhana Ledgewalker"))


# ---------------------------------------------------------------- Rancor
# "Enchant creature / Enchanted creature gets +2/+0 and has trample. / When this Aura is put into a graveyard from the
#  battlefield, return it to its owner's hand."  {G}.
def test_rancor_cast_needs_a_creature_target():
    assert not Game(me=seat(bf=["Forest"], hand=["Rancor"])).can("Cast Rancor")
    assert Game(me=seat(bf=["Forest"], hand=["Rancor"]), opp=seat(bf=["Guttersnipe"])).can("Cast Rancor")
    assert not Game(me=seat(bf=["Forest", "Llanowar Elves"], hand=["Rancor"]), phase=Phase.END).can("Cast Rancor")


@pytest.mark.parametrize("aura,lands", [("Rancor", ["Forest"]), ("Ancestral Mask", ["Forest", "Forest", "Forest"]),
                                        ("Armadillo Cloak", ["Forest", "Plains", "Plains"]), ("Ethereal Armor", ["Plains"])])
def test_aura_not_castable_when_the_only_creature_is_hexproof(aura, lands):
    """601.2c: an Aura spell needs a legal object to enchant; an opponent's hexproof creature isn't one."""
    assert not Game(me=seat(bf=lands, hand=[aura]), opp=seat(bf=["Gladecover Scout"])).can(f"Cast {aura}")


def test_rancor_buff_and_returns_to_hand_when_creature_dies():
    g = Game(me=seat(bf=["Forest", "Llanowar Elves"], hand=["Rancor"]), opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]))
    elf = g.perm("Llanowar Elves")
    g.cast("Cast Rancor", elf)
    g.resolve()
    assert g.power(elf) == 3 and g.toughness(elf) == 1 and g.has_kw(elf, "trample")
    g.give_turn_to(1)
    g.cast("Cast Lightning Bolt", elf)
    g.resolve()
    g.resolve()
    assert g.perm("Llanowar Elves") is None and g.perm("Rancor") is None and g.hand_names() == ["Rancor"]


def test_rancor_returns_by_a_trigger_that_uses_the_stack():  # D-66
    """The return is a triggered ability: Rancor goes to the graveyard, its trigger goes on the stack, and a player may
    respond -- exile the graveyards first, and the trigger finds no Rancor to return (400.7). The engine used to put
    Rancor straight into its owner's hand."""
    g = Game(me=seat(bf=["Forest", "Llanowar Elves", ("Rancor", {"aura_on": (0, 1)})]),
             opp=seat(bf=["Mountain", "Island", "Relic of Progenitus"], hand=["Lightning Bolt"], library=["Plains"]),
             active=1)
    g.cast("Cast Lightning Bolt", g.perm("Llanowar Elves"))
    g.pass_()
    g.pass_()  # the Bolt resolves: the Elves die, Rancor goes to the graveyard and its trigger on the stack
    assert g.stack_names() == ["Rancor"] and "Rancor" in g.gy_names() and g.hand_names() == []
    g.activate("Activate Relic of Progenitus (draw)")  # the turn player has priority: exile all graveyards
    g.resolve()
    assert g.hand_names() == [] and "Rancor" in g.exile_names() and g.gy_names() == []


def test_rancor_fizzles_to_graveyard_if_target_gone_not_to_hand():
    """Only an Aura put into the graveyard *from the battlefield* returns; a countered / fizzled Rancor stays."""
    g = Game(me=seat(bf=["Forest", "Llanowar Elves"], hand=["Rancor"]), opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]))
    g.cast("Cast Rancor", g.perm("Llanowar Elves"))
    g.as_opponent_priority()
    g.cast("Cast Lightning Bolt", g.perm("Llanowar Elves"))
    g.resolve()
    assert "Rancor" in g.gy_names() and g.hand_names() == []


# ---------------------------------------------------------------- Ancestral Mask
# "Enchant creature / Enchanted creature gets +2/+2 for each other enchantment on the battlefield."  {2}{G}.
def test_ancestral_mask_counts_my_other_enchantments():
    g = Game(me=seat(bf=["Forest", "Forest", "Forest", "Llanowar Elves", ("Rancor", {"aura_on": (0, 3)}), "Makeshift Munitions"],
                     hand=["Ancestral Mask"]))
    elf = g.perm("Llanowar Elves")
    g.cast("Cast Ancestral Mask", elf)
    g.resolve()
    assert g.power(elf) == 1 + 2 + 4 and g.toughness(elf) == 1 + 4


def test_ancestral_mask_counts_other_enchantments_on_both_sides():
    g = Game(me=seat(bf=["Forest", "Forest", "Forest", "Llanowar Elves", ("Rancor", {"aura_on": (0, 3)})], hand=["Ancestral Mask"]),
             opp=seat(bf=["Makeshift Munitions"]))
    elf = g.perm("Llanowar Elves")
    assert g.can("Cast Ancestral Mask")
    g.cast("Cast Ancestral Mask", elf)
    g.resolve()
    assert g.power(elf) == 1 + 2 + 4 and g.toughness(elf) == 1 + 4  # Rancor +2/+0; two other enchantments


def test_ancestral_mask_counts_an_unbestowed_nyxborn_hydra():
    g = Game(me=seat(bf=["Llanowar Elves", ("Ancestral Mask", {"aura_on": (0, 0)}), "Nyxborn Hydra"]))
    assert g.power(g.perm("Llanowar Elves")) == 3


# ---------------------------------------------------------------- Utopia Sprawl
# "Enchant Forest / As this Aura enters, choose a color. / Whenever enchanted Forest is tapped for mana, its controller
#  adds an additional one mana of the chosen color."  {G}.
def test_utopia_sprawl_may_enchant_an_opponents_forest():
    """303.4a: "Enchant Forest" targets any Forest, an opponent's too (D-49: only my own counted)."""
    assert Game(me=seat(bf=["Lotus Petal"], hand=["Utopia Sprawl"]), opp=seat(bf=["Forest"])).can("Cast Utopia Sprawl")


def test_utopia_sprawl_enchant_forest_and_bonus_mana():
    assert not Game(me=seat(bf=["Island"], hand=["Utopia Sprawl"]), extra_names=["Forest"]).can("Cast Utopia Sprawl")
    g = Game(me=seat(bf=["Forest", "Forest"], hand=["Utopia Sprawl"]))
    assert g.can("Cast Utopia Sprawl")
    f1, f2 = g.perms("Forest")
    g.cast("Cast Utopia Sprawl", f2, taps=["Tap Forest"])  # enchant the untapped Forest
    g.resolve("Choose color: B")  # chosen as it enters
    enchanted = next(p for p in g.perms("Forest") if not p.tapped)
    g.do("Tap Forest")
    assert g.me.mana_pool.get("G") == 1 and g.me.mana_pool.get("B") == 1 and enchanted.tapped


def test_utopia_sprawl_color_is_chosen_as_it_enters_not_on_cast():
    """'As this Aura enters, choose a color' (owner, 2026-12-23: chosen on entering, not on cast)."""
    g = Game(me=seat(bf=["Forest", "Forest"], hand=["Utopia Sprawl"]))
    f1, _f2 = g.perms("Forest")
    g.do("Cast Utopia Sprawl")
    assert g.pending != "choose_cast_mode", f"color asked at cast: {g.labels()}"
    g.choose(f1)
    g.pay()
    assert g.stack_names() == ["Utopia Sprawl"] and g.pending is None  # on the stack, no color yet
    g.resolve()
    assert g.pending == "choose_a_color" and g.perm("Utopia Sprawl") is None  # asked as it enters, before it's there
    g.resolve("Choose color: U")
    assert g.perm("Utopia Sprawl").flags["bonus_mana_color"] == "U"


def test_utopia_sprawl_can_enchant_a_nonbasic_forest():
    assert Game(me=seat(bf=["Gingerbread Cabin", "Island"], hand=["Utopia Sprawl"])).can("Cast Utopia Sprawl")


# ---------------------------------------------------------------- Abundant Growth
# "Enchant land / When this Aura enters, draw a card. / Enchanted land has "{T}: Add one mana of any color." "  {G}.
def test_abundant_growth():
    g = Game(me=seat(bf=["Forest", "Island"], hand=["Abundant Growth"], library=["Plains"]))
    assert g.can("Cast Abundant Growth")
    g.cast("Cast Abundant Growth", g.perm("Island"), taps=["Tap Forest"])
    g.resolve()
    assert g.hand_names() == ["Plains"]
    assert g.can("Tap Island for R")
    g.do("Tap Island for R")
    assert g.me.mana_pool == {"R": 1}
    assert not Game(me=seat(bf=["Island"], hand=["Abundant Growth"])).can("Cast Abundant Growth")


# ---------------------------------------------------------------- Nyxborn Hydra
# "Bestow {X}{G}{G} / Reach, trample / This permanent enters with X +1/+1 counters on it. / Enchanted creature gets +1/+1
#  for each +1/+1 counter on this Aura and has reach and trample."  {X}{G} 0/1 Enchantment Creature.
@pytest.mark.parametrize("picks,x", [(["X=10", "X=1"], 11), (["X=10", "X=0"], 10), (["X=9"], 9)])
def test_nyxborn_hydra_x_has_no_upper_limit(picks, x):
    """107.3a: its controller chooses any X they can pay. Two Priests of Titania and four other Elves make {G} x12, so
    X=11. Past the last button the rest of X is asked for again, and the picks add up."""
    g = Game(me=seat(bf=["Priest of Titania"] * 2 + ["Llanowar Elves"] * 4, hand=["Nyxborn Hydra"]))
    g.do("Cast Nyxborn Hydra")
    g.do("Mode 1")
    for pick in picks:
        assert g.pending == "choose_cast_x"
        g.do(pick)
    assert g.pending == "pay_cost" and g.state.pending_resolution["remaining"] == {"G": 1, "generic": x}


def test_nyxborn_hydra_asks_for_the_rest_of_x_only_when_more_is_payable():
    """One Priest and ten summoning-sick Elves make {G} x11, all from the Priest: X=10 is the most that can be paid, so
    nothing more is asked."""
    g = Game(me=seat(bf=["Priest of Titania"] + [("Llanowar Elves", {"sick": True})] * 10, hand=["Nyxborn Hydra"]))
    g.do("Cast Nyxborn Hydra")
    g.do("Mode 1")
    g.do("X=10")
    assert g.pending == "pay_cost" and g.state.pending_resolution["remaining"] == {"G": 1, "generic": 10}


def test_nyxborn_hydra_bestowed_with_x_over_twenty():
    """Three Priests and five other Elves make {G} x24 from the Priests: {X}{G}{G} with X=22, in three picks. No mana
    ability is legal while X is being chosen (601.2g comes later), and no pick offers more than can be paid."""
    g = Game(me=seat(bf=["Priest of Titania"] * 3 + [("Llanowar Elves", {"sick": True})] * 5, hand=["Nyxborn Hydra"]))
    host = g.perm("Llanowar Elves")
    g.do("Cast Nyxborn Hydra")
    g.do("Mode 2")
    for pick in ("X=10", "X=10"):
        assert not g.can("Tap Priest of Titania")
        g.do(pick)
    assert set(g.labels()) == {"X=0", "X=1", "X=2"}
    g.cast("X=2", host)
    g.resolve()
    hydra = g.perm("Nyxborn Hydra")
    assert hydra.flags["enchanting"] is host and hydra.counters["+1/+1"] == 22
    assert (g.power(host), g.toughness(host)) == (23, 23)


def test_nyxborn_hydra_creature_mode_x_counters():
    g = Game(me=seat(bf=["Forest", "Forest", "Forest"], hand=["Nyxborn Hydra"]))
    g.cast("Cast Nyxborn Hydra", "Mode 1", "X=2")
    g.resolve()
    h = g.perm("Nyxborn Hydra")
    assert h.counters.get("+1/+1") == 2 and g.power(h) == 2 and g.toughness(h) == 3


def test_nyxborn_hydra_bestow_x_affordability():
    g = Game(me=seat(bf=["Forest", "Forest", "Forest", "Llanowar Elves"], hand=["Nyxborn Hydra"]))
    g.do("Cast Nyxborn Hydra")
    g.do("Mode 2")  # bestow {X}{G}{G}: with 4 green sources, X up to 2
    assert {"X=0", "X=1", "X=2"} <= set(g.labels()) and "X=3" not in g.labels()


def test_nyxborn_hydra_bestow_gives_counters_as_pt():
    g = Game(me=seat(bf=["Forest", "Forest", "Forest", "Guttersnipe"], hand=["Nyxborn Hydra"]))
    gs = g.perm("Guttersnipe")
    g.cast("Cast Nyxborn Hydra", "Mode 2", "X=1", gs)
    g.resolve()
    assert g.power(gs) == 3 and g.toughness(gs) == 3


def test_nyxborn_hydra_bestowed_grants_reach_and_trample():
    g = Game(me=seat(bf=["Forest", "Forest", "Forest", "Guttersnipe"], hand=["Nyxborn Hydra"]))
    gs = g.perm("Guttersnipe")
    g.cast("Cast Nyxborn Hydra", "Mode 2", "X=1", gs)
    g.resolve()
    assert g.has_kw(gs, "reach") and g.has_kw(gs, "trample")


def test_nyxborn_hydra_bestow_falls_off_becomes_creature():
    g = Game(me=seat(bf=["Forest", "Forest", "Forest", "Llanowar Elves"], hand=["Nyxborn Hydra"]),
             opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]))
    g.cast("Cast Nyxborn Hydra", "Mode 2", "X=1", g.perm("Llanowar Elves"), taps=["Tap Forest", "Tap Forest", "Tap Forest"])
    g.resolve()
    g.give_turn_to(1)
    g.cast("Cast Lightning Bolt", g.perm("Llanowar Elves"))
    g.resolve()
    h = g.perm("Nyxborn Hydra")
    from game.cards import CardType
    assert h is not None and h.card_type == CardType.CREATURE and g.power(h) == 1 and g.toughness(h) == 2


@XF("D-94")
def test_nyxborn_hydra_whose_host_a_spell_destroys_is_a_creature_once_that_spell_has_resolved():
    """D-94, authorized (REPORT.md). "If a bestowed Aura becomes unattached, it ceases to be bestowed" (702.103f), at once:
    unlike an ordinary Aura's trip to the graveyard (704.5m), that is no state-based action, so as Cast Down destroys
    the host, the Hydra is an enchantment creature again before the spell has finished resolving. Since D-85 the
    engine leaves it an Aura until the priority round's state-based check: authorized by the owner, 2026-12-28, since
    no card in the pool reads it mid-resolution. Fails by design."""
    from game.cards import CardType
    from game.effects.stack import resolve_top_of_stack
    g = Game(me=seat(bf=["Forest", "Forest", "Forest", "Llanowar Elves"], hand=["Nyxborn Hydra"]),
             opp=seat(bf=["Swamp", "Swamp"], hand=["Cast Down"]))
    g.cast("Cast Nyxborn Hydra", "Mode 2", "X=1", g.perm("Llanowar Elves"), taps=["Tap Forest", "Tap Forest", "Tap Forest"])
    g.resolve()
    g.give_turn_to(1)
    g.cast("Cast Cast Down", g.perm("Llanowar Elves"))
    resolve_top_of_stack(g.state)  # Cast Down resolves; no player has received priority since
    assert g.gy_names(0) == ["Llanowar Elves"] and g.gy_names(1) == ["Cast Down"]
    assert g.perm("Nyxborn Hydra").card_type == CardType.CREATURE, "D-94: a creature as soon as its host has left"


# ---------------------------------------------------------------- Ancient Stirrings
# "Look at the top five cards of your library. You may reveal a colorless card from among them and put it into your hand.
#  Then put the rest on the bottom of your library in any order."  Sorcery {G}.
def test_ancient_stirrings_takes_a_colorless_land_or_artifact():
    g = Game(me=seat(bf=["Forest"], hand=["Ancient Stirrings"], library=["Lightning Bolt", "Urza's Tower", "Chromatic Star", "Guttersnipe", "Island", "Plains"]))
    assert g.can("Cast Ancient Stirrings")
    g.cast("Cast Ancient Stirrings")
    g.resolve()
    labels = set(g.labels())
    assert {"Choose: Urza's Tower", "Choose: Chromatic Star", "Choose: Island"} <= labels
    assert "Choose: Lightning Bolt" not in labels and "Choose: Guttersnipe" not in labels
    g.resolve("Choose: Urza's Tower")
    assert "Decline (Ancient Stirrings)" not in g.labels()  # now ordering the rest
    g.resolve("Choose: Island", "Choose: Lightning Bolt", "Choose: Guttersnipe")
    assert g.hand_names() == ["Urza's Tower"] and g.pending is None
    assert g.lib_names() == ["Plains", "Island", "Lightning Bolt", "Guttersnipe", "Chromatic Star"]


def test_ancient_stirrings_can_take_a_colorless_creature():
    g = Game(me=seat(bf=["Forest"], hand=["Ancient Stirrings"], library=["Myr Enforcer", "Plains"]))
    g.cast("Cast Ancient Stirrings")
    g.resolve()
    assert "Choose: Myr Enforcer" in g.labels()


def test_ancient_stirrings_card_is_in_hand_while_the_rest_are_ordered():
    """"You may reveal a colorless card from among them and put it into your hand. Then put the rest on the bottom of
    your library in any order": the card is in hand while that order is chosen (608.2c). D-89, fixed in the deviation
    batch (owner, 2026-12-28)."""
    g = Game(me=seat(bf=["Forest"], hand=["Ancient Stirrings"], library=["Urza's Tower", "Island", "Plains"]))
    g.cast("Cast Ancient Stirrings")
    g.resolve("Choose: Urza's Tower")
    assert g.pending == "ancient_stirrings"  # ordering Island and Plains
    assert g.hand_names() == ["Urza's Tower"], "the card is in hand before the rest go to the bottom"


def test_ancient_stirrings_rest_on_the_bottom_in_any_order():
    """'in any order': the player chooses the order of the bottomed cards."""
    g = Game(me=seat(bf=["Forest"], hand=["Ancient Stirrings"], library=["Island", "Plains", "Swamp", "Mountain", "Forest"]))
    g.cast("Cast Ancient Stirrings")
    g.resolve("Decline (Ancient Stirrings)")
    assert g.pending is not None, "expected an ordering decision for the bottomed cards"
    assert {"Choose: Island", "Choose: Plains", "Choose: Swamp", "Choose: Mountain", "Choose: Forest"} <= set(g.labels())
    g.resolve("Choose: Mountain", "Choose: Island", "Choose: Forest", "Choose: Plains")
    assert g.pending is None and g.lib_names() == ["Mountain", "Island", "Forest", "Plains", "Swamp"]


# ---------------------------------------------------------------- Lead the Stampede
# "Look at the top five ... You may reveal any number of creature cards ... into your hand. Put the rest on the bottom
#  of your library in any order."  Sorcery {2}{G}.
def test_lead_the_stampede():
    g = Game(me=seat(bf=["Forest", "Island", "Island"], hand=["Lead the Stampede"],
                     library=["Guttersnipe", "Plains", "Llanowar Elves", "Lightning Bolt", "Kitchen Imp", "Swamp"]))
    assert g.can("Cast Lead the Stampede")
    g.cast("Cast Lead the Stampede")
    g.resolve("Keep (select to hand)")  # Guttersnipe
    assert "Keep (select to hand)" not in g.labels()  # Plains is not a creature
    g.resolve("Bottom (select to hand)", "Keep (select to hand)", "Bottom (select to hand)", "Bottom (select to hand)")
    # rest on the bottom in an order I choose
    g.resolve("Choose: Lightning Bolt", "Choose: Plains", "Choose: Kitchen Imp")
    assert sorted(g.hand_names()) == ["Guttersnipe", "Llanowar Elves"]
    assert g.lib_names()[0] == "Swamp" and sorted(g.lib_names()[1:]) == ["Kitchen Imp", "Lightning Bolt", "Plains"]


def test_lead_the_stampede_kept_cards_are_in_hand_while_the_rest_are_ordered():
    """"You may reveal any number of creature cards from among them and put the revealed cards into your hand. Put the
    rest on the bottom of your library in any order": the kept cards are in hand while that order is chosen (608.2c).
    D-89, fixed in the deviation batch (owner, 2026-12-28)."""
    g = Game(me=seat(bf=["Forest", "Island", "Island"], hand=["Lead the Stampede"],
                     library=["Guttersnipe", "Plains", "Lightning Bolt", "Island", "Swamp"]))
    g.cast("Cast Lead the Stampede")
    g.resolve("Keep (select to hand)")
    g.resolve("Bottom (select to hand)", "Bottom (select to hand)", "Bottom (select to hand)",
              "Bottom (select to hand)")
    assert g.pending == "select_to_hand"  # ordering the four
    assert g.hand_names() == ["Guttersnipe"], "the kept card is in hand before the rest go to the bottom"


# ---------------------------------------------------------------- Winding Way
# "Choose creature or land. Reveal the top four cards of your library. Put all cards of the chosen type revealed this way
#  into your hand and the rest into your graveyard."  Sorcery {1}{G}.
@pytest.mark.parametrize("mode,kept", [("Choose type: creature", ["Guttersnipe", "Llanowar Elves"]), ("Choose type: land", ["Plains"])])
def test_winding_way(mode, kept):
    g = Game(me=seat(bf=["Forest", "Island"], hand=["Winding Way"], library=["Guttersnipe", "Plains", "Llanowar Elves", "Lightning Bolt", "Swamp"]))
    assert g.can("Cast Winding Way")
    g.cast("Cast Winding Way")
    g.resolve(mode)
    assert sorted(g.hand_names()) == kept and g.lib_names() == ["Swamp"]
    assert len(g.gy_names()) == 1 + 4 - len(kept)


def test_winding_way_choice_is_made_on_resolution_not_on_cast():
    """'Choose creature or land.' is not a modal spell (no bulleted modes, 700.2), so the choice is an instruction
    followed on resolution (608.2d), after e.g. a Brainstorm in response has changed the top four."""
    g = Game(me=seat(bf=["Forest", "Island"], hand=["Winding Way"], library=["Guttersnipe", "Plains", "Swamp", "Island"]))
    g.do("Cast Winding Way")
    assert g.pending != "choose_cast_mode", f"choice asked at cast: {g.labels()}"
    g.pay()
    assert g.stack_names() == ["Winding Way"]
    g.resolve()
    assert g.pending == "choose_card_type" and g.lib_names() == ["Guttersnipe", "Plains", "Swamp", "Island"]
    g.resolve("Choose type: land")
    assert sorted(g.hand_names()) == ["Island", "Plains", "Swamp"]


# ---------------------------------------------------------------- Malevolent Rumble
# "Reveal the top four cards of your library. You may put a permanent card from among them into your hand. Put the rest
#  into your graveyard. Create a 0/1 colorless Eldrazi Spawn creature token with 'Sacrifice this token: Add {C}.'"
def test_malevolent_rumble():
    g = Game(me=seat(bf=["Forest", "Island"], hand=["Malevolent Rumble"], library=["Lightning Bolt", "Guttersnipe", "Rancor", "Plains", "Swamp"]))
    assert g.can("Cast Malevolent Rumble")
    g.cast("Cast Malevolent Rumble")
    g.resolve()
    assert {"Choose: Guttersnipe", "Choose: Rancor", "Choose: Plains"} <= set(g.labels()) and "Choose: Lightning Bolt" not in g.labels()
    g.resolve("Choose: Rancor")
    assert g.hand_names() == ["Rancor"] and sorted(g.gy_names()) == ["Guttersnipe", "Lightning Bolt", "Malevolent Rumble", "Plains"]
    spawn = g.perm("Eldrazi Spawn")
    assert spawn is not None and g.power(spawn) == 0 and g.toughness(spawn) == 1


def test_malevolent_rumble_follows_its_printed_order():
    """608.2c: its instructions in their printed order, as it resolves: the reveal, the card put into the hand, the rest
    into the graveyard, then the Eldrazi Spawn; the spell itself goes to its graveyard last (608.2n). So no Spawn is
    there while the choice is made. D-91, fixed on memory-record (coordinator, 2026-12-26): the engine made the Spawn
    first and put the rest into the graveyard before the chosen card into the hand."""
    g = Game(me=seat(bf=["Forest", "Island"], hand=["Malevolent Rumble"],
                     library=["Lightning Bolt", "Guttersnipe", "Rancor", "Plains", "Swamp"]))
    g.state.record_log = []
    g.cast("Cast Malevolent Rumble")
    g.resolve()
    assert g.pending == "malevolent_rumble" and g.perm("Eldrazi Spawn") is None
    g.resolve("Choose: Rancor")
    seen = [(e["kind"], e.get("card"), e.get("to_zone")) for e in g.state.record_log
            if e["kind"] in ("reveal", "choice", "move")]
    assert seen == [("reveal", None, None), ("choice", None, None), ("move", "Rancor", "hand"),
                    ("move", "Lightning Bolt", "graveyard"), ("move", "Guttersnipe", "graveyard"),
                    ("move", "Plains", "graveyard"), ("move", "Eldrazi Spawn", "battlefield"),
                    ("move", "Malevolent Rumble", "graveyard")]


def test_eldrazi_spawn_sacrifice_floats_C():
    g = Game(me=seat(bf=["Forest", "Island"], hand=["Malevolent Rumble"], library=["Plains"] * 5))
    g.cast("Cast Malevolent Rumble")
    g.resolve("Decline (Malevolent Rumble)")
    g.do("Tap Eldrazi Spawn")
    assert g.me.mana_pool == {"C": 1} and g.stack_names() == [] and g.perm("Eldrazi Spawn") is None  # a mana ability: no stack


def test_eldrazi_spawn_is_a_mana_ability_usable_while_paying():
    """'Sacrifice this token: Add {C}.' is a mana ability (605.1a): usable in the middle of paying a cost."""
    g = Game(me=seat(bf=["Forest", "Island"], hand=["Malevolent Rumble", "Chromatic Star"], library=["Plains"] * 5))
    g.cast("Cast Malevolent Rumble")
    g.resolve("Decline (Malevolent Rumble)")
    assert g.can("Cast Chromatic Star")  # {1}: the only source is the Spawn
    g.cast("Cast Chromatic Star")
    g.resolve()
    assert g.perm("Chromatic Star") is not None and g.perm("Eldrazi Spawn") is None


# ---------------------------------------------------------------- Pulse of Murasa
# "Return target creature or land card from a graveyard to its owner's hand. You gain 6 life."  Instant {2}{G}.
def test_pulse_of_murasa_either_graveyard_to_owners_hand():
    assert not Game(me=seat(bf=["Forest", "Island", "Island"], hand=["Pulse of Murasa"], gy=["Lightning Bolt"])).can("Cast Pulse of Murasa")
    g = Game(me=seat(bf=["Forest", "Island", "Island"], hand=["Pulse of Murasa"]), opp=seat(gy=["Guttersnipe"]), phase=Phase.END)
    assert g.can("Cast Pulse of Murasa")
    g.cast("Cast Pulse of Murasa", g.gy_card("Guttersnipe", 1))
    g.resolve()
    assert g.hand_names(1) == ["Guttersnipe"] and g.me.life_total == 26


def test_pulse_of_murasa_fizzles_without_life_if_target_gone():
    g = Game(me=seat(bf=["Forest", "Island", "Island"], hand=["Pulse of Murasa"], gy=["Guttersnipe"]),
             opp=seat(hand=["Bojuka Bog"]))
    g.cast("Cast Pulse of Murasa", g.gy_card("Guttersnipe"))
    g.state.players[0].graveyard.clear()  # stand-in for "the card left the graveyard in response"
    g.resolve()
    assert g.me.life_total == 20 and g.hand_names() == []


# ---------------------------------------------------------------- Crop Rotation
# "As an additional cost to cast this spell, sacrifice a land. / Search your library for a land card, put that card onto
#  the battlefield, then shuffle."  Instant {G}.
def test_crop_rotation():
    g = Game(me=seat(bf=["Forest", "Island"], hand=["Crop Rotation"], library=["Urza's Tower", "Plains"]), phase=Phase.END)
    assert g.can("Cast Crop Rotation")
    g.cast("Cast Crop Rotation", g.perm("Island"), taps=["Tap Forest"])
    g.resolve("Choose: Urza's Tower")
    assert g.perm("Urza's Tower") is not None and not g.perm("Urza's Tower").tapped and "Island" in g.gy_names()


def test_crop_rotation_is_on_the_stack_until_it_resolves():
    """Crop Rotation is a spell on the stack (601.2a), not in the graveyard, until it resolves -- its search included:
    it goes to the graveyard as the final part of its resolution (608.2n, D-65)."""
    g = Game(me=seat(bf=["Forest", "Island"], hand=["Crop Rotation"], library=["Plains"]))
    g.cast("Cast Crop Rotation", g.perm("Island"), taps=["Tap Forest"])
    assert g.stack_names() == ["Crop Rotation"] and g.gy_names() == ["Island"] and g.hand_names() == []
    g.resolve()
    assert g.pending == "search_fetch" and g.stack_names() == ["Crop Rotation"] and g.gy_names() == ["Island"]
    g.resolve("Choose: Plains")
    assert sorted(g.gy_names()) == ["Crop Rotation", "Island"] and g.stack_names() == []


def test_crop_rotation_can_sacrifice_the_forest_that_paid_for_it():
    g = Game(me=seat(bf=["Forest"], hand=["Crop Rotation"], library=["Urza's Tower"]))
    assert g.can("Cast Crop Rotation")


def test_crop_rotation_can_sacrifice_a_tron_land():
    assert Game(me=seat(bf=["Forest", "Urza's Mine"], hand=["Crop Rotation"]), extra_names=["Island"]).can("Cast Crop Rotation") and \
        _crop_sac_choices(["Forest", "Urza's Mine"]) == {"Forest", "Urza's Mine"}


def _crop_sac_choices(bf):
    g = Game(me=seat(bf=bf, hand=["Crop Rotation"]))
    g.do("Cast Crop Rotation")
    if g.paying():
        g.pay()
    return {p.card_def.name for p in g.targets()}


def test_crop_rotation_needs_a_land_to_sacrifice():
    assert not Game(me=seat(bf=["Llanowar Elves"], hand=["Crop Rotation"])).can("Cast Crop Rotation")


# ---------------------------------------------------------------- Land Grant
# "If you have no land cards in hand, you may reveal your hand rather than pay this spell's mana cost. / Search your
#  library for a Forest card, reveal that card, put it into your hand, then shuffle."  Sorcery {1}{G}.
def test_land_grant_free_only_without_lands_in_hand():
    assert Game(me=seat(hand=["Land Grant", "Lightning Bolt"])).can("Cast Land Grant (free)")
    assert not Game(me=seat(hand=["Land Grant", "Island"])).can("Cast Land Grant (free)")
    assert not Game(me=seat(hand=["Land Grant"]), phase=Phase.END).can("Cast Land Grant (free)")
    assert Game(me=seat(bf=["Forest", "Island"], hand=["Land Grant", "Island"])).can("Cast Land Grant")


def test_land_grant_finds_a_forest():
    g = Game(me=seat(hand=["Land Grant"], library=["Plains", "Forest", "Island"]))
    g.cast("Cast Land Grant (free)")
    g.resolve()
    assert g.pending == "search_fetch" and [x for x in g.labels() if x.startswith("Choose:")] == ["Choose: Forest"]
    g.resolve("Choose: Forest")
    assert g.hand_names() == ["Forest"]


def test_land_grant_finds_a_nonbasic_forest_card():
    g = Game(me=seat(hand=["Land Grant"], library=["Plains", "Gingerbread Cabin", "Forest"]))
    g.cast("Cast Land Grant (free)")
    g.resolve()
    assert sorted(x for x in g.labels() if x.startswith("Choose:")) == ["Choose: Forest", "Choose: Gingerbread Cabin"]
    g.resolve("Choose: Gingerbread Cabin")
    assert g.hand_names() == ["Gingerbread Cabin"]


# ---------------------------------------------------------------- Generous Ent
# "Reach / When this creature enters, create a Food token. / Forestcycling {1}"  {5}{G} 5/7.
def test_generous_ent_cast_food_and_forestcycling():
    g = Game(me=seat(bf=["Forest"] + ["Island"] * 5, hand=["Generous Ent"]))
    assert g.can("Cast Generous Ent")
    g.cast("Cast Generous Ent")
    g.resolve()
    assert g.perm("Food") is not None and g.has_kw(g.perm("Generous Ent"), "reach")
    g2 = Game(me=seat(bf=["Island"], hand=["Generous Ent"], library=["Plains", "Forest"]), phase=Phase.END)
    assert g2.can("Forestcycle Generous Ent")
    g2.activate("Forestcycle Generous Ent")
    g2.resolve()
    g2.resolve("Choose: Forest") if g2.pending else None
    assert g2.hand_names() == ["Forest"] and "Generous Ent" in g2.gy_names()


def test_generous_ent_forestcycling_finds_a_nonbasic_forest():
    g = Game(me=seat(bf=["Island"], hand=["Generous Ent"], library=["Plains", "Gingerbread Cabin"]))
    g.activate("Forestcycle Generous Ent")
    g.resolve()
    g.resolve("Choose: Gingerbread Cabin") if g.pending else None
    assert g.hand_names() == ["Gingerbread Cabin"]


def test_food_token():
    """Food: '{2}, {T}, Sacrifice this token: You gain 3 life.'"""
    g = Game(me=seat(bf=["Forest"] + ["Island"] * 7, hand=["Generous Ent"]))
    g.cast("Cast Generous Ent", taps=["Tap Forest"] + ["Tap Island"] * 5)
    g.resolve()
    assert g.can("Activate Food (sac)")
    g.activate("Activate Food (sac)")
    g.resolve()
    assert g.me.life_total == 23 and g.perm("Food") is None


# ---------------------------------------------------------------- Gingerbread Cabin
# "({T}: Add {G}.) / This land enters tapped unless you control three or more other Forests. / When this land enters
#  untapped, create a Food token."
def test_gingerbread_cabin():
    g = Game(me=seat(bf=["Forest", "Forest"], hand=["Gingerbread Cabin"]))
    g.do("Play land: Gingerbread Cabin")
    g.resolve()
    assert g.perm("Gingerbread Cabin").tapped and g.perm("Food") is None
    g2 = Game(me=seat(bf=["Forest", "Forest", "Forest"], hand=["Gingerbread Cabin"]))
    g2.do("Play land: Gingerbread Cabin")
    g2.resolve()
    assert not g2.perm("Gingerbread Cabin").tapped and g2.perm("Food") is not None


def test_gingerbread_cabin_counts_wooded_ridgeline_as_a_forest():
    g = Game(me=seat(bf=["Forest", "Forest", "Wooded Ridgeline"], hand=["Gingerbread Cabin"]))
    g.do("Play land: Gingerbread Cabin")
    assert not g.perm("Gingerbread Cabin").tapped


# ---------------------------------------------------------------- Gatecreeper Vine
# "Defender / When this creature enters, you may search your library for a basic land card or a Gate card, reveal it,
#  put it into your hand, then shuffle."  {1}{G} 0/2.
def test_gatecreeper_vine():
    g = Game(me=seat(bf=["Forest", "Island"], hand=["Gatecreeper Vine"], library=["Ice Tunnel", "Plains"]))
    assert g.can("Cast Gatecreeper Vine")
    g.cast("Cast Gatecreeper Vine")
    g.resolve()
    assert "Choose: Plains" in g.labels() and "Choose: Ice Tunnel" not in g.labels() and "Decline (search)" in g.labels()
    g.resolve("Choose: Plains")
    assert g.hand_names() == ["Plains"]


def test_gatecreeper_vine_a_declined_search_does_not_shuffle():  # D-68
    """"You may search ..., then shuffle": a player who doesn't search doesn't shuffle. Finding nothing is a search,
    so it shuffles (701.23b, D-64). The engine used to shuffle on a decline."""
    for choice, shuffles in (("Decline (search)", []), ("Find nothing (search)", [3])):
        g = Game(me=seat(bf=["Forest", "Island"], hand=["Gatecreeper Vine"], library=["Plains", "Island", "Swamp"]))
        g.cast("Cast Gatecreeper Vine")
        g.resolve()
        assert g.pending == "search_fetch"
        record = g.spy_shuffles()
        g.resolve(choice)
        assert record == shuffles and g.hand_names() == [] and sorted(g.lib_names()) == ["Island", "Plains", "Swamp"], choice


def test_gatecreeper_vine_may_search_with_nothing_to_find():  # D-68
    """Whether to search is decided before looking, so the choice stands with no basic land in the library: decline
    (no shuffle) or search and find nothing (shuffle). The engine used to search and shuffle without asking."""
    g = Game(me=seat(bf=["Forest", "Island"], hand=["Gatecreeper Vine"], library=["Ice Tunnel", "Lightning Bolt"]))
    g.cast("Cast Gatecreeper Vine")
    g.resolve()
    assert g.pending == "search_fetch" and {"Decline (search)", "Find nothing (search)"} <= set(g.labels())
    record = g.spy_shuffles()
    g.resolve("Decline (search)")
    assert record == [] and g.lib_names() == ["Ice Tunnel", "Lightning Bolt"]


# ---------------------------------------------------------------- Masked Vandal
# "Changeling / When this creature enters, you may exile a creature card from your graveyard. If you do, exile target
#  artifact or enchantment an opponent controls."  {1}{G} 1/3.
def test_masked_vandal():
    g = Game(me=seat(bf=["Forest", "Island"], hand=["Masked Vandal"], gy=["Guttersnipe"]), opp=seat(bf=["Chromatic Star", "Rancor"]))
    assert g.can("Cast Masked Vandal")
    g.cast("Cast Masked Vandal")
    g.resolve(g.opp_perm("Chromatic Star"), g.gy_card("Guttersnipe"))
    assert g.opp_perm("Chromatic Star") is None and g.gy_names() == [] and g.opp_perm("Rancor") is not None


def test_masked_vandal_decline_keeps_both():
    g = Game(me=seat(bf=["Forest", "Island"], hand=["Masked Vandal"], gy=["Guttersnipe"]), opp=seat(bf=["Chromatic Star"]))
    g.cast("Cast Masked Vandal")
    g.resolve(g.opp_perm("Chromatic Star"), "Decline (graveyard)")
    assert g.opp_perm("Chromatic Star") is not None and g.gy_names() == ["Guttersnipe"]


def test_masked_vandal_trigger_whose_only_target_left_does_not_resolve():
    """608.2b: an ability whose targets have all become illegal doesn't resolve, so none of its effect happens, the
    "you may exile a creature card from your graveyard" included. The trigger targets the opponent's only artifact,
    which leaves before the trigger resolves (removed here directly): I am not asked, and Guttersnipe stays in my
    graveyard. D-84, fixed in the deviation batch (owner, 2026-12-28)."""
    g = Game(me=seat(bf=["Forest", "Island"], hand=["Masked Vandal"], gy=["Guttersnipe"]), opp=seat(bf=["Chromatic Star"]))
    g.cast("Cast Masked Vandal")
    g.resolve()
    g.pick(g.opp_perm("Chromatic Star"))
    assert g.stack_names() == ["Masked Vandal"]  # the trigger, its target chosen
    g.opp.battlefield.remove(g.opp_perm("Chromatic Star"))
    g.resolve()
    assert g.pending is None, "the trigger has no legal target left, so it does not resolve"
    assert g.gy_names() == ["Guttersnipe"] and g.exile_names() == []


def test_masked_vandal_exiled_cards_are_in_exile():
    g = Game(me=seat(bf=["Forest", "Island"], hand=["Masked Vandal"], gy=["Guttersnipe"]), opp=seat(bf=["Chromatic Star"]))
    g.cast("Cast Masked Vandal")
    g.resolve(g.opp_perm("Chromatic Star"), g.gy_card("Guttersnipe"))
    assert g.exile_names() == ["Guttersnipe"] and g.exile_names(1) == ["Chromatic Star"]


def test_masked_vandal_exiling_experimental_synthesizer_triggers_its_leaves_ability():  # D-69
    """603.6c: a "leaves the battlefield" ability triggers whatever zone the permanent goes to -- exiled, the
    Synthesizer still exiles its controller's top card."""
    g = Game(me=seat(bf=["Forest", "Island"], hand=["Masked Vandal"], gy=["Guttersnipe"]),
             opp=seat(bf=["Experimental Synthesizer"], library=["Forest", "Plains"]))
    g.cast("Cast Masked Vandal")
    g.resolve(g.opp_perm("Experimental Synthesizer"), g.gy_card("Guttersnipe"))
    assert g.exile_names(1) == ["Experimental Synthesizer"] and g.lib_names(1) == ["Plains"]
    assert [c.name for c, _until in g.state.players[1].impulse] == ["Forest"]  # exiled, playable this turn


def test_masked_vandal_can_exile_an_artifact_creature_golem():
    g = Game(me=seat(bf=["Forest", "Island"], hand=["Masked Vandal"], gy=["Guttersnipe"]), opp=seat(bf=["Boulderbranch Golem"]))
    g.cast("Cast Masked Vandal")
    g.resolve()
    assert g.can_target(g.opp_perm("Boulderbranch Golem"))


# ---------------------------------------------------------------- Changeling (Masked Vandal, Rooftop Percher)
# 702.73a: "Changeling: This object is every creature type." A characteristic-defining ability (604.3): it works in
# every zone. The creature types any pool card reads: Elf (Priest of Titania / Wellwisher / Timberwatch Elf), Human
# (Rally at the Hornburg), Dragon (Breath Weapon), Eldrazi (Writhing Chrysalis). Both read through
# cards.has_creature_type (fixed: D-42 for Masked Vandal, D-03 for Rooftop Percher).
CHANGELING = ["Masked Vandal", "Rooftop Percher"]


@pytest.mark.parametrize("name", CHANGELING)
def test_changeling_is_a_human_for_rally(name):
    g = Game(me=seat(bf=["Mountain", "Island", (name, {"sick": True})], hand=["Rally at the Hornburg"]))
    g.cast("Cast Rally at the Hornburg")
    g.resolve()
    assert has_haste(g.state, g.perm(name))


@pytest.mark.parametrize("name", CHANGELING)
def test_changeling_is_a_dragon_for_breath_weapon(name):
    g = Game(me=seat(bf=["Mountain", "Mountain", "Mountain"], hand=["Breath Weapon"]), opp=seat(bf=[name]))
    g.cast("Cast Breath Weapon")
    g.resolve()
    assert g.opp_perm(name) is not None and g.opp_perm(name).damage_marked == 0


@pytest.mark.parametrize("name", CHANGELING)
def test_changeling_is_an_eldrazi_for_writhing_chrysalis(name):
    """'Whenever you sacrifice another Eldrazi' -- a sacrificed Changeling is an Eldrazi (its last-known types)."""
    g = Game(me=seat(bf=["Swamp", "Island", "Writhing Chrysalis", name], hand=["Fanatical Offering"]))
    g.cast("Cast Fanatical Offering", g.perm(name), taps=["Tap Swamp", "Tap Island"])
    g.resolve()
    assert g.perm(name) is None and g.perm("Writhing Chrysalis").counters.get("+1/+1") == 1


@pytest.mark.parametrize("name", CHANGELING)
def test_changeling_is_every_read_type_at_once(name):
    """Every creature type simultaneously, not one chosen type: an Elf for Priest of Titania *and* a Dragon for Breath
    Weapon in the same game."""
    g = Game(me=seat(bf=["Priest of Titania", name]), opp=seat(bf=["Mountain", "Mountain", "Mountain"], hand=["Breath Weapon"]))
    g.do("Tap Priest of Titania")
    assert g.me.mana_pool == {"G": 2}
    g.give_turn_to(1)
    g.cast("Cast Breath Weapon")
    g.resolve()
    assert g.perm(name) is not None and g.perm(name).damage_marked == 0


def test_writhing_chrysalis_ignores_a_sacrificed_non_eldrazi():
    g = Game(me=seat(bf=["Swamp", "Island", "Writhing Chrysalis", "Llanowar Elves"], hand=["Fanatical Offering"]))
    g.cast("Cast Fanatical Offering", g.perm("Llanowar Elves"), taps=["Tap Swamp", "Tap Island"])
    g.resolve()
    assert not g.perm("Writhing Chrysalis").counters.get("+1/+1")


# ---------------------------------------------------------------- Ram Through
# "Target creature you control deals damage equal to its power to target creature you don't control. If the creature
#  you control has trample, excess damage is dealt to that creature's controller instead."  Instant {1}{G}.
def test_ram_through_needs_both_targets():
    assert not Game(me=seat(bf=["Forest", "Island", "Guttersnipe"], hand=["Ram Through"])).can("Cast Ram Through")
    assert not Game(me=seat(bf=["Forest", "Island"], hand=["Ram Through"]), opp=seat(bf=["Guttersnipe"])).can("Cast Ram Through")
    assert not Game(me=seat(bf=["Forest", "Island", "Guttersnipe"], hand=["Ram Through"]), opp=seat(bf=["Gladecover Scout"])).can("Cast Ram Through")
    assert Game(me=seat(bf=["Forest", "Island", "Guttersnipe"], hand=["Ram Through"]), opp=seat(bf=["Llanowar Elves"]), phase=Phase.END).can("Cast Ram Through")


def test_ram_through_one_sided_and_trample_excess():
    g = Game(me=seat(bf=["Forest", "Island", "Bramble Wurm"], hand=["Ram Through"]), opp=seat(bf=["Guttersnipe"]))
    g.cast("Cast Ram Through", g.perm("Bramble Wurm"), g.opp_perm("Guttersnipe"))
    g.resolve()
    assert g.opp_perm("Guttersnipe") is None and g.opp.life_total == 20 - 5 and g.perm("Bramble Wurm").damage_marked == 0


def test_ram_through_deathtouch_trample_needs_only_one_to_the_creature():
    g = Game(me=seat(bf=["Forest", "Island", "Swamp", "Bramble Wurm"], hand=["Ram Through", "Toxin Analysis"]), opp=seat(bf=["Murmuring Mystic"]))
    g.cast("Cast Toxin Analysis", g.perm("Bramble Wurm"), taps=["Tap Swamp"])
    g.resolve()
    g.cast("Cast Ram Through", g.perm("Bramble Wurm"), g.opp_perm("Murmuring Mystic"))
    g.resolve()
    assert g.opp_perm("Murmuring Mystic") is None and g.opp.life_total == 20 - 6 and g.me.life_total == 27


# ---------------------------------------------------------------- Bramble Wurm
# "Reach, trample / When this creature enters, you gain 5 life. / {2}{G}, Exile this card from your graveyard: You gain
#  5 life."  {6}{G} 7/6.
def test_bramble_wurm():
    g = Game(me=seat(bf=["Forest"] + ["Island"] * 6, hand=["Bramble Wurm"]))
    assert g.can("Cast Bramble Wurm")
    g.cast("Cast Bramble Wurm")
    g.resolve()
    assert g.me.life_total == 25
    g2 = Game(me=seat(bf=["Forest", "Island", "Island"], gy=["Bramble Wurm"]), phase=Phase.END)
    assert g2.can("Activate Bramble Wurm (graveyard)")
    g2.activate("Activate Bramble Wurm (graveyard)")
    g2.resolve()
    assert g2.me.life_total == 25 and g2.gy_names() == []
    assert not Game(me=seat(bf=["Forest", "Island"], gy=["Bramble Wurm"])).can("Activate Bramble Wurm (graveyard)")


def test_bramble_wurm_graveyard_ability_exiles_it():
    g = Game(me=seat(bf=["Forest", "Island", "Island"], gy=["Bramble Wurm"]))
    g.activate("Activate Bramble Wurm (graveyard)")
    g.resolve()
    assert g.exile_names() == ["Bramble Wurm"]


# ---------------------------------------------------------------- Sagu Wildling // Roost Seek
# Sagu Wildling {4}{G} 3/3 Dragon: "Flying / When this creature enters, you gain 3 life."
# Roost Seek {G} Sorcery — Omen: "Search your library for a basic land card, reveal it, put it into your hand, then
#  shuffle. (Also shuffle this card.)"
def test_sagu_wildling_omen_half_for_G():
    g = Game(me=seat(bf=["Forest"], hand=["Sagu Wildling"], library=["Plains", "Ice Tunnel"]))
    assert g.can("Cast Sagu Wildling (omen)") and not g.can("Cast Sagu Wildling")
    g.cast("Cast Sagu Wildling (omen)")
    assert g.stack_names() == ["Roost Seek"] and g.hand_names() == []  # on the stack it is only the Omen spell
    g.resolve("Choose: Plains")
    assert g.hand_names() == ["Plains"] and "Sagu Wildling" in g.lib_names() and g.gy_names() == []


def test_roost_seek_is_on_the_stack_through_its_search():  # D-65
    """The Omen card is shuffled into its owner's library as the final part of the spell's resolution, where another
    spell would go to the graveyard (608.2n): during the search it is still on the stack, not in the library searched."""
    g = Game(me=seat(bf=["Forest"], hand=["Sagu Wildling"], library=["Plains", "Ice Tunnel"]))
    g.cast("Cast Sagu Wildling (omen)")
    g.resolve()
    assert g.pending == "search_fetch" and g.stack_names() == ["Roost Seek"] and "Sagu Wildling" not in g.lib_names()
    g.resolve("Choose: Plains")
    assert "Sagu Wildling" in g.lib_names() and g.stack_names() == []


def test_sagu_wildling_creature_half_for_4G():
    g = Game(me=seat(bf=["Forest"] + ["Island"] * 4, hand=["Sagu Wildling"]))
    assert g.can("Cast Sagu Wildling")
    g.cast("Cast Sagu Wildling")
    g.resolve()
    s = g.perm("Sagu Wildling")
    assert s is not None and g.power(s) == 3 and g.toughness(s) == 3 and g.has_kw(s, "flying") and g.me.life_total == 23


def test_a_countered_roost_seek_puts_sagu_wildling_in_the_graveyard():
    """The Omen shuffle happens only on resolution; countered, the card goes to its owner's graveyard as Sagu Wildling."""
    g = Game(me=seat(bf=["Island", "Island"], hand=["Counterspell"]), opp=seat(bf=["Forest"], hand=["Sagu Wildling"]), active=1)
    g.cast("Cast Sagu Wildling (omen)")
    g.pass_()
    g.cast("Cast Counterspell", g.state.stack[0])
    g.resolve()
    assert g.gy_names(1) == ["Sagu Wildling"] and "Sagu Wildling" not in g.lib_names(1)
    assert g.gy_card("Sagu Wildling", 1).card_def.card_type.name == "CREATURE"


# ---------------------------------------------------------------- Avenging Hunter
# "Trample / When this creature enters, you take the initiative."  {4}{G} 5/4.
def test_avenging_hunter_takes_initiative_and_ventures():
    g = Game(me=seat(bf=["Forest"] + ["Island"] * 4, hand=["Avenging Hunter"], library=["Plains", "Island"]))
    assert g.can("Cast Avenging Hunter")
    g.cast("Cast Avenging Hunter")
    g.resolve()
    assert g.state.initiative_idx == 0
    g.resolve("Choose: Plains")  # Secret Entrance: search for a basic land card, reveal it, put it into your hand
    assert "Plains" in g.hand_names()


# Undercity (the Initiative's dungeon). 309.4c: each room's ability is a triggered ability, "When you move your venture
# marker into this room, ...", controlled by the dungeon's owner. D-59: they used to resolve inside the venture.
def _venture_from(g, room):
    """My upkeep venture with the initiative, from `room`; returns once the venture itself has resolved."""
    g.state.initiative_idx = 0
    g.me.dungeon_room = room
    g.enter_phase(Phase.UPKEEP)
    assert g.stack_names() == ["The Initiative"]
    g.pass_()
    g.pass_()


def test_undercity_forge_ability_uses_the_stack_and_can_be_answered():  # D-59
    g = Game(me=seat(bf=["Llanowar Elves"]), opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]))
    _venture_from(g, "Secret Entrance")
    g.choose("Enter room: Forge")
    g.pick(g.perm("Llanowar Elves"))  # targeted as the ability goes on the stack
    assert g.stack_names() == ["Undercity"] and not g.perm("Llanowar Elves").counters
    g.as_opponent_priority()
    g.cast("Cast Lightning Bolt", g.perm("Llanowar Elves"))
    g.resolve()
    assert g.perm("Llanowar Elves") is None and not g.state.stack  # its target gone, the ability does nothing


def test_undercity_forge_on_a_warded_creature_is_countered_unless_paid():  # D-59
    g = Game(me=seat(), opp=seat(bf=["Tolarian Terror"]))
    _venture_from(g, "Secret Entrance")
    g.choose("Enter room: Forge")
    g.pick(g.opp_perm("Tolarian Terror"))
    g.resolve("Don't pay (unless)")
    assert not g.opp_perm("Tolarian Terror").counters and not g.state.stack


def test_undercity_room_ability_with_no_legal_target_is_removed():  # D-59, 603.3d
    g = Game(me=seat())
    _venture_from(g, "Secret Entrance")
    g.choose("Enter room: Forge")
    assert g.pending is None and not g.state.stack and g.me.dungeon_room == "Forge"


def test_undercity_trap_targets_a_player_as_it_goes_on_the_stack():  # D-59
    g = Game(me=seat())
    _venture_from(g, "Forge")
    g.choose("Enter room: Trap!")
    g.choose("Target: opponent")
    assert g.stack_names() == ["Undercity"] and g.state.stack[0]["targets"] == (("player", 1),)
    g.resolve()
    assert g.opp.life_total == 15


def test_undercity_is_completed_only_once_its_last_room_ability_left_the_stack():  # D-59, 704.5t
    g = Game(me=seat(library=["Llanowar Elves"] + ["Forest"] * 12))
    _venture_from(g, "Archives")
    assert g.stack_names() == ["Undercity"] and g.me.dungeon_room == "Throne of the Dead Three"
    g.resolve("Choose: Llanowar Elves")
    assert g.perm("Llanowar Elves").counters["+1/+1"] == 3 and g.me.dungeon_room is None


def test_the_throne_returns_every_revealed_card_but_the_creature_it_put_onto_the_battlefield():
    """Throne of the Dead Three: "Reveal the top ten cards of your library. Put a creature card from among them onto
    the battlefield with three +1/+1 counters on it. It gains hexproof until your next turn. Then shuffle." The nine
    other revealed cards stay in the library, the second Llanowar Elves among them (the library holds one shared card
    object per name, so only the one chosen copy may leave). D-93, fixed in the deviation batch (owner, 2026-12-28)."""
    g = Game(me=seat(library=["Llanowar Elves", "Llanowar Elves"] + ["Forest"] * 11))
    _venture_from(g, "Archives")
    g.resolve("Choose: Llanowar Elves")
    assert g.perm("Llanowar Elves").counters["+1/+1"] == 3
    assert sorted(g.lib_names()) == ["Forest"] * 11 + ["Llanowar Elves"], "the other Llanowar Elves goes back"


@XF("D-76")
def test_a_lone_block_on_a_menace_attacker_is_not_final():
    """D-76, an authorized simplification (REPORT.md). Declaring blockers is one action (509.1); a declaration that
    breaks a blocking restriction is illegal, so it is taken back and the defender declares again. The Undercity's
    Catacombs Skeleton has menace ("can't be blocked except by two or more creatures"). The opponent attacks with it and
    a Guttersnipe; my only creature, a Guttersnipe, alone on the Skeleton is not a legal declaration, so I can still
    have it block their Guttersnipe instead. The engine commits each blocker as it is picked, with no undo: the
    declaration ends there, and the lone block is dropped at combat damage, so my Guttersnipe blocks nothing. Fails by
    design."""
    g = Game(me=seat(bf=["Guttersnipe"]), opp=seat(bf=["Guttersnipe"]), active=1, phase=Phase.DECLARE_BLOCKERS)
    skeleton = create_token(g.state, SKELETON_TOKEN_CARD_DEF)  # the opponent's: they are the turn player
    skeleton.summoning_sick = False
    g.opp.attackers = [skeleton, g.opp_perm("Guttersnipe")]
    g.declare_blockers()
    g.do("Assign Blocker: Guttersnipe (slot 1)")
    g.pick(skeleton)
    assert g.pending == "declare_blockers", "D-76: an illegal declaration is not final"


def test_eldrazi_spawn_offered_during_an_open_payment():
    """Window 1 (an open payment, 601.2g/605.3a) allows every mana ability; the Spawn's sacrifice is one."""
    g = Game(me=seat(bf=["Forest", "Island", "Swamp"], hand=["Malevolent Rumble", "Chromatic Star"], library=["Plains"] * 5))
    g.cast("Cast Malevolent Rumble", taps=["Tap Forest", "Tap Island"])
    g.resolve("Decline (Malevolent Rumble)")
    g.do("Cast Chromatic Star")
    assert "Tap Eldrazi Spawn" in g.labels()
