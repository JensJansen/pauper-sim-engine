"""601.2 casting order (D-43): targets are chosen (601.2c) before the total cost is paid -- mana first (601.2g), then
any non-mana cost such as a sacrifice, life or a graveyard exile (601.2h) -- and the spell becomes cast only after
that (601.2i: "whenever you cast" triggers). No mana ability may be activated while the targets are being chosen.
An activated ability follows the same order (602.2b, D-47)."""
import pytest

from game.turn import Phase
from oracle.harness import Game, seat

XF = pytest.mark.deviation


def _choosing_targets_unpaid(g):
    """A target decision is open, nothing has been paid, and no mana ability is offered."""
    assert g.pending not in (None, "pay_cost"), g.pending
    assert not any(label.startswith(("Tap ", "Filter ", "Produce ")) for label in g.labels()), g.labels()
    assert not any(p.tapped for p in g.me.battlefield)
    assert not g.state.mana_pool or not any(g.state.mana_pool.values())


TARGETED = [
    ("Lightning Bolt", {"me": seat(bf=["Mountain"], hand=["Lightning Bolt"]), "opp": seat(bf=["Llanowar Elves"])}),
    ("Cast Down", {"me": seat(bf=["Swamp", "Swamp"], hand=["Cast Down"]), "opp": seat(bf=["Llanowar Elves"])}),
    ("Terminate", {"me": seat(bf=["Mountain", "Swamp"], hand=["Terminate"]), "opp": seat(bf=["Llanowar Elves"])}),
    ("Rancor", {"me": seat(bf=["Forest", "Llanowar Elves"], hand=["Rancor"])}),
    ("Deep Analysis", {"me": seat(bf=["Island"] * 4, hand=["Deep Analysis"], library=["Island"] * 4)}),
    ("Pulse of Murasa", {"me": seat(bf=["Forest"] * 3, hand=["Pulse of Murasa"], gy=["Llanowar Elves"])}),
    ("Ram Through", {"me": seat(bf=["Forest", "Forest", "Llanowar Elves"], hand=["Ram Through"]), "opp": seat(bf=["Fyndhorn Elves"])}),
    ("Ancestral Mask", {"me": seat(bf=["Forest"] * 3, hand=["Ancestral Mask"]), "opp": seat(bf=["Llanowar Elves"])}),
]


@pytest.mark.parametrize("name,setup", TARGETED, ids=[t[0] for t in TARGETED])
def test_target_is_chosen_before_the_mana_is_paid(name, setup):
    g = Game(**setup)
    g.do(f"Cast {name}")
    while not g.paying():          # one target, or two (Ram Through)
        _choosing_targets_unpaid(g)
        g.choose((g.targets() or [x for x in g.labels() if x.startswith("Target")])[0])
    assert g.pending == "pay_cost"
    g.pay()
    assert g.pending is None and [e["card_def"].name for e in g.state.stack] == [name]


def test_cast_trigger_fires_only_once_the_spell_is_paid_for():
    g = Game(me=seat(bf=["Mountain", "Guttersnipe"], hand=["Lightning Bolt"]))
    g.do("Cast Lightning Bolt")
    assert not g.state.trigger_queue
    g.choose("Target any: opponent")
    assert g.paying() and not g.state.trigger_queue
    g.pay()
    g.resolve()
    assert g.opp.life_total == 20 - 2 - 3


def test_fireblast_alt_cost_target_before_the_sacrifice():
    g = Game(me=seat(bf=["Mountain", "Mountain"], hand=["Fireblast"]))
    g.do("Cast Fireblast (free)")
    _choosing_targets_unpaid(g)
    assert len(g.perms("Mountain")) == 2
    g.choose("Target any: opponent")
    assert g.pending == "choose_permanent"   # now the two Mountains
    for m in g.perms("Mountain"):
        g.pick(m)
    g.resolve()
    assert g.opp.life_total == 16


def test_lava_dart_flashback_target_before_the_sacrifice():
    g = Game(me=seat(bf=["Mountain"], gy=["Lava Dart"]))
    g.do("Flashback Lava Dart")
    _choosing_targets_unpaid(g)
    g.choose("Target any: opponent")
    assert g.pending == "choose_permanent"
    g.pick(g.perm("Mountain"))
    g.resolve()
    assert g.opp.life_total == 19


def test_snuff_out_alt_cost_target_before_the_life_is_paid():
    g = Game(me=seat(bf=["Swamp"], hand=["Snuff Out"]), opp=seat(bf=["Llanowar Elves"]))
    g.do("Cast Snuff Out (free)")
    _choosing_targets_unpaid(g)
    assert g.me.life_total == 20
    g.pick(g.opp_perm("Llanowar Elves"))
    assert g.me.life_total == 16
    g.resolve()
    assert g.opp_perm("Llanowar Elves") is None


def test_deep_analysis_flashback_target_then_mana_then_life():
    g = Game(me=seat(bf=["Island", "Island"], gy=["Deep Analysis"], library=["Island"] * 4))
    g.do("Flashback Deep Analysis")
    _choosing_targets_unpaid(g)
    g.choose("Target: yourself")
    assert g.pending == "pay_cost" and g.me.life_total == 20
    g.pay()
    assert g.me.life_total == 17
    g.resolve()
    assert len(g.me.hand) == 2


def test_sleep_of_the_dead_escape_target_then_mana_then_exile():
    g = Game(me=seat(bf=["Island", "Mountain", "Mountain"], gy=["Sleep of the Dead", "Swamp", "Forest", "Plains"]),
             opp=seat(bf=["Guttersnipe"]))
    g.do("Escape Sleep of the Dead")
    _choosing_targets_unpaid(g)
    assert len(g.me.graveyard) == 3
    g.pick(g.opp_perm("Guttersnipe"))
    assert g.pending == "pay_cost" and len(g.me.graveyard) == 3
    g.pay()
    assert g.pending == "choose_graveyard_card"
    for c in list(g.me.graveyard):
        g.pick(c)
    g.resolve()
    assert g.opp_perm("Guttersnipe").tapped


def test_dread_return_flashback_can_target_only_what_was_already_in_the_graveyard():
    g = Game(me=seat(bf=["Llanowar Elves", "Fyndhorn Elves", "Wellwisher"], gy=["Dread Return", "Guttersnipe"]))
    g.do("Flashback Dread Return")
    _choosing_targets_unpaid(g)
    assert [c.name for c in g.targets()] == ["Guttersnipe"]


def test_crop_rotation_mana_before_the_sacrifice():
    """Mana (601.2g) is paid before the sacrifice (601.2h), so the only land can tap for {G} and then be sacrificed."""
    g = Game(me=seat(bf=["Forest"], hand=["Crop Rotation"], library=["Island"]))
    g.cast("Cast Crop Rotation")
    assert g.pending == "choose_permanent" and g.perm("Forest").tapped
    g.pick(g.perm("Forest"))
    g.resolve("Choose: Island")
    assert g.perm("Island") is not None and g.perm("Forest") is None


# --- activated abilities (D-47): 602.2b runs 601.2b-h, so an ability's targets come before any of its cost ---

ACTIVATED = [
    ("Activate Blood Fountain (return)", {"me": seat(bf=["Blood Fountain"] + ["Swamp"] * 4, gy=["Llanowar Elves"])}),
    ("Activate Barrels of Blasting Jelly (blast)",
     {"me": seat(bf=["Barrels of Blasting Jelly"] + ["Mountain"] * 5), "opp": seat(bf=["Llanowar Elves"])}),
    ("Activate Relic of Progenitus (exile)", {"me": seat(bf=["Relic of Progenitus"]), "opp": seat(gy=["Lightning Bolt"])}),
    ("Activate Nihil Spellbomb (sac)", {"me": seat(bf=["Nihil Spellbomb"]), "opp": seat(gy=["Lightning Bolt"])}),
    ("Activate Timberwatch Elf (pump)", {"me": seat(bf=["Timberwatch Elf"])}),
    ("Activate Quirion Ranger (untap)", {"me": seat(bf=["Quirion Ranger", "Forest"])}),
    ("Activate Makeshift Munitions (ping)", {"me": seat(bf=["Makeshift Munitions", "Mountain", "Llanowar Elves"])}),
]


@pytest.mark.parametrize("label,setup", ACTIVATED, ids=[a[0][len("Activate "):] for a in ACTIVATED])
def test_an_abilitys_target_is_chosen_before_any_of_its_cost(label, setup):
    g = Game(**setup)
    on_bf = len(g.me.battlefield)
    g.do(label)
    _choosing_targets_unpaid(g)
    assert len(g.me.battlefield) == on_bf  # nothing sacrificed or returned yet
    g.choose((g.targets() or [x for x in g.labels() if x.startswith("Target")])[0])
    while g.pending is not None:  # then the mana, then the non-mana cost
        if g.paying():
            g.pay()
        else:
            g.pick(g.targets()[0])
    assert g.stack_names()[0] == label[len("Activate "):label.index(" (")]


def test_makeshift_munitions_may_sacrifice_its_own_target_and_then_does_nothing():
    """The target is locked before the sacrifice, so the creature sacrificed may be the target (608.2b)."""
    g = Game(me=seat(bf=["Makeshift Munitions", "Mountain", "Llanowar Elves"]))
    g.do("Activate Makeshift Munitions (ping)")
    g.pick(g.perm("Llanowar Elves"))
    g.pay()
    assert g.pending == "choose_permanent"
    g.pick(g.perm("Llanowar Elves"))
    assert g.perm("Llanowar Elves") is None and g.stack_names() == ["Makeshift Munitions"]
    g.resolve()
    assert g.gy_names() == ["Llanowar Elves"] and g.opp.life_total == 20 and g.me.life_total == 20


def test_makeshift_munitions_holds_back_a_mana_source_that_is_the_only_fodder():
    """The sacrifice comes after the mana (601.2g-h): a Lotus Petal that is the only artifact or creature cannot also
    tap for the {1}, or the cost could not be finished."""
    assert not Game(me=seat(bf=["Makeshift Munitions", "Lotus Petal"])).can("Activate Makeshift Munitions (ping)")
    g = Game(me=seat(bf=["Makeshift Munitions", "Lotus Petal", "Mountain"]))
    g.do("Activate Makeshift Munitions (ping)")
    g.choose("Target any: opponent")
    assert g.paying() and not any(x.startswith("Tap Lotus Petal") for x in g.labels()), g.labels()
    g.pay()
    g.pick(g.perm("Lotus Petal"))
    g.resolve()
    assert g.opp.life_total == 19 and g.perm("Lotus Petal") is None


# --- a card cast from hand leaves it as it is cast (601.2a); a same-named card still in hand is another copy ---

def test_resolving_a_permanent_spell_leaves_a_second_copy_in_hand():  # D-53
    g = Game(me=seat(bf=["Mountain"] * 3, hand=["Guttersnipe", "Guttersnipe"]))
    g.cast("Cast Guttersnipe")
    g.resolve()
    assert g.hand_names() == ["Guttersnipe"] and len(g.perms("Guttersnipe")) == 1


def test_resolving_an_aura_leaves_a_second_copy_in_hand():  # D-53
    g = Game(me=seat(bf=["Forest", "Llanowar Elves"], hand=["Rancor", "Rancor"]))
    g.cast("Cast Rancor", g.perm("Llanowar Elves"))
    g.resolve()
    assert g.hand_names() == ["Rancor"] and len(g.perms("Rancor")) == 1


def test_countering_a_spell_leaves_a_second_copy_in_hand():  # D-54
    g = Game(me=seat(bf=["Mountain", "Island", "Island"], hand=["Lightning Bolt", "Lightning Bolt", "Counterspell"]))
    g.cast("Cast Lightning Bolt", "Target any: opponent", taps=["Tap Mountain"])
    g.cast("Cast Counterspell", g.state.stack[0])
    g.resolve()
    assert g.hand_names() == ["Lightning Bolt"] and sorted(g.gy_names()) == ["Counterspell", "Lightning Bolt"]
    assert g.opp.life_total == 20


def test_a_copy_of_a_spell_on_the_stack_may_be_put_back():  # D-55
    g = Game(me=seat(bf=["Mountain", "Island"], hand=["Lightning Bolt", "Lightning Bolt", "Brainstorm"],
                     library=["Plains"] * 6))
    g.cast("Cast Lightning Bolt", "Target any: opponent")
    g.cast("Cast Brainstorm")
    g.resolve()
    assert g.pending == "put_on_top" and "Choose: Lightning Bolt" in g.labels(), g.labels()


# ---------------------------------------------------------------- when a mana ability may be activated
@XF("D-75")
def test_a_mana_ability_may_be_activated_with_nothing_to_pay_whenever_its_controller_has_priority():
    """D-75, an authorized simplification (REPORT.md). 605.3a: a player may activate a mana ability whenever they have
    priority, with or without a cost to pay. In my own upkeep, holding priority with an empty stack, I may tap my
    Mountain for {R}. The engine allows floating mana with nothing to pay only in the active player's own main phase.
    Fails by design."""
    g = Game(me=seat(bf=["Mountain"]), phase=Phase.UPKEEP)
    assert g.can("Tap Mountain"), "D-75: a mana ability with nothing to pay, outside my main phase"
    g.do("Tap Mountain")
    assert g.me.mana_pool == {"R": 1}


@XF("D-77")
def test_a_payment_may_tap_a_source_for_a_colour_the_cost_cannot_use():
    """D-77, an authorized simplification (REPORT.md). 601.2g: while paying, the player may activate any mana ability,
    whether or not its mana can pay the cost; if the cost then cannot be paid, the cast is illegal and the game returns
    to the moment before it began. Paying Lightning Bolt's {R} with Jagged Barrens ("{T}: Add {B} or {R}") as my only
    source, I may tap it for {B}. The engine offers only the tap that keeps the payment finishable. Fails by design."""
    g = Game(me=seat(bf=["Jagged Barrens"], hand=["Lightning Bolt"]))
    g.do("Cast Lightning Bolt")
    g.choose("Target any: opponent")
    assert g.paying()
    assert g.can("Tap Jagged Barrens for B"), "D-77: a tap whose mana the cost cannot use"
