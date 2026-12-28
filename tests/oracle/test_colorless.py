"""Colorless cards (and the Treasure token) against their oracle text (tests/oracle/data/scryfall_oracle.json). Per
card: castable / activatable with the right resources and a legal target, not without, and the result. A test marked
deviation("D-xx") fails while the engine deviates (REPORT.md)."""
import pytest

from game.effects.tokens import TREASURE_TOKEN_CARD_DEF, create_token
from game.turn import Phase
from oracle.harness import Game, seat

XF = pytest.mark.deviation
T = {"tapped": True}


# ---------------------------------------------------------------- Urza's Tron
# Mine: "{T}: Add {C}. If you control an Urza's Power-Plant and an Urza's Tower, add {C}{C} instead."
# Power Plant: "... Mine and Tower, add {C}{C} instead."  Tower: "... Mine and Power-Plant, add {C}{C}{C} instead."
@pytest.mark.parametrize("bf,expected", [
    (["Urza's Mine"], 1), (["Urza's Tower"], 1), (["Urza's Power Plant"], 1),
    (["Urza's Mine", "Urza's Tower"], 2), (["Urza's Mine", "Urza's Power Plant", "Urza's Tower"], 7),
])
def test_tron_mana(bf, expected):
    g = Game(me=seat(bf=bf))
    for land in bf:
        g.do(f"Tap {land}")
    assert g.me.mana_pool == {"C": expected}


def test_tron_needs_my_own_pieces():
    g = Game(me=seat(bf=["Urza's Tower"]), opp=seat(bf=["Urza's Mine", "Urza's Power Plant"]))
    g.do("Tap Urza's Tower")
    assert g.me.mana_pool == {"C": 1}


# ---------------------------------------------------------------- Tocasia's Dig Site
# "{T}: Add {C}. / {3}, {T}: Surveil 1."
def test_tocasias_dig_site():
    g = Game(me=seat(bf=["Tocasia's Dig Site"]))
    g.do("Tap Tocasia's Dig Site")
    assert g.me.mana_pool == {"C": 1}
    g = Game(me=seat(bf=["Tocasia's Dig Site", "Island", "Island", "Island"], library=["Lightning Bolt", "Plains"]), phase=Phase.END)
    assert g.can("Activate Tocasia's Dig Site (surveil)")  # an ability, at instant speed
    g.activate("Activate Tocasia's Dig Site (surveil)", taps=["Tap Island"] * 3)
    g.resolve("Dispose (scry/surveil)")
    assert g.gy_names() == ["Lightning Bolt"] and g.lib_names() == ["Plains"] and g.perm("Tocasia's Dig Site").tapped


@pytest.mark.parametrize("bf,label", [
    (["Tocasia's Dig Site", "Island", "Island"], "Activate Tocasia's Dig Site (surveil)"),
    (["Bonder's Ornament", "Island", "Island", "Island"], "Activate Bonder's Ornament (draw)"),
])
def test_a_tap_ability_cant_also_use_its_own_mana_ability(bf, label):
    """'{N}, {T}: ...' -- the permanent can't tap for mana toward {N} and then also pay {T} (it's already tapped)."""
    assert not Game(me=seat(bf=bf)).can(label)


# ---------------------------------------------------------------- Conduit Pylons
# "When this land enters, surveil 1. / {T}: Add {C}. / {1}, {T}: Add one mana of any color."
def test_conduit_pylons_surveil_on_entering():
    g = Game(me=seat(hand=["Conduit Pylons"], library=["Lightning Bolt", "Plains"]))
    g.do("Play land: Conduit Pylons")
    g.resolve("Keep (scry/surveil)")
    assert g.lib_names() == ["Lightning Bolt", "Plains"] and not g.perm("Conduit Pylons").tapped


def test_conduit_pylons_mana_and_filter():
    g = Game(me=seat(bf=["Conduit Pylons"]))
    g.do("Tap Conduit Pylons")
    assert g.me.mana_pool == {"C": 1}
    g = Game(me=seat(bf=["Conduit Pylons", "Island"]))
    g.do("Tap Island")
    g.do("Filter Conduit Pylons, paying U")
    g.do("Produce R")
    assert g.me.mana_pool == {"R": 1} and g.perm("Conduit Pylons").tapped


# ---------------------------------------------------------------- Ash Barrens
# "{T}: Add {C}. / Basic landcycling {1}"
def test_ash_barrens():
    g = Game(me=seat(bf=["Ash Barrens"]))
    g.do("Tap Ash Barrens")
    assert g.me.mana_pool == {"C": 1}
    assert not Game(me=seat(hand=["Ash Barrens"])).can("Forestcycle Ash Barrens")
    g = Game(me=seat(bf=["Island"], hand=["Ash Barrens"], library=["Lightning Bolt", "Ice Tunnel", "Plains"]), phase=Phase.END)
    assert g.can("Forestcycle Ash Barrens")
    g.activate("Forestcycle Ash Barrens")
    g.resolve()
    assert "Choose: Plains" in g.labels() and "Choose: Ice Tunnel" not in g.labels()
    g.resolve("Choose: Plains")
    assert g.hand_names() == ["Plains"] and g.gy_names() == ["Ash Barrens"]


@pytest.mark.parametrize("card,label,lands", [
    ("Ash Barrens", "Forestcycle Ash Barrens", ["Island"]),
    ("Generous Ent", "Forestcycle Generous Ent", ["Island"]),
    ("Twisted Landscape", "Cycle Twisted Landscape", ["Swamp", "Mountain", "Forest"]),
])
def test_cycling_uses_the_stack(card, label, lands):
    """702.29a: cycling is an activated ability; the discard is its cost and the draw / search is its effect, which
    goes on the stack."""
    g = Game(me=seat(bf=lands, hand=[card], library=["Plains", "Forest"]))
    g.activate(label)
    assert g.gy_names() == [card] and len(g.stack_names()) == 1 and g.pending is None


# ---------------------------------------------------------------- Twisted Landscape
# "{T}: Add {C}. / {T}, Sacrifice this land: Search your library for a basic Swamp, Mountain, or Forest card, put it
#  onto the battlefield tapped, then shuffle. / Cycling {B}{R}{G}"
def test_twisted_landscape_fetch():
    g = Game(me=seat(bf=["Twisted Landscape"], library=["Plains", "Island", "Mountain"]), phase=Phase.END)
    assert g.can("Activate Twisted Landscape (fetch)")
    g.activate("Activate Twisted Landscape (fetch)")
    assert g.perm("Twisted Landscape") is None and g.gy_names() == ["Twisted Landscape"]
    g.resolve()
    assert {lab for lab in g.labels() if lab.startswith("Choose:")} == {"Choose: Mountain"}
    g.resolve("Choose: Mountain")
    assert g.perm("Mountain").tapped
    assert not Game(me=seat(bf=[("Twisted Landscape", T)])).can("Activate Twisted Landscape (fetch)")


def test_twisted_landscape_cycling():
    assert not Game(me=seat(bf=["Swamp", "Mountain", "Island"], hand=["Twisted Landscape"])).can("Cycle Twisted Landscape")
    g = Game(me=seat(bf=["Swamp", "Mountain", "Forest"], hand=["Twisted Landscape"], library=["Plains"]))
    g.activate("Cycle Twisted Landscape")
    g.resolve()
    assert g.hand_names() == ["Plains"] and g.gy_names() == ["Twisted Landscape"]


# ---------------------------------------------------------------- Expedition Map
# "{2}, {T}, Sacrifice this artifact: Search your library for a land card, reveal it, put it into your hand, then
#  shuffle."  {1}.
def test_expedition_map():
    g = Game(me=seat(bf=["Island"], hand=["Expedition Map"]))
    assert g.can("Cast Expedition Map")
    assert not Game(me=seat(hand=["Expedition Map"])).can("Cast Expedition Map")
    assert not Game(me=seat(bf=["Island"], hand=["Expedition Map"]), phase=Phase.END).can("Cast Expedition Map")
    assert not Game(me=seat(bf=["Expedition Map", "Island"])).can("Activate Expedition Map (activate)")
    g = Game(me=seat(bf=["Expedition Map", "Island", "Island"], library=["Lightning Bolt", "Urza's Tower"]), phase=Phase.END)
    assert g.can("Activate Expedition Map (activate)")
    g.activate("Activate Expedition Map (activate)")
    assert g.perm("Expedition Map") is None and g.gy_names() == ["Expedition Map"]
    g.resolve()
    assert "Choose: Lightning Bolt" not in g.labels()
    g.resolve("Choose: Urza's Tower")
    assert g.hand_names() == ["Urza's Tower"]


def test_expedition_map_may_find_nothing():  # D-64
    """701.23b: searching for "a land card" -- a card of a stated quality -- the player may find nothing even with a
    land there. That is still a search, so the library is still shuffled; a mandatory search has no decline."""
    g = Game(me=seat(bf=["Expedition Map", "Island", "Island"], library=["Plains", "Lightning Bolt", "Urza's Tower"]),
             phase=Phase.END)
    g.activate("Activate Expedition Map (activate)")
    g.resolve()
    assert g.pending == "search_fetch" and "Find nothing (search)" in g.labels() and "Decline (search)" not in g.labels()
    shuffles = g.spy_shuffles()
    g.resolve("Find nothing (search)")
    assert g.hand_names() == [] and shuffles == [3] and sorted(g.lib_names()) == ["Lightning Bolt", "Plains", "Urza's Tower"]


# ---------------------------------------------------------------- Bonder's Ornament
# "{T}: Add one mana of any color. / {4}, {T}: Each player who controls a permanent named Bonder's Ornament draws a
#  card."  {3}.
def test_bonders_ornament_mana_and_draw():
    assert Game(me=seat(bf=["Island"] * 3, hand=["Bonder's Ornament"])).can("Cast Bonder's Ornament")
    assert not Game(me=seat(bf=["Island"] * 2, hand=["Bonder's Ornament"])).can("Cast Bonder's Ornament")
    g = Game(me=seat(bf=["Bonder's Ornament"]))
    g.do("Tap Bonder's Ornament for G")
    assert g.me.mana_pool == {"G": 1}
    g = Game(me=seat(bf=["Bonder's Ornament"] + ["Island"] * 4, library=["Plains"]), opp=seat(library=["Forest"]))
    g.activate("Activate Bonder's Ornament (draw)", taps=["Tap Island"] * 4)
    g.resolve()
    assert g.hand_names() == ["Plains"] and g.hand_names(1) == []


def test_bonders_ornament_each_controller_draws():
    g = Game(me=seat(bf=["Bonder's Ornament"] + ["Island"] * 4, library=["Plains"]), opp=seat(bf=["Bonder's Ornament"], library=["Forest"]))
    g.activate("Activate Bonder's Ornament (draw)", taps=["Tap Island"] * 4)
    g.resolve()
    assert g.hand_names() == ["Plains"] and g.hand_names(1) == ["Forest"]


# ---------------------------------------------------------------- Candy Trail
# "When this artifact enters, scry 2. / {2}, {T}, Sacrifice this artifact: You gain 3 life and draw a card."  {1}.
def test_candy_trail():
    g = Game(me=seat(bf=["Island"], hand=["Candy Trail"], library=["Lightning Bolt", "Plains", "Forest"]))
    assert g.can("Cast Candy Trail")
    g.cast("Cast Candy Trail")
    g.resolve("Dispose (scry/surveil)", "Keep (scry/surveil)")
    assert g.lib_names()[0] == "Plains" and g.lib_names()[-1] == "Lightning Bolt"
    g = Game(me=seat(bf=["Candy Trail", "Island", "Island"], library=["Plains"]), phase=Phase.END)
    assert g.can("Activate Candy Trail (sac)")
    g.activate("Activate Candy Trail (sac)")
    g.resolve()
    assert g.me.life_total == 23 and g.hand_names() == ["Plains"] and g.gy_names() == ["Candy Trail"]
    assert not Game(me=seat(bf=["Candy Trail", "Island"])).can("Activate Candy Trail (sac)")


@XF("D-63")
def test_scry_the_player_orders_the_cards_put_on_the_bottom():
    """701.22a: scry puts the cards the player picks "on the bottom of your library in any order" -- the scrying
    player's order. AUTHORIZED SIMPLIFICATION (D-63, owner 2026-12-24): the engine puts them there in a random order,
    so this test, of the rule itself, fails until that changes."""
    orders = set()
    for first in ("Lightning Bolt", "Plains"):
        g = Game(me=seat(bf=["Island"], hand=["Candy Trail"], library=["Lightning Bolt", "Plains", "Forest"]))
        g.cast("Cast Candy Trail")
        g.resolve("Dispose (scry/surveil)", "Dispose (scry/surveil)")
        assert g.pending == "scry", "no choice of the order the two cards go to the bottom in"
        g.resolve(f"Choose: {first}")
        orders.add(tuple(g.lib_names()[-2:]))
    assert orders == {("Lightning Bolt", "Plains"), ("Plains", "Lightning Bolt")}


# ---------------------------------------------------------------- Barrels of Blasting Jelly
# "{1}: Add one mana of any color. Activate only once each turn. / {5}, {T}, Sacrifice this artifact: It deals 5 damage
#  to target creature."  {1}.
def test_barrels_filter_once_each_turn():
    assert Game(me=seat(bf=["Island"], hand=["Barrels of Blasting Jelly"])).can("Cast Barrels of Blasting Jelly")
    g = Game(me=seat(bf=["Barrels of Blasting Jelly", "Island", "Island"]))
    g.do("Tap Island")
    g.do("Filter Barrels of Blasting Jelly, paying U")
    g.do("Produce R")
    assert g.me.mana_pool == {"R": 1} and not g.perm("Barrels of Blasting Jelly").tapped
    g.do("Tap Island")
    assert "Filter Barrels of Blasting Jelly, paying U" not in g.labels()


def test_barrels_blast():
    assert not Game(me=seat(bf=["Barrels of Blasting Jelly"] + ["Island"] * 5)).can("Activate Barrels of Blasting Jelly (blast)")
    assert not Game(me=seat(bf=["Barrels of Blasting Jelly"] + ["Island"] * 4), opp=seat(bf=["Guttersnipe"])).can("Activate Barrels of Blasting Jelly (blast)")
    g = Game(me=seat(bf=["Barrels of Blasting Jelly"] + ["Island"] * 5), opp=seat(bf=["Bramble Wurm", "Gladecover Scout"]), phase=Phase.END)
    assert g.can("Activate Barrels of Blasting Jelly (blast)")
    g.do("Activate Barrels of Blasting Jelly (blast)")
    while g.paying():
        g.pay()
    assert not g.can_target(g.opp_perm("Gladecover Scout"))
    w = g.opp_perm("Bramble Wurm")
    g.pick(w)
    g.resolve()
    assert w.damage_marked == 5 and g.perm("Barrels of Blasting Jelly") is None


# ---------------------------------------------------------------- Relic of Progenitus
# "{T}: Target player exiles a card from their graveyard. / {1}, Exile this artifact: Exile all graveyards. Draw a
#  card."  {1}.
def test_relic_tap_target_player_exiles_one_of_their_cards():
    g = Game(me=seat(bf=["Relic of Progenitus"]), opp=seat(gy=["Guttersnipe", "Lightning Bolt"]), phase=Phase.END)
    assert g.can("Activate Relic of Progenitus (exile)")
    g.activate("Activate Relic of Progenitus (exile)", "Target: opponent")
    g.resolve()
    assert g.state.active_idx == 1  # the targeted player chooses
    g.resolve(g.gy_card("Lightning Bolt", 1))
    assert g.gy_names(1) == ["Guttersnipe"] and g.state.active_idx == 0


def test_relic_tap_legal_with_empty_graveyards():
    assert Game(me=seat(bf=["Relic of Progenitus"])).can("Activate Relic of Progenitus (exile)")
    assert not Game(me=seat(bf=[("Relic of Progenitus", T)])).can("Activate Relic of Progenitus (exile)")


def test_relic_exile_all_graveyards_and_draw():
    assert not Game(me=seat(bf=["Relic of Progenitus"])).can("Activate Relic of Progenitus (draw)")
    g = Game(me=seat(bf=[("Relic of Progenitus", T), "Island"], gy=["Guttersnipe"], library=["Plains"]), opp=seat(gy=["Lightning Bolt"]))
    assert g.can("Activate Relic of Progenitus (draw)")  # no {T} in this cost
    g.activate("Activate Relic of Progenitus (draw)")
    assert g.perm("Relic of Progenitus") is None
    g.resolve()
    assert g.gy_names() == [] and g.gy_names(1) == [] and g.hand_names() == ["Plains"]


def test_relic_exiled_cards_are_in_exile():
    g = Game(me=seat(bf=["Relic of Progenitus", "Island"], gy=["Guttersnipe"], library=["Plains"]), opp=seat(gy=["Lightning Bolt"]))
    g.activate("Activate Relic of Progenitus (draw)")
    g.resolve()
    assert sorted(g.exile_names()) == ["Guttersnipe", "Relic of Progenitus"] and g.exile_names(1) == ["Lightning Bolt"]


# ---------------------------------------------------------------- Nihil Spellbomb
# "{T}, Sacrifice this artifact: Exile target player's graveyard. / When this artifact is put into a graveyard from the
#  battlefield, you may pay {B}. If you do, draw a card."  {1}.
def test_nihil_spellbomb_exile_and_pay_B_to_draw():
    g = Game(me=seat(bf=["Nihil Spellbomb", "Swamp"], library=["Plains"]), opp=seat(gy=["Guttersnipe"]), phase=Phase.END)
    assert g.can("Activate Nihil Spellbomb (sac)")
    g.activate("Activate Nihil Spellbomb (sac)", "Target: opponent")
    g.resolve("Pay (unless)")
    assert g.gy_names(1) == [] and g.hand_names() == ["Plains"] and g.gy_names() == ["Nihil Spellbomb"] and g.perm("Swamp").tapped


def test_nihil_spellbomb_decline_or_no_B():
    g = Game(me=seat(bf=["Nihil Spellbomb", "Swamp"], gy=["Guttersnipe"], library=["Plains"]))
    g.activate("Activate Nihil Spellbomb (sac)", "Target: yourself")
    g.resolve("Don't pay (unless)")
    # sacrificed as a cost, the Spellbomb is in my graveyard when "exile target player's graveyard" resolves
    assert g.gy_names() == [] and g.hand_names() == [] and not g.perm("Swamp").tapped
    g = Game(me=seat(bf=["Nihil Spellbomb", "Island"], library=["Plains"]))
    g.activate("Activate Nihil Spellbomb (sac)", "Target: opponent")
    g.resolve()
    assert "Pay (unless)" not in g.labels() and g.hand_names() == []


# ---------------------------------------------------------------- Lotus Petal
# "{T}, Sacrifice this artifact: Add one mana of any color."  {0}.
def test_lotus_petal():
    g = Game(me=seat(hand=["Lotus Petal"]))
    assert g.can("Cast Lotus Petal")
    g.cast("Cast Lotus Petal")
    g.resolve()
    g.do("Tap Lotus Petal for B")
    assert g.me.mana_pool == {"B": 1} and g.perm("Lotus Petal") is None and g.gy_names() == ["Lotus Petal"]
    assert not Game(me=seat(hand=["Lotus Petal"]), phase=Phase.END).can("Cast Lotus Petal")


def test_lotus_petal_pays_for_a_spell():
    g = Game(me=seat(bf=["Lotus Petal"], hand=["Lightning Bolt"]), phase=Phase.END)
    assert g.can("Cast Lightning Bolt")
    g.cast("Cast Lightning Bolt", "Target any: opponent", taps=["Tap Lotus Petal for R"])
    g.resolve()
    assert g.opp.life_total == 17 and g.gy_names() == ["Lotus Petal", "Lightning Bolt"] or \
        sorted(g.gy_names()) == ["Lightning Bolt", "Lotus Petal"]


# ---------------------------------------------------------------- Treasure token
# "{T}, Sacrifice this token: Add one mana of any color."
def test_treasure_token():
    g = Game(me=seat(hand=["Lightning Bolt"]), phase=Phase.END)
    create_token(g.state, TREASURE_TOKEN_CARD_DEF)
    g._start_round()
    assert g.can("Cast Lightning Bolt")
    g.cast("Cast Lightning Bolt", "Target any: opponent")
    g.resolve()
    assert g.opp.life_total == 17 and g.perm("Treasure") is None and g.gy_names() == ["Lightning Bolt"]


# ---------------------------------------------------------------- Chromatic Star
# "{1}, {T}, Sacrifice this artifact: Add one mana of any color. / When this artifact is put into a graveyard from the
#  battlefield, draw a card."  {1}.
def test_chromatic_star_mana_and_draw():
    assert Game(me=seat(bf=["Island"], hand=["Chromatic Star"])).can("Cast Chromatic Star")
    assert not Game(me=seat(bf=["Chromatic Star"])).can("Filter Chromatic Star, paying U")  # nothing to pay {1} with
    g = Game(me=seat(bf=["Chromatic Star", "Island"], library=["Plains"]))
    g.do("Tap Island")
    g.do("Filter Chromatic Star, paying U")
    g.do("Produce R")
    assert g.me.mana_pool == {"R": 1} and g.gy_names() == ["Chromatic Star"]
    g.resolve()
    assert g.hand_names() == ["Plains"]


def test_chromatic_stars_draw_trigger_waits_for_its_mana_ability_to_finish():
    """605.3b: a mana ability resolves at once, and no player receives priority until it has; Chromatic Star's draw
    trigger, from the sacrifice that pays for it, goes on the stack only once its colour is chosen (603.3). D-87, fixed
    on memory-record (owner, 2026-12-25)."""
    g = Game(me=seat(bf=["Chromatic Star", "Island"], library=["Plains"]))
    g.do("Tap Island")
    g.do("Filter Chromatic Star, paying U")
    assert g.state.active_mana_subdecision is not None and g.gy_names() == ["Chromatic Star"]
    assert g.stack_names() == [] and len(g.me.trigger_queue) == 1
    g.do("Produce R")
    assert g.stack_names() == ["Chromatic Star"] and g.me.mana_pool == {"R": 1} and g.me.trigger_queue == []
    g.resolve()
    assert g.hand_names() == ["Plains"]


def test_chromatic_star_draws_when_destroyed_too():
    g = Game(me=seat(bf=["Mountain", "Chromatic Star", "Krark-Clan Shaman"], library=["Plains"]))
    g.activate("Activate Krark-Clan Shaman (sweep)", g.perm("Chromatic Star"))
    g.resolve()
    assert "Plains" in g.hand_names()


def test_chromatic_star_is_a_mana_ability_usable_while_paying():
    """Island -> {1} for the Star -> {R} for Lightning Bolt: the Star's ability is a mana ability (605.1a)."""
    g = Game(me=seat(bf=["Island", "Chromatic Star"], hand=["Lightning Bolt"], library=["Plains"]), phase=Phase.END)
    assert g.can("Cast Lightning Bolt")
    g.cast("Cast Lightning Bolt", "Target any: opponent", taps=["Tap Island", "Filter Chromatic Star, paying U", "Produce R"])
    g.resolve()
    assert g.opp.life_total == 17 and g.gy_names() == ["Chromatic Star", "Lightning Bolt"] and g.hand_names() == ["Plains"]


# ---------------------------------------------------------------- Ichor Wellspring
# "When this artifact enters or is put into a graveyard from the battlefield, draw a card."  {2}.
def test_ichor_wellspring():
    assert not Game(me=seat(bf=["Island"], hand=["Ichor Wellspring"])).can("Cast Ichor Wellspring")
    g = Game(me=seat(bf=["Island", "Island", "Mountain", "Krark-Clan Shaman"], hand=["Ichor Wellspring"], library=["Plains", "Forest"]))
    assert g.can("Cast Ichor Wellspring")
    g.cast("Cast Ichor Wellspring", taps=["Tap Island", "Tap Island"])
    g.resolve()
    assert g.hand_names() == ["Plains"]
    g.activate("Activate Krark-Clan Shaman (sweep)", g.perm("Ichor Wellspring"))
    g.resolve()
    assert sorted(g.hand_names()) == ["Forest", "Plains"]


# ---------------------------------------------------------------- Lembas
# "When this artifact enters, scry 1, then draw a card. / {2}, {T}, Sacrifice this artifact: You gain 3 life. / When
#  this artifact is put into a graveyard from the battlefield, its owner shuffles it into their library."  {2}.
def test_lembas_etb_scry_then_draw():
    g = Game(me=seat(bf=["Island", "Island"], hand=["Lembas"], library=["Lightning Bolt", "Plains"]))
    assert g.can("Cast Lembas")
    g.cast("Cast Lembas")
    g.resolve("Dispose (scry/surveil)")
    assert g.hand_names() == ["Plains"] and g.lib_names() == ["Lightning Bolt"]


def test_lembas_sac_gain_3_and_shuffles_back():
    g = Game(me=seat(bf=["Lembas", "Island", "Island"], library=["Plains"] * 3), phase=Phase.END)
    assert g.can("Activate Lembas (sac)")
    g.activate("Activate Lembas (sac)")
    g.resolve()
    assert g.me.life_total == 23 and g.gy_names() == [] and sorted(g.lib_names()) == ["Lembas", "Plains", "Plains", "Plains"]


# ---------------------------------------------------------------- Myr Enforcer
# "Affinity for artifacts"  {7} 4/4 Artifact Creature.
def test_myr_enforcer_affinity():
    arts = [("Seat of the Synod", T), ("Great Furnace", T), ("Vault of Whispers", T), "Chromatic Star"]
    assert Game(me=seat(bf=arts + ["Island", "Island", "Island"], hand=["Myr Enforcer"])).can("Cast Myr Enforcer")
    assert not Game(me=seat(bf=arts + ["Island", "Island"], hand=["Myr Enforcer"])).can("Cast Myr Enforcer")
    g = Game(me=seat(bf=arts + ["Island", "Island", "Island"], hand=["Myr Enforcer"]))
    g.cast("Cast Myr Enforcer", taps=["Tap Island"] * 3)
    g.resolve()
    m = g.perm("Myr Enforcer")
    assert g.power(m) == 4 and g.toughness(m) == 4


# ---------------------------------------------------------------- Rooftop Percher
# "Changeling / Flying / When this creature enters, exile up to two target cards from graveyards. You gain 3 life."
#  {5} 3/3.
def test_rooftop_percher():
    assert not Game(me=seat(bf=["Island"] * 4, hand=["Rooftop Percher"])).can("Cast Rooftop Percher")
    g = Game(me=seat(bf=["Island"] * 5, hand=["Rooftop Percher"], gy=["Guttersnipe"]), opp=seat(gy=["Lightning Bolt", "Rancor"]))
    assert g.can("Cast Rooftop Percher")
    g.cast("Cast Rooftop Percher")
    g.resolve(g.gy_card("Guttersnipe"), g.gy_card("Rancor", 1))
    g.resolve()
    p = g.perm("Rooftop Percher")
    assert g.has_kw(p, "flying") and g.me.life_total == 23
    assert g.gy_names() == [] and g.gy_names(1) == ["Lightning Bolt"]


def test_rooftop_percher_trigger_whose_only_target_left_does_not_resolve():
    """608.2b: an ability whose targets have all become illegal doesn't resolve, so none of its effect happens, the
    life gain included. The trigger targets the only card in any graveyard, which leaves before the trigger resolves
    (removed here directly): I gain no life. D-78, fixed in the deviation batch (owner, 2026-12-28)."""
    g = Game(me=seat(bf=["Island"] * 5, hand=["Rooftop Percher"]), opp=seat(gy=["Rancor"]))
    g.cast("Cast Rooftop Percher")
    g.resolve()
    g.pick(g.gy_card("Rancor", 1))
    assert g.stack_names() == ["Rooftop Percher"]  # the trigger, its target chosen
    g.opp.graveyard.clear()
    g.resolve()
    assert g.me.life_total == 20, "the trigger has no legal target left"


# ---------------------------------------------------------------- Boulderbranch Golem
# "Prototype {3}{G} — 3/3 / When this creature enters, you gain life equal to its power."  {7} 6/5.
def test_boulderbranch_golem_both_casts():
    g = Game(me=seat(bf=["Island"] * 7, hand=["Boulderbranch Golem"]))
    assert g.can("Cast Boulderbranch Golem") and not g.can("Cast Boulderbranch Golem (prototype)")
    g.cast("Cast Boulderbranch Golem")
    g.resolve()
    b = g.perm("Boulderbranch Golem")
    assert g.power(b) == 6 and g.toughness(b) == 5 and g.me.life_total == 26
    g = Game(me=seat(bf=["Forest", "Island", "Island", "Island"], hand=["Boulderbranch Golem"]))
    assert g.can("Cast Boulderbranch Golem (prototype)") and not g.can("Cast Boulderbranch Golem")
    g.cast("Cast Boulderbranch Golem (prototype)")
    g.resolve()
    b = g.perm("Boulderbranch Golem")
    assert g.power(b) == 3 and g.toughness(b) == 3 and g.me.life_total == 23
    assert not Game(me=seat(bf=["Island"] * 4, hand=["Boulderbranch Golem"])).can("Cast Boulderbranch Golem (prototype)")


def test_boulderbranch_golem_life_equals_its_power_as_the_trigger_resolves():
    """'gain life equal to its power' -- its power as the ETB resolves: pumped by Timberwatch Elf (+2, two Elves) in
    response, the 3/3 prototype gains 5."""
    g = Game(me=seat(bf=["Forest", "Island", "Island", "Island", "Timberwatch Elf", "Llanowar Elves"], hand=["Boulderbranch Golem"]))
    g.cast("Cast Boulderbranch Golem (prototype)", taps=["Tap Forest", "Tap Island", "Tap Island", "Tap Island"])
    while g.stack_names() == ["Boulderbranch Golem"] and g.perm("Boulderbranch Golem") is None:
        g._send(None)
    assert g.perm("Boulderbranch Golem") is not None and g.stack_names(), "ETB trigger expected on the stack"
    g.activate("Activate Timberwatch Elf (pump)", g.perm("Boulderbranch Golem"))
    g.resolve()
    assert g.me.life_total == 25


def test_boulderbranch_golem_gone_before_its_trigger_resolves_uses_last_known_power():
    """608.2h: destroyed in response after a +2/+2 pump, the 3/3 prototype still gains its last-known power, 5."""
    g = Game(me=seat(bf=["Forest", "Island", "Island", "Island", "Timberwatch Elf", "Llanowar Elves"], hand=["Boulderbranch Golem"]),
             opp=seat(bf=["Swamp"], hand=["Snuff Out"]))
    g.cast("Cast Boulderbranch Golem (prototype)", taps=["Tap Forest", "Tap Island", "Tap Island", "Tap Island"])
    while g.stack_names() == ["Boulderbranch Golem"] and g.perm("Boulderbranch Golem") is None:
        g._send(None)
    g.activate("Activate Timberwatch Elf (pump)", g.perm("Boulderbranch Golem"))
    g.pass_()
    g.pass_()  # the pump resolves; the ETB trigger is still on the stack
    assert g.power(g.perm("Boulderbranch Golem")) == 5
    g.pass_()
    g.cast("Cast Snuff Out (free)", g.perm("Boulderbranch Golem"))
    g.resolve()
    assert g.perm("Boulderbranch Golem") is None and g.me.life_total == 25


# ---------------------------------------------------------------- Maelstrom Colossus
# "Cascade"  {8} 7/7 Artifact Creature.
def test_maelstrom_colossus_cascade_into_a_free_spell():
    assert not Game(me=seat(bf=["Island"] * 7, hand=["Maelstrom Colossus"])).can("Cast Maelstrom Colossus")
    g = Game(me=seat(bf=["Island"] * 8, hand=["Maelstrom Colossus"], library=["Plains", "Lightning Bolt", "Forest"]))
    assert g.can("Cast Maelstrom Colossus")
    g.cast("Cast Maelstrom Colossus")
    g.resolve("Cast (may)", "Target any: opponent")
    g.resolve()
    assert g.opp.life_total == 17 and g.perm("Maelstrom Colossus") is not None
    assert sorted(g.lib_names()) == ["Forest", "Plains"] and g.lib_names()[0] == "Forest"  # Plains bottomed


def test_maelstrom_colossus_may_cascade_into_a_prototyped_boulderbranch_golem():
    """Cascade casts the hit without paying its mana cost, and a prototyped cast is not an alternative cost (the card's
    rulings), so a prototype card cast that way may be cast prototyped (719.3), if the resulting spell's mana value is
    under the cascading spell's (702.85a): Boulderbranch Golem (mana value 7, under the Colossus's 8) may come in as
    its 3/3 prototype (mana value 4), gaining 3. D-92, fixed in the deviation batch (owner, 2026-12-28)."""
    g = Game(me=seat(bf=["Island"] * 8, hand=["Maelstrom Colossus"], library=["Boulderbranch Golem", "Forest"]))
    g.cast("Cast Maelstrom Colossus")
    g.resolve()  # the cascade trigger, to its may-cast
    assert g.pending == "may_cast"
    assert {"Cast (may)", "Decline (may)", "Cast (may, prototyped)"} <= set(g.labels())
    g.choose("Cast (may, prototyped)")
    assert g.stack_names() == ["Maelstrom Colossus", "Boulderbranch Golem"] and g.exile_names() == []
    g.resolve()  # the Golem, its enters trigger, then the Colossus
    golem = g.perm("Boulderbranch Golem")
    assert g.power(golem) == 3 and g.toughness(golem) == 3 and g.perm("Maelstrom Colossus") is not None
    assert g.me.life_total == 23 and g.lib_names() == ["Forest"]


def test_maelstrom_colossus_cascade_offers_no_prototyped_cast_for_a_card_without_prototype():
    g = Game(me=seat(bf=["Island"] * 8, hand=["Maelstrom Colossus"], library=["Lightning Bolt", "Forest"]))
    g.cast("Cast Maelstrom Colossus")
    g.resolve()
    assert g.pending == "may_cast" and "Cast (may, prototyped)" not in g.labels()


def test_maelstrom_colossus_cascade_bottoms_the_rest_once_the_hit_is_cast():
    """702.85a: "You may cast it without paying its mana cost. Then put all cards exiled this way that weren't cast on
    the bottom of your library in a random order." While the hit is being cast (its target being chosen), the other
    exiled card is not yet on the bottom; it goes there once the cast is complete. D-86, fixed on memory-record (owner,
    2026-12-25)."""
    g = Game(me=seat(bf=["Island"] * 8, hand=["Maelstrom Colossus"], library=["Plains", "Lightning Bolt", "Forest"]))
    g.cast("Cast Maelstrom Colossus")
    g.resolve("Cast (may)")
    assert g.pending == "choose_any_target" and g.lib_names() == ["Forest"]
    g.choose("Target any: opponent")
    assert g.lib_names() == ["Forest", "Plains"] and g.stack_names() == ["Maelstrom Colossus", "Lightning Bolt"]


def test_maelstrom_colossus_cascade_exiles_the_cards_until_the_rest_go_to_the_bottom():
    """702.85a: cascade exiles the cards (face up, 406.3); the hit is cast from exile, and the rest are put on the
    bottom from exile once that cast is complete. So while the may-cast is asked they are all in exile, and while the
    hit is cast the rest still are; the hit never passes through the hand, whose own Lightning Bolt stays there. D-90,
    fixed on memory-record (coordinator, 2026-12-26)."""
    g = Game(me=seat(bf=["Island"] * 8, hand=["Maelstrom Colossus", "Lightning Bolt"],
                     library=["Plains", "Lightning Bolt", "Forest"]))
    g.cast("Cast Maelstrom Colossus")
    while g.pending is None:
        g.pass_()  # the cascade trigger resolves
    assert g.pending == "may_cast" and g.exile_names() == ["Plains", "Lightning Bolt"] and g.lib_names() == ["Forest"]
    assert g.hand_names() == ["Lightning Bolt"]
    g.choose("Cast (may)")
    assert g.pending == "choose_any_target" and "Plains" in g.exile_names() and g.hand_names() == ["Lightning Bolt"]
    g.choose("Target any: opponent")
    assert g.stack_names() == ["Maelstrom Colossus", "Lightning Bolt"] and g.exile_names() == []
    assert g.hand_names() == ["Lightning Bolt"] and g.lib_names() == ["Forest", "Plains"]


def test_maelstrom_colossus_cascade_declined_leaves_nothing_in_exile():
    g = Game(me=seat(bf=["Island"] * 8, hand=["Maelstrom Colossus"], library=["Lightning Bolt", "Forest"]))
    g.cast("Cast Maelstrom Colossus")
    g.resolve("Decline (may)")
    assert g.exile_names() == [] and g.lib_names() == ["Forest", "Lightning Bolt"]


def test_maelstrom_colossus_cascade_declined_bottoms_the_hit():
    g = Game(me=seat(bf=["Island"] * 8, hand=["Maelstrom Colossus"], library=["Lightning Bolt", "Forest"]))
    g.cast("Cast Maelstrom Colossus")
    g.resolve("Decline (may)")
    assert g.lib_names() == ["Forest", "Lightning Bolt"] and g.perm("Maelstrom Colossus") is not None


def test_maelstrom_colossus_cascades_on_cast_and_the_hit_resolves_first():
    """702.85a: cascade triggers when the spell is CAST; the cascaded spell goes on the stack above Colossus and
    resolves first."""
    g = Game(me=seat(bf=["Island"] * 8, hand=["Maelstrom Colossus"], library=["Lightning Bolt", "Forest"]))
    g.cast("Cast Maelstrom Colossus")
    assert g.pending == "may_cast" or len(g.stack_names()) == 2, "cascade should trigger as Colossus is cast"
    while g.pending is None:
        g.pass_()  # the cascade trigger resolves
    g.cast("Cast (may)", "Target any: opponent")
    assert g.stack_names() == ["Maelstrom Colossus", "Lightning Bolt"]
    g.pass_()
    g.pass_()
    assert g.opp.life_total == 17 and g.stack_names() == ["Maelstrom Colossus"] and g.perm("Maelstrom Colossus") is None


# ---------------------------------------------------------------- Pinnacle Kill-Ship
# "When this Spacecraft enters, it deals 10 damage to up to one target creature. / Station (Tap another creature you
#  control: Put charge counters equal to its power on this Spacecraft. Station only as a sorcery. It's an artifact
#  creature at 7+.) / 7+ | Flying"  {7} 7/7 Artifact — Spacecraft.
def test_pinnacle_kill_ship_etb_up_to_one_target():
    assert not Game(me=seat(bf=["Island"] * 6, hand=["Pinnacle Kill-Ship"])).can("Cast Pinnacle Kill-Ship")
    g = Game(me=seat(bf=["Island"] * 7, hand=["Pinnacle Kill-Ship"]), opp=seat(bf=["Bramble Wurm", "Gladecover Scout"]))
    assert g.can("Cast Pinnacle Kill-Ship")
    g.cast("Cast Pinnacle Kill-Ship")
    g.resolve()
    assert not g.can_target(g.opp_perm("Gladecover Scout")) and "Choose no target" in g.labels()
    g.resolve(g.opp_perm("Bramble Wurm"))
    assert g.opp_perm("Bramble Wurm") is None
    k = g.perm("Pinnacle Kill-Ship")
    from game.cards import CardType
    assert k is not None and k.card_type == CardType.ARTIFACT


def test_pinnacle_kill_ship_station_animates_at_seven():
    g = Game(me=seat(bf=["Pinnacle Kill-Ship", ("Guttersnipe", {"sick": True}), "Bramble Wurm"]))
    assert g.can("Activate Pinnacle Kill-Ship (station)")
    g.do("Activate Pinnacle Kill-Ship (station)")
    g.resolve(next(lab for lab in g.labels() if "Guttersnipe" in lab))
    k = g.perm("Pinnacle Kill-Ship")
    from game.cards import CardType
    assert k.counters.get("charge") == 2 and k.card_type == CardType.ARTIFACT and g.perm("Guttersnipe").tapped
    g.do("Activate Pinnacle Kill-Ship (station)")
    g.resolve(next(lab for lab in g.labels() if "Bramble Wurm" in lab))
    assert k.counters.get("charge") == 9 and k.card_type == CardType.CREATURE
    assert g.power(k) == 7 and g.toughness(k) == 7 and g.has_kw(k, "flying")


def test_pinnacle_kill_ship_station_only_as_a_sorcery_and_needs_another_untapped_creature():
    assert not Game(me=seat(bf=["Pinnacle Kill-Ship", "Bramble Wurm"]), phase=Phase.END).can("Activate Pinnacle Kill-Ship (station)")
    assert not Game(me=seat(bf=["Pinnacle Kill-Ship", ("Bramble Wurm", T)])).can("Activate Pinnacle Kill-Ship (station)")
    assert not Game(me=seat(bf=["Pinnacle Kill-Ship"]), opp=seat(bf=["Bramble Wurm"])).can("Activate Pinnacle Kill-Ship (station)")


# Edge of Eternities release notes (D-52): "Use the tapped creature's power as the station ability resolves ... If that
# creature isn't on the battlefield at that time, use its power as it last existed on the battlefield." / "If the tapped
# creature has negative power, no charge counters are put onto or removed from the permanent with station."
def _station_on_the_stack(g, creature):
    g.do("Activate Pinnacle Kill-Ship (station)")
    g.choose(next(lab for lab in g.labels() if creature in lab))
    assert g.stack_names() == ["Pinnacle Kill-Ship"]


def test_pinnacle_kill_ship_station_uses_the_power_as_it_resolves():
    g = Game(me=seat(bf=["Pinnacle Kill-Ship", "Guttersnipe", "Timberwatch Elf"]))
    _station_on_the_stack(g, "Guttersnipe")
    gs = g.perm("Guttersnipe")
    g.activate("Activate Timberwatch Elf (pump)", gs)
    g.resolve()
    assert g.power(gs) == 3 and g.perm("Pinnacle Kill-Ship").counters.get("charge") == 3


def test_pinnacle_kill_ship_station_uses_last_known_power_if_the_creature_left():
    g = Game(me=seat(bf=["Pinnacle Kill-Ship", "Guttersnipe", "Timberwatch Elf", "Mountain"], hand=["Lightning Bolt"]))
    _station_on_the_stack(g, "Guttersnipe")
    g.activate("Activate Timberwatch Elf (pump)", g.perm("Guttersnipe"))
    g.pass_()
    g.pass_()  # both pass: only the pump resolves, so the Guttersnipe is 3/3
    assert g.stack_names() == ["Pinnacle Kill-Ship"] and g.power(g.perm("Guttersnipe")) == 3
    g.cast("Cast Lightning Bolt", g.perm("Guttersnipe"))
    g.resolve()
    assert g.perm("Guttersnipe") is None and g.perm("Pinnacle Kill-Ship").counters.get("charge") == 3


def test_pinnacle_kill_ship_station_adds_nothing_for_a_negative_power():
    g = Game(me=seat(bf=["Pinnacle Kill-Ship", "Guttersnipe", "Island", "Swamp"], hand=["Agony Warp"]),
             opp=seat(bf=["Bramble Wurm"]))
    g.perm("Pinnacle Kill-Ship").counters["charge"] = 4
    _station_on_the_stack(g, "Guttersnipe")
    g.cast("Cast Agony Warp", g.perm("Guttersnipe"), g.opp_perm("Bramble Wurm"))  # -3/-0 on the 2/2 Guttersnipe
    g.resolve()
    assert g.power(g.perm("Guttersnipe")) == -1 and g.perm("Pinnacle Kill-Ship").counters.get("charge") == 4
