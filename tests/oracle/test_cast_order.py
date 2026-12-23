"""601.2 casting order (D-43): targets are chosen (601.2c) before the total cost is paid -- mana first (601.2g), then
any non-mana cost such as a sacrifice, life or a graveyard exile (601.2h) -- and the spell becomes cast only after
that (601.2i: "whenever you cast" triggers). No mana ability may be activated while the targets are being chosen."""
import pytest

from oracle.harness import Game, seat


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
