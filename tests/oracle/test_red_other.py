"""Red cards (the rest, after test_red.py's burn spells) against their oracle text. Same shape: castable / not castable /
result, tests marked deviation("D-xx") fail while the engine deviates (REPORT.md)."""
import pytest

from game.cards import is_artifact
from game.effects.stats import has_haste
from game.effects.tokens import TREASURE_TOKEN_CARD_DEF, create_token
from game.turn import Phase
from oracle.harness import Game, seat

XF = pytest.mark.deviation  # a deviation test: fails while the engine deviates (see conftest.py / REPORT.md)


# ---------------------------------------------------------------- Breath Weapon
# "Breath Weapon deals 2 damage to each non-Dragon creature."  Instant {2}{R}.
def test_breath_weapon_castable_and_not():
    assert Game(me=seat(bf=["Mountain", "Island", "Island"], hand=["Breath Weapon"])).can("Cast Breath Weapon")
    assert Game(me=seat(bf=["Mountain", "Island", "Island"], hand=["Breath Weapon"]), phase=Phase.END).can("Cast Breath Weapon")
    assert not Game(me=seat(bf=["Island", "Island", "Island"], hand=["Breath Weapon"])).can("Cast Breath Weapon")
    assert not Game(me=seat(bf=["Mountain", "Island"], hand=["Breath Weapon"])).can("Cast Breath Weapon")


def test_breath_weapon_both_sides_spares_dragons():
    g = Game(me=seat(bf=["Mountain", "Mountain", "Mountain", "Llanowar Elves", "Murmuring Mystic"], hand=["Breath Weapon"]),
             opp=seat(bf=["Guttersnipe", "Avenging Hunter"]))
    g.cast("Cast Breath Weapon")
    g.resolve()
    assert g.perm("Llanowar Elves") is None and g.opp_perm("Guttersnipe") is None
    assert g.perm("Murmuring Mystic").damage_marked == 2 and g.opp_perm("Avenging Hunter").damage_marked == 0
    assert g.me.life_total == 20 and g.opp.life_total == 20


def test_breath_weapon_spares_changeling_rooftop_percher():
    g = Game(me=seat(bf=["Mountain", "Mountain", "Mountain"], hand=["Breath Weapon"]), opp=seat(bf=["Rooftop Percher"]))
    g.cast("Cast Breath Weapon")
    g.resolve()
    assert g.opp_perm("Rooftop Percher").damage_marked == 0


# ---------------------------------------------------------------- End the Festivities
# "End the Festivities deals 1 damage to each opponent and each creature and planeswalker they control."  Sorcery {R}.
def test_end_the_festivities_castable_and_not():
    assert Game(me=seat(bf=["Mountain"], hand=["End the Festivities"])).can("Cast End the Festivities")
    assert not Game(me=seat(bf=["Mountain"], hand=["End the Festivities"]), phase=Phase.END).can("Cast End the Festivities")
    assert not Game(me=seat(bf=["Swamp"], hand=["End the Festivities"])).can("Cast End the Festivities")


def test_end_the_festivities_opponent_and_their_creatures_only():
    g = Game(me=seat(bf=["Mountain", "Llanowar Elves"], hand=["End the Festivities"]),
             opp=seat(bf=["Fyndhorn Elves", "Guttersnipe"]))
    g.cast("Cast End the Festivities")
    g.resolve()
    assert g.opp.life_total == 19 and g.me.life_total == 20
    assert g.opp_perm("Fyndhorn Elves") is None and g.opp_perm("Guttersnipe").damage_marked == 1
    assert g.perm("Llanowar Elves").damage_marked == 0


# ---------------------------------------------------------------- Faithless Looting
# "Draw two cards, then discard two cards. / Flashback {2}{R}"  Sorcery {R}.
def test_faithless_looting_castable_and_not():
    assert Game(me=seat(bf=["Mountain"], hand=["Faithless Looting"])).can("Cast Faithless Looting")
    assert not Game(me=seat(bf=["Mountain"], hand=["Faithless Looting"]), phase=Phase.END).can("Cast Faithless Looting")
    assert not Game(me=seat(bf=["Island"], hand=["Faithless Looting"])).can("Cast Faithless Looting")
    assert Game(me=seat(bf=["Mountain", "Island", "Island"], gy=["Faithless Looting"])).can("Flashback Faithless Looting")
    assert not Game(me=seat(bf=["Mountain", "Island"], gy=["Faithless Looting"])).can("Flashback Faithless Looting")
    assert not Game(me=seat(bf=["Island"] * 3, gy=["Faithless Looting"])).can("Flashback Faithless Looting")
    assert not Game(me=seat(bf=["Mountain", "Island", "Island"], gy=["Faithless Looting"]), phase=Phase.END).can("Flashback Faithless Looting")


def test_faithless_looting_draw_two_discard_two():
    g = Game(me=seat(bf=["Mountain"], hand=["Faithless Looting", "Island"], library=["Swamp", "Forest", "Plains"]))
    g.cast("Cast Faithless Looting")
    g.resolve("Choose: Island", "Choose: Swamp")
    assert sorted(g.hand_names()) == ["Forest"]
    assert sorted(g.gy_names()) == ["Faithless Looting", "Island", "Swamp"] and g.lib_names() == ["Plains"]


def test_faithless_looting_flashback_then_exiled():
    g = Game(me=seat(bf=["Mountain", "Island", "Island"], gy=["Faithless Looting"], library=["Swamp", "Forest"]))
    g.cast("Flashback Faithless Looting")
    g.resolve("Choose: Swamp", "Choose: Forest")
    assert "Faithless Looting" in g.exile_names() and "Faithless Looting" not in g.gy_names()
    assert g.hand_names() == []


def test_faithless_looting_flashback_countered_is_exiled():
    """702.34a: exiled whenever it leaves the stack -- countered too."""
    g = Game(me=seat(bf=["Island", "Island"], hand=["Counterspell"]),
             opp=seat(bf=["Mountain", "Mountain", "Mountain"], gy=["Faithless Looting"]), active=1)
    g.cast("Flashback Faithless Looting")
    g.pass_()
    g.cast("Cast Counterspell", g.state.stack[0])
    g.resolve()
    assert g.exile_names(1) == ["Faithless Looting"] and "Faithless Looting" not in g.gy_names(1)


# ---------------------------------------------------------------- Grab the Prize
# "As an additional cost to cast this spell, discard a card. / Draw two cards. If the discarded card wasn't a land card,
#  Grab the Prize deals 2 damage to each opponent."  Sorcery {1}{R}.
def test_grab_the_prize_needs_a_card_to_discard():
    assert Game(me=seat(bf=["Mountain", "Island"], hand=["Grab the Prize", "Island"])).can("Cast Grab the Prize")
    assert not Game(me=seat(bf=["Mountain", "Island"], hand=["Grab the Prize"])).can("Cast Grab the Prize")
    assert not Game(me=seat(bf=["Mountain"], hand=["Grab the Prize", "Island"])).can("Cast Grab the Prize")
    assert not Game(me=seat(bf=["Mountain", "Island"], hand=["Grab the Prize", "Island"]), phase=Phase.END).can("Cast Grab the Prize")


def _grab(discard):
    g = Game(me=seat(bf=["Mountain", "Island"], hand=["Grab the Prize", discard], library=["Swamp", "Forest"]))
    g.cast("Cast Grab the Prize")
    g.resolve(f"Choose: {discard}")  # the discard is chosen while casting (D-11): cast() leaves it open, resolve() answers it
    return g


def test_grab_the_prize_nonland_discard_draws_two_and_deals_two():
    g = _grab("Lightning Bolt")
    assert sorted(g.hand_names()) == ["Forest", "Swamp"] and g.opp.life_total == 18
    assert sorted(g.gy_names()) == ["Grab the Prize", "Lightning Bolt"]


def test_grab_the_prize_land_discard_no_damage():
    g = _grab("Island")
    assert sorted(g.hand_names()) == ["Forest", "Swamp"] and g.opp.life_total == 20


def test_grab_the_prize_discard_is_paid_while_casting():
    """601.2h: the additional cost is paid as the spell is cast -- the card is in the graveyard while Grab the Prize is
    still on the stack (so a countered Grab the Prize has still cost the card)."""
    g = Game(me=seat(bf=["Mountain", "Island"], hand=["Grab the Prize", "Lightning Bolt"]))
    g.do("Cast Grab the Prize")
    for _ in range(6):
        if g.paying():
            g.pay()
        elif g.pending == "discard":
            g.do("Choose: Lightning Bolt")
    assert g.stack_names() == ["Grab the Prize"] and "Lightning Bolt" in g.gy_names() and g.hand_names() == []


def test_grab_the_prize_countered_still_cost_the_discard():
    g = Game(me=seat(bf=["Mountain", "Island"], hand=["Grab the Prize", "Lightning Bolt"]),
             opp=seat(bf=["Island", "Island"], hand=["Counterspell"]))
    g.do("Cast Grab the Prize")
    for _ in range(6):
        if g.paying():
            g.pay()
        elif g.pending == "discard":
            g.do("Choose: Lightning Bolt")
    g.as_opponent_priority()
    g.cast("Cast Counterspell", g.state.stack[0])
    g.resolve()
    assert "Lightning Bolt" in g.gy_names() and "Grab the Prize" in g.gy_names()


# ---------------------------------------------------------------- Highway Robbery
# "You may discard a card or sacrifice a land. If you do, draw two cards. / Plot {1}{R}"  Sorcery {1}{R}.
def test_grab_the_prize_with_one_other_card_may_be_paid_with_a_treasure():  # D-61
    """While it is cast, its discard needs one other card in hand; a Treasure (gone as it taps) isn't held back for it."""
    g = Game(me=seat(bf=["Mountain"], hand=["Grab the Prize", "Lightning Bolt"], library=["Swamp", "Forest"]))
    create_token(g.state, TREASURE_TOKEN_CARD_DEF)
    g._start_round()
    g.cast("Cast Grab the Prize")
    g.resolve("Choose: Lightning Bolt")
    assert g.perm("Treasure") is None and sorted(g.hand_names()) == ["Forest", "Swamp"] and g.opp.life_total == 18


def test_highway_robbery_castable_even_with_nothing_to_discard():
    assert Game(me=seat(bf=["Mountain", "Island"], hand=["Highway Robbery"])).can("Cast Highway Robbery")
    assert not Game(me=seat(bf=["Mountain"], hand=["Highway Robbery"])).can("Cast Highway Robbery")
    assert not Game(me=seat(bf=["Mountain", "Island"], hand=["Highway Robbery"]), phase=Phase.END).can("Cast Highway Robbery")


def test_highway_robbery_discard_draws_two():
    g = Game(me=seat(bf=["Mountain", "Island"], hand=["Highway Robbery", "Lightning Bolt"], library=["Swamp", "Forest"]))
    g.cast("Cast Highway Robbery")
    g.resolve("Choose: Lightning Bolt")
    assert sorted(g.hand_names()) == ["Forest", "Swamp"] and "Lightning Bolt" in g.gy_names()


def test_highway_robbery_sacrifice_land_draws_two():
    g = Game(me=seat(bf=["Mountain", "Island", "Forest"], hand=["Highway Robbery"], library=["Swamp", "Plains"]))
    g.cast("Cast Highway Robbery", taps=["Tap Mountain", "Tap Island"])
    g.resolve("Sacrifice a permanent (discard or sacrifice)", g.perm("Forest"))
    assert g.perm("Forest") is None and "Forest" in g.gy_names() and sorted(g.hand_names()) == ["Plains", "Swamp"]


def test_highway_robbery_decline_draws_nothing():
    g = Game(me=seat(bf=["Mountain", "Island"], hand=["Highway Robbery", "Lightning Bolt"], library=["Swamp", "Forest"]))
    g.cast("Cast Highway Robbery")
    g.resolve("Decline (discard or sacrifice)")
    assert g.hand_names() == ["Lightning Bolt"]


def test_highway_robbery_plot_then_free_cast_on_a_later_turn_only():
    g = Game(me=seat(bf=["Mountain", "Island"], hand=["Highway Robbery"], library=["Swamp", "Forest", "Plains"]))
    assert g.can("Plot Highway Robbery")
    g.cast("Plot Highway Robbery")
    assert "Highway Robbery" in g.exile_names() and g.stack_names() == []  # plotting is a special action, no stack
    assert not g.can("Cast Highway Robbery (plotted)")  # not the turn it was plotted
    g.state.turn_number += 2
    for p in g.me.battlefield:
        p.tapped = True
    g.set_phase(Phase.MAIN1)
    assert g.can("Cast Highway Robbery (plotted)")  # no mana needed
    g.set_phase(Phase.END)
    assert not g.can("Cast Highway Robbery (plotted)")  # only as a sorcery


def test_highway_robbery_plot_only_as_a_sorcery():
    assert not Game(me=seat(bf=["Mountain", "Island"], hand=["Highway Robbery"]), phase=Phase.END).can("Plot Highway Robbery")


# ---------------------------------------------------------------- Reckless Impulse
# "Exile the top two cards of your library. Until the end of your next turn, you may play those cards."  Sorcery {1}{R}.
def test_reckless_impulse_castable_and_not():
    assert Game(me=seat(bf=["Mountain", "Island"], hand=["Reckless Impulse"])).can("Cast Reckless Impulse")
    assert not Game(me=seat(bf=["Mountain"], hand=["Reckless Impulse"])).can("Cast Reckless Impulse")
    assert not Game(me=seat(bf=["Mountain", "Island"], hand=["Reckless Impulse"]), phase=Phase.END).can("Cast Reckless Impulse")


def test_reckless_impulse_exiles_two_playable_through_next_turn():
    g = Game(me=seat(bf=["Mountain", "Mountain"], hand=["Reckless Impulse"], library=["Lightning Bolt", "Forest", "Plains"]))
    g.cast("Cast Reckless Impulse")
    g.resolve()
    assert g.lib_names() == ["Plains"]
    assert g.can("Play from exile: Forest") and not g.can("Play from exile: Lightning Bolt")  # no mana left
    g.state.turn_number += 2  # my next turn
    for p in g.me.battlefield:
        p.tapped = False
    g.set_phase(Phase.MAIN1)
    assert g.can("Play from exile: Lightning Bolt") and g.can("Play from exile: Forest")
    g.state.turn_number += 2  # the turn after: expired
    g.set_phase(Phase.MAIN1)
    assert not g.can("Play from exile: Lightning Bolt")


def test_reckless_impulse_cards_stay_in_exile_once_their_window_ends():  # D-60
    """"Until the end of your next turn" limits the playing, not the exile: the cards stay face up in exile (406.3)."""
    g = Game(me=seat(bf=["Mountain", "Mountain"], hand=["Reckless Impulse"], library=["Lightning Bolt", "Forest", "Plains"]))
    g.cast("Cast Reckless Impulse")
    g.resolve()
    g.state.turn_number += 4  # past my next turn
    g.start_turn(0)  # its untap step ends the permission
    assert g.state.impulse == [] and sorted(c.name for c, _tag in g.me.exile) == ["Forest", "Lightning Bolt"]


# ---------------------------------------------------------------- Cleansing Wildfire
# "Destroy target land. Its controller may search their library for a basic land card, put it onto the battlefield
#  tapped, then shuffle. / Draw a card."  Sorcery {1}{R}.
def test_cleansing_wildfire_castable_needs_a_land_target():
    assert Game(me=seat(bf=["Mountain", "Island"], hand=["Cleansing Wildfire"])).can("Cast Cleansing Wildfire")  # own land
    assert not Game(me=seat(bf=["Mountain"], hand=["Cleansing Wildfire"])).can("Cast Cleansing Wildfire")
    assert not Game(me=seat(bf=["Mountain", "Island"], hand=["Cleansing Wildfire"]), phase=Phase.END).can("Cast Cleansing Wildfire")


def test_cleansing_wildfire_opponent_land_they_fetch_basic_tapped_i_draw():
    g = Game(me=seat(bf=["Mountain", "Island"], hand=["Cleansing Wildfire"], library=["Swamp"]),
             opp=seat(bf=["Ice Tunnel"], library=["Forest", "Plains"]))
    g.cast("Cast Cleansing Wildfire", g.opp_perm("Ice Tunnel"))
    g.resolve()
    assert g.state.active_idx == 1  # the land's controller searches
    g.resolve("Choose: Forest")
    assert g.opp_perm("Ice Tunnel") is None and "Ice Tunnel" in g.gy_names(1)
    assert g.opp_perm("Forest") is not None and g.opp_perm("Forest").tapped
    assert g.hand_names() == ["Swamp"]


def test_cleansing_wildfire_indestructible_land_survives_search_and_draw_still_happen():
    g = Game(me=seat(bf=["Mountain", "Island"], hand=["Cleansing Wildfire"], library=["Swamp"]),
             opp=seat(bf=["Drossforge Bridge"], library=["Forest"]))
    g.cast("Cast Cleansing Wildfire", g.opp_perm("Drossforge Bridge"))
    g.resolve("Choose: Forest")
    assert g.opp_perm("Drossforge Bridge") is not None and g.opp_perm("Forest").tapped and g.hand_names() == ["Swamp"]


def test_cleansing_wildfire_search_may_be_declined():
    g = Game(me=seat(bf=["Mountain", "Island"], hand=["Cleansing Wildfire"], library=["Swamp"]),
             opp=seat(bf=["Ice Tunnel"], library=["Forest"]))
    g.cast("Cast Cleansing Wildfire", g.opp_perm("Ice Tunnel"))
    g.resolve("Decline (search)")
    assert g.opp.battlefield == [] and g.hand_names() == ["Swamp"]


def _wildfire_at_the_search():
    g = Game(me=seat(bf=["Mountain", "Island"], hand=["Cleansing Wildfire"], library=["Swamp"]),
             opp=seat(bf=["Ice Tunnel"], library=["Forest", "Plains", "Island"]))
    g.cast("Cast Cleansing Wildfire", g.opp_perm("Ice Tunnel"))
    g.resolve()
    assert g.pending == "search_fetch" and g.state.active_idx == 1
    return g


def test_cleansing_wildfire_a_declined_search_does_not_shuffle():  # D-68
    """"May search ..., then shuffle": the player who doesn't search doesn't shuffle. The caster still draws. The engine
    used to shuffle on a decline."""
    g = _wildfire_at_the_search()
    shuffles = g.spy_shuffles()
    g.resolve("Decline (search)")
    assert shuffles == [] and g.lib_names(1) == ["Forest", "Plains", "Island"] and g.hand_names() == ["Swamp"]


def test_cleansing_wildfire_search_may_find_nothing():  # D-64
    """701.23b: a search for "a basic land card" may find nothing with one there; it is still a search, so it shuffles."""
    g = _wildfire_at_the_search()
    assert "Find nothing (search)" in g.labels()
    shuffles = g.spy_shuffles()
    g.resolve("Find nothing (search)")
    assert shuffles == [3] and g.opp.battlefield == [] and g.hand_names() == ["Swamp"]


def test_cleansing_wildfire_is_on_the_stack_through_the_search():  # D-65
    """608.2n: a sorcery goes to its owner's graveyard as the final part of its resolution, after every choice in it --
    here the land's controller's search. The engine used to put it there first."""
    g = _wildfire_at_the_search()
    assert g.stack_names() == ["Cleansing Wildfire"] and g.gy_names() == []
    g.resolve("Choose: Forest")
    assert g.stack_names() == [] and g.gy_names() == ["Cleansing Wildfire"]


# ---------------------------------------------------------------- Rally at the Hornburg
# "Create two 1/1 white Human Soldier creature tokens. Humans you control gain haste until end of turn."  Sorcery {1}{R}.
def test_rally_castable_and_not():
    assert Game(me=seat(bf=["Mountain", "Island"], hand=["Rally at the Hornburg"])).can("Cast Rally at the Hornburg")
    assert not Game(me=seat(bf=["Mountain"], hand=["Rally at the Hornburg"])).can("Cast Rally at the Hornburg")
    assert not Game(me=seat(bf=["Mountain", "Island"], hand=["Rally at the Hornburg"]), phase=Phase.END).can("Cast Rally at the Hornburg")


def test_rally_two_hasty_human_soldiers_and_haste_for_my_humans():
    g = Game(me=seat(bf=["Mountain", "Island", ("Burning-Tree Emissary", {"sick": True}), ("Llanowar Elves", {"sick": True})],
                     hand=["Rally at the Hornburg"]),
             opp=seat(bf=[("Burning-Tree Emissary", {"sick": True})]))
    g.cast("Cast Rally at the Hornburg")
    g.resolve()
    soldiers = g.perms("Human Soldier")
    assert len(soldiers) == 2 and all(g.power(s) == 1 and g.toughness(s) == 1 for s in soldiers)
    assert all(has_haste(g.state, s) for s in soldiers)
    assert has_haste(g.state, g.perm("Burning-Tree Emissary"))  # a Human
    assert not has_haste(g.state, g.perm("Llanowar Elves"))
    assert not has_haste(g.state, g.opp_perm("Burning-Tree Emissary"))  # only Humans *you* control


def test_rally_voldaren_epicure_is_not_a_human():
    g = Game(me=seat(bf=["Mountain", "Island", ("Voldaren Epicure", {"sick": True})], hand=["Rally at the Hornburg"]))
    g.cast("Cast Rally at the Hornburg")
    g.resolve()
    assert not has_haste(g.state, g.perm("Voldaren Epicure"))


def test_rally_murmuring_mystic_is_a_human():
    g = Game(me=seat(bf=["Mountain", "Island", ("Murmuring Mystic", {"sick": True})], hand=["Rally at the Hornburg"]))
    g.cast("Cast Rally at the Hornburg")
    g.resolve()
    assert has_haste(g.state, g.perm("Murmuring Mystic"))


# ---------------------------------------------------------------- Burning-Tree Emissary
# "When this creature enters, add {R}{G}."  {R/G}{R/G} 2/2 -- AUTHORIZED: cost {R}{R}, adds {R}{R}.
def test_burning_tree_emissary_castable_and_not():
    assert Game(me=seat(bf=["Mountain", "Mountain"], hand=["Burning-Tree Emissary"])).can("Cast Burning-Tree Emissary")
    assert not Game(me=seat(bf=["Mountain"], hand=["Burning-Tree Emissary"])).can("Cast Burning-Tree Emissary")
    assert not Game(me=seat(bf=["Mountain", "Mountain"], hand=["Burning-Tree Emissary"]), phase=Phase.END).can("Cast Burning-Tree Emissary")


def test_burning_tree_emissary_etb_adds_two_mana_authorized_RR():
    g = Game(me=seat(bf=["Mountain", "Mountain"], hand=["Burning-Tree Emissary", "Lightning Bolt"]))
    g.cast("Cast Burning-Tree Emissary")
    g.resolve()
    assert g.perm("Burning-Tree Emissary") is not None
    assert g.me.mana_pool == {"R": 2}  # AUTHORIZED SIMPLIFICATION (D-71; red_cards.py, 2026-08-02): {R}{R} not {R}{G}
    assert g.can("Cast Lightning Bolt")


# ---------------------------------------------------------------- Goblin Bushwhacker
# "Kicker {R} / When this creature enters, if it was kicked, creatures you control get +1/+0 and gain haste until end of
#  turn."  {R} 1/1.
def test_goblin_bushwhacker_modes():
    """One "Cast" row, then the cast-mode buttons: Mode 1 = unkicked {R}, Mode 2 = kicked {R}{R}."""
    g = Game(me=seat(bf=["Mountain"], hand=["Goblin Bushwhacker"]))
    assert g.can("Cast Goblin Bushwhacker")
    g.do("Cast Goblin Bushwhacker")
    assert "Mode 1" in g.labels() and "Mode 2" not in g.labels()  # can't afford the kicker
    g2 = Game(me=seat(bf=["Mountain", "Mountain"], hand=["Goblin Bushwhacker"]))
    g2.do("Cast Goblin Bushwhacker")
    assert {"Mode 1", "Mode 2"} <= set(g2.labels())
    assert not Game(me=seat(bf=["Island"], hand=["Goblin Bushwhacker"])).can("Cast Goblin Bushwhacker")
    assert not Game(me=seat(bf=["Mountain", "Mountain"], hand=["Goblin Bushwhacker"]), phase=Phase.END).can("Cast Goblin Bushwhacker")


def test_goblin_bushwhacker_kicked_pumps_and_hastes_my_team():
    g = Game(me=seat(bf=["Mountain", "Mountain", ("Llanowar Elves", {"sick": True})], hand=["Goblin Bushwhacker"]),
             opp=seat(bf=["Fyndhorn Elves"]))
    g.cast("Cast Goblin Bushwhacker", "Mode 2")
    g.resolve()
    elf, bw = g.perm("Llanowar Elves"), g.perm("Goblin Bushwhacker")
    assert g.power(elf) == 2 and g.power(bw) == 2 and has_haste(g.state, elf) and has_haste(g.state, bw)
    assert g.power(g.opp_perm("Fyndhorn Elves")) == 1
    assert all(p.tapped for p in g.perms("Mountain"))


def test_goblin_bushwhacker_unkicked_does_nothing():
    g = Game(me=seat(bf=["Mountain", "Mountain", ("Llanowar Elves", {"sick": True})], hand=["Goblin Bushwhacker"]))
    g.cast("Cast Goblin Bushwhacker", "Mode 1")
    g.resolve()
    assert g.power(g.perm("Llanowar Elves")) == 1 and not has_haste(g.state, g.perm("Llanowar Elves"))
    assert sum(p.tapped for p in g.perms("Mountain")) == 1


# ---------------------------------------------------------------- Goblin Tomb Raider
# "As long as you control an artifact, this creature gets +1/+0 and has haste."  {R} 1/2.
def test_goblin_tomb_raider_static():
    g = Game(me=seat(bf=[("Goblin Tomb Raider", {"sick": True})]), opp=seat(bf=["Great Furnace"]))
    r = g.perm("Goblin Tomb Raider")
    assert g.power(r) == 1 and not has_haste(g.state, r)  # the opponent's artifact doesn't count
    g2 = Game(me=seat(bf=[("Goblin Tomb Raider", {"sick": True}), "Great Furnace"]))
    r2 = g2.perm("Goblin Tomb Raider")
    assert g2.power(r2) == 2 and g2.toughness(r2) == 2 and has_haste(g2.state, r2)


def test_goblin_tomb_raider_castable_and_not():
    assert Game(me=seat(bf=["Mountain"], hand=["Goblin Tomb Raider"])).can("Cast Goblin Tomb Raider")
    assert not Game(me=seat(bf=["Island"], hand=["Goblin Tomb Raider"])).can("Cast Goblin Tomb Raider")


# ---------------------------------------------------------------- Guttersnipe
# "Whenever you cast an instant or sorcery spell, this creature deals 2 damage to each opponent."  {2}{R} 2/2.
def test_guttersnipe_castable_and_not():
    assert Game(me=seat(bf=["Mountain", "Island", "Island"], hand=["Guttersnipe"])).can("Cast Guttersnipe")
    assert not Game(me=seat(bf=["Mountain", "Island"], hand=["Guttersnipe"])).can("Cast Guttersnipe")


def test_guttersnipe_triggers_on_my_instant():
    g = Game(me=seat(bf=["Guttersnipe", "Mountain"], hand=["Lightning Bolt"]))
    g.cast("Cast Lightning Bolt", "Target any: opponent")
    g.resolve()
    assert g.opp.life_total == 20 - 2 - 3


def test_guttersnipe_trigger_resolves_before_the_spell():
    g = Game(me=seat(bf=["Guttersnipe", "Mountain"], hand=["Lightning Bolt"]))
    g.cast("Cast Lightning Bolt", "Target any: opponent")
    g.pass_()
    g.pass_()  # both passed -> the top object resolves: the trigger, above the Bolt
    assert g.opp.life_total == 18 and g.stack_names() == ["Lightning Bolt"]


def test_guttersnipe_ignores_creature_spells_and_opponent_spells():
    g = Game(me=seat(bf=["Guttersnipe", "Mountain"], hand=["Voldaren Epicure"]))
    g.cast("Cast Voldaren Epicure")
    g.resolve()
    assert g.opp.life_total == 19  # just the Epicure's own 1
    g2 = Game(me=seat(bf=["Guttersnipe"]), opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]), active=1)
    g2.cast("Cast Lightning Bolt", "Target any: yourself")
    g2.resolve()
    assert g2.me.life_total == 20 and g2.opp.life_total == 17


def test_guttersnipe_with_lifelink_counter_gains_life():
    """Damage from a source with lifelink gains its controller that much life (702.15b), whatever kind of damage."""
    g = Game(me=seat(bf=[("Guttersnipe", {"counters": {"lifelink": 1}}), "Mountain"], hand=["Lightning Bolt"]))
    g.cast("Cast Lightning Bolt", "Target any: opponent")
    g.resolve()
    assert g.opp.life_total == 15 and g.me.life_total == 22


# ---------------------------------------------------------------- Krark-Clan Shaman
# "Sacrifice an artifact: This creature deals 1 damage to each creature without flying."  {R} 1/1.
def test_krark_clan_shaman_activation_needs_an_artifact_to_sacrifice():
    assert Game(me=seat(bf=["Krark-Clan Shaman", "Chromatic Star"])).can("Activate Krark-Clan Shaman (sweep)")
    assert not Game(me=seat(bf=["Krark-Clan Shaman"]), opp=seat(bf=["Chromatic Star"])).can("Activate Krark-Clan Shaman (sweep)")
    # no tap symbol: summoning sickness doesn't matter; instant speed
    assert Game(me=seat(bf=[("Krark-Clan Shaman", {"sick": True}), "Great Furnace"]), phase=Phase.END).can("Activate Krark-Clan Shaman (sweep)")


def test_krark_clan_shaman_sweeps_non_flyers_both_sides():
    g = Game(me=seat(bf=["Krark-Clan Shaman", "Great Furnace", "Murmuring Mystic"]),
             opp=seat(bf=["Llanowar Elves", "Kitchen Imp"]))
    g.activate("Activate Krark-Clan Shaman (sweep)", g.perm("Great Furnace"))
    assert g.perm("Great Furnace") is None and "Great Furnace" in g.gy_names()  # sacrificed as the cost
    g.resolve()
    assert g.perm("Krark-Clan Shaman") is None and g.opp_perm("Llanowar Elves") is None
    assert g.opp_perm("Kitchen Imp").damage_marked == 0 and g.perm("Murmuring Mystic").damage_marked == 1


def test_krark_clan_shaman_with_deathtouch_and_lifelink():
    """Toxin Analysis gives it deathtouch and lifelink: any damage from it is lethal (702.2b) and its controller gains
    life equal to all the damage it deals (702.15b)."""
    g = Game(me=seat(bf=["Krark-Clan Shaman", "Great Furnace", "Swamp"], hand=["Toxin Analysis"]),
             opp=seat(bf=["Murmuring Mystic", "Guttersnipe"]))
    g.cast("Cast Toxin Analysis", g.perm("Krark-Clan Shaman"), taps=["Tap Swamp"])
    g.resolve()
    g.activate("Activate Krark-Clan Shaman (sweep)", g.perm("Great Furnace"))
    g.resolve()
    assert g.opp_perm("Murmuring Mystic") is None and g.opp_perm("Guttersnipe") is None
    assert g.me.life_total == 23  # 1 to Mystic, 1 to Guttersnipe, 1 to itself


# ---------------------------------------------------------------- Makeshift Munitions
# "{1}, Sacrifice an artifact or creature: This enchantment deals 1 damage to any target."  Enchantment {1}{R}.
def test_makeshift_munitions_cast_and_activate_availability():
    assert Game(me=seat(bf=["Mountain", "Island"], hand=["Makeshift Munitions"])).can("Cast Makeshift Munitions")
    assert not Game(me=seat(bf=["Mountain", "Island"], hand=["Makeshift Munitions"]), phase=Phase.END).can("Cast Makeshift Munitions")
    assert Game(me=seat(bf=["Makeshift Munitions", "Island", "Llanowar Elves"]), phase=Phase.END).can("Activate Makeshift Munitions (ping)")
    assert not Game(me=seat(bf=["Makeshift Munitions", "Island"])).can("Activate Makeshift Munitions (ping)")  # no fodder
    assert not Game(me=seat(bf=["Makeshift Munitions", "Murmuring Mystic"])).can("Activate Makeshift Munitions (ping)")  # no {1}


def test_makeshift_munitions_the_1_may_come_from_the_creature_sacrificed():
    # 602.2b/601.2g: the target first, then mana abilities, then the costs are paid, so Llanowar Elves can tap for {G},
    # then be the creature sacrificed.
    g = Game(me=seat(bf=["Makeshift Munitions", "Llanowar Elves"]))
    assert g.can("Activate Makeshift Munitions (ping)")
    g.activate("Activate Makeshift Munitions (ping)", "Target any: opponent", g.perm("Llanowar Elves"))
    g.resolve()
    assert g.opp.life_total == 19 and "Llanowar Elves" in g.gy_names()


def test_makeshift_munitions_pings_any_target():
    g = Game(me=seat(bf=["Makeshift Munitions", "Island", "Chromatic Star"]), opp=seat(bf=["Llanowar Elves"]))
    g.activate("Activate Makeshift Munitions (ping)", g.opp_perm("Llanowar Elves"), g.perm("Chromatic Star"))
    g.resolve()
    assert g.opp_perm("Llanowar Elves") is None and g.perm("Chromatic Star") is None
    assert g.perm("Makeshift Munitions") is not None


# ---------------------------------------------------------------- Melded Moxite
# "When this artifact enters, you may discard a card. If you do, draw two cards. / {3}, Sacrifice this artifact: Create a
#  tapped 2/2 colorless Robot artifact creature token."  Artifact {1}{R}.
def test_melded_moxite_etb_discard_draw_two():
    g = Game(me=seat(bf=["Mountain", "Island"], hand=["Melded Moxite", "Island"], library=["Swamp", "Forest"]))
    assert g.can("Cast Melded Moxite")
    g.cast("Cast Melded Moxite")
    g.resolve("Choose: Island")
    assert sorted(g.hand_names()) == ["Forest", "Swamp"] and "Island" in g.gy_names()


def test_melded_moxite_etb_may_decline():
    g = Game(me=seat(bf=["Mountain", "Island"], hand=["Melded Moxite", "Island"], library=["Swamp", "Forest"]))
    g.cast("Cast Melded Moxite")
    g.resolve("Decline (discard)")
    assert g.hand_names() == ["Island"]


def test_melded_moxite_sac_makes_tapped_robot():
    g = Game(me=seat(bf=["Melded Moxite", "Island", "Island", "Island"]))
    assert g.can("Activate Melded Moxite (sac)")
    g.activate("Activate Melded Moxite (sac)")
    assert g.perm("Melded Moxite") is None and "Melded Moxite" in g.gy_names()
    g.resolve()
    robot = g.perm("Robot")
    assert robot is not None and robot.tapped and g.power(robot) == 2 and g.toughness(robot) == 2
    assert not Game(me=seat(bf=["Melded Moxite", "Island", "Island"])).can("Activate Melded Moxite (sac)")


def test_melded_moxite_robot_is_an_artifact_creature():
    g = Game(me=seat(bf=["Melded Moxite", "Island", "Island", "Island"]))
    g.activate("Activate Melded Moxite (sac)")
    g.resolve()
    assert is_artifact(g.perm("Robot").card_def)


# ---------------------------------------------------------------- Experimental Synthesizer
# "When this artifact enters or leaves the battlefield, exile the top card of your library. Until end of turn, you may
#  play that card. / {2}{R}, Sacrifice this artifact: Create a 2/2 white Samurai creature token with vigilance. Activate
#  only as a sorcery."  Artifact {R}.
def test_experimental_synthesizer_etb_impulse_until_end_of_turn():
    g = Game(me=seat(bf=["Mountain"], hand=["Experimental Synthesizer"], library=["Forest", "Plains"]))
    assert g.can("Cast Experimental Synthesizer")
    g.cast("Cast Experimental Synthesizer")
    g.resolve()
    assert g.lib_names() == ["Plains"] and g.can("Play from exile: Forest")
    g.state.turn_number += 2
    g.set_phase(Phase.MAIN1)
    assert not g.can("Play from exile: Forest")


def test_experimental_synthesizer_sac_sorcery_speed_samurai_and_ltb_impulse():
    g = Game(me=seat(bf=["Experimental Synthesizer", "Mountain", "Island", "Island"], library=["Forest", "Plains"]))
    assert g.can("Activate Experimental Synthesizer (make_samurai)")
    g.activate("Activate Experimental Synthesizer (make_samurai)")
    g.resolve()
    sam = g.perm("Samurai")
    assert sam is not None and g.power(sam) == 2 and g.has_kw(sam, "vigilance")
    assert g.lib_names() == ["Plains"] and g.can("Play from exile: Forest")  # leaves-the-battlefield trigger
    g2 = Game(me=seat(bf=["Experimental Synthesizer", "Mountain", "Island", "Island"]), phase=Phase.END)
    assert not g2.can("Activate Experimental Synthesizer (make_samurai)")
    assert not Game(me=seat(bf=["Experimental Synthesizer", "Island", "Island", "Island"])).can("Activate Experimental Synthesizer (make_samurai)")


# ---------------------------------------------------------------- Reckless Lackey
# "First strike, haste / {2}{R}, Sacrifice this creature: Draw a card and create a Treasure token."  {R} 1/2.
def test_reckless_lackey_sac_draws_and_makes_treasure():
    g = Game(me=seat(bf=[("Reckless Lackey", {"sick": True}), "Mountain", "Island", "Island"], library=["Forest"]))
    assert g.can("Activate Reckless Lackey (sac)")
    g.activate("Activate Reckless Lackey (sac)")
    assert g.perm("Reckless Lackey") is None and "Reckless Lackey" in g.gy_names()
    g.resolve()
    assert g.hand_names() == ["Forest"] and g.perm("Treasure") is not None
    assert not Game(me=seat(bf=["Reckless Lackey", "Island", "Island", "Island"])).can("Activate Reckless Lackey (sac)")


def test_reckless_lackey_castable_and_not():
    assert Game(me=seat(bf=["Mountain"], hand=["Reckless Lackey"])).can("Cast Reckless Lackey")
    assert not Game(me=seat(bf=["Island"], hand=["Reckless Lackey"])).can("Cast Reckless Lackey")


@XF("D-88")
def test_first_strike_damage_comes_in_its_own_combat_damage_step():
    """D-88, an unauthorized deviation (REPORT.md). With a first striker in combat the phase has two combat damage
    steps (510.4): in the first only first strikers deal combat damage, unblocked ones too, and the step ends with
    state-based actions, triggers and priority (510.3) before the second, where the rest deal theirs. Reckless Lackey
    (1/2, first strike) and Guttersnipe (2/2) attack unblocked: when the first priority of the combat damage comes,
    only the Lackey's 1 has been dealt. The engine deals both in one step. Fails by design."""
    g = Game(me=seat(bf=["Reckless Lackey", "Guttersnipe"]))
    g.me.attackers = [g.perm("Reckless Lackey"), g.perm("Guttersnipe")]
    g.enter_phase(Phase.COMBAT_DAMAGE)  # its combat damage, then a priority round
    assert g.pending is None and g.opp.life_total == 19, "D-88: only the first striker has dealt its damage"


# ---------------------------------------------------------------- Voldaren Epicure
# "When this creature enters, it deals 1 damage to each opponent. Create a Blood token."  {R} 1/1.
def test_voldaren_epicure_etb():
    g = Game(me=seat(bf=["Mountain"], hand=["Voldaren Epicure"]))
    assert g.can("Cast Voldaren Epicure")
    g.cast("Cast Voldaren Epicure")
    g.resolve()
    assert g.opp.life_total == 19 and g.me.life_total == 20 and g.perm("Blood") is not None
    assert not Game(me=seat(bf=["Island"], hand=["Voldaren Epicure"])).can("Cast Voldaren Epicure")


# ---------------------------------------------------------------- Clockwork Percussionist
# "Haste / When this creature dies, exile the top card of your library. You may play it until the end of your next turn."
def test_clockwork_percussionist_dies_impulse_through_next_turn():
    g = Game(me=seat(bf=["Clockwork Percussionist"], library=["Forest", "Plains"]),
             opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]), active=1)
    g.cast("Cast Lightning Bolt")
    g.choose(g.state.players[0].battlefield[0])
    g.resolve()
    assert g.perm("Clockwork Percussionist") is None and g.lib_names() == ["Plains"]
    g.state.turn_number += 1
    g.give_turn_to(0)
    assert g.can("Play from exile: Forest")
    g.state.turn_number += 2
    g.give_turn_to(0)
    assert not g.can("Play from exile: Forest")


def test_clockwork_percussionist_castable_and_not():
    assert Game(me=seat(bf=["Mountain"], hand=["Clockwork Percussionist"])).can("Cast Clockwork Percussionist")
    assert not Game(me=seat(bf=["Island"], hand=["Clockwork Percussionist"])).can("Cast Clockwork Percussionist")


# ---------------------------------------------------------------- Mountain / Great Furnace
# Mountain: "({T}: Add {R}.)"  Great Furnace: Artifact Land, "{T}: Add {R}."
@pytest.mark.parametrize("land", ["Mountain", "Great Furnace"])
def test_red_land_taps_for_R_and_is_playable(land):
    g = Game(me=seat(hand=[land]))
    assert g.can(f"Play land: {land}")
    g.do(f"Play land: {land}")
    assert g.perm(land) is not None and not g.perm(land).tapped
    g.do(f"Tap {land}")
    assert g.me.mana_pool == {"R": 1}


def test_one_land_per_turn_and_sorcery_timing():
    g = Game(me=seat(hand=["Mountain", "Great Furnace"]))
    g.do("Play land: Mountain")
    assert not g.can("Play land: Great Furnace")
    assert not Game(me=seat(hand=["Mountain"]), phase=Phase.END).can("Play land: Mountain")
