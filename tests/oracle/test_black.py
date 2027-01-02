"""Black cards against their oracle text (tests/oracle/data/scryfall_oracle.json). Per card: castable with the right
resources and a legal target / not castable without / the result. A test marked deviation("D-xx") fails while the
engine deviates (REPORT.md)."""
import pytest

from game.effects.combat import combat_damage_step
from game.turn import Phase
from oracle.harness import Game, seat

XF = pytest.mark.deviation


@pytest.mark.parametrize("land", ["Swamp", "Vault of Whispers"])
def test_black_land_taps_for_B(land):
    g = Game(me=seat(hand=[land]))
    g.do(f"Play land: {land}")
    g.do(f"Tap {land}")
    assert g.me.mana_pool == {"B": 1}


# ---------------------------------------------------------------- Bojuka Bog
# "This land enters tapped. / When this land enters, exile target player's graveyard. / {T}: Add {B}."
def test_bojuka_bog_enters_tapped_and_exiles_target_graveyard():
    g = Game(me=seat(hand=["Bojuka Bog"], gy=["Swamp"]), opp=seat(gy=["Lightning Bolt", "Guttersnipe"]))
    g.do("Play land: Bojuka Bog")
    assert g.perm("Bojuka Bog").tapped
    g.resolve("Target: opponent")
    assert g.gy_names(1) == [] and g.gy_names() == ["Swamp"]


def test_bojuka_bog_can_target_myself():
    g = Game(me=seat(hand=["Bojuka Bog"], gy=["Swamp"]))
    g.do("Play land: Bojuka Bog")
    g.resolve("Target: yourself")
    assert g.gy_names() == []


def test_bojuka_bog_cards_are_in_exile():
    g = Game(me=seat(hand=["Bojuka Bog"]), opp=seat(gy=["Lightning Bolt", "Guttersnipe"]))
    g.do("Play land: Bojuka Bog")
    g.resolve("Target: opponent")
    assert sorted(g.exile_names(1)) == ["Guttersnipe", "Lightning Bolt"]


# ---------------------------------------------------------------- Cast Down
# "Destroy target nonlegendary creature."  Instant {1}{B}.
def test_cast_down():
    assert not Game(me=seat(bf=["Swamp", "Island"], hand=["Cast Down"])).can("Cast Cast Down")  # no creature
    assert not Game(me=seat(bf=["Island", "Island"], hand=["Cast Down"]), opp=seat(bf=["Guttersnipe"])).can("Cast Cast Down")
    g = Game(me=seat(bf=["Swamp", "Island"], hand=["Cast Down"]), opp=seat(bf=["Guttersnipe", "Gladecover Scout"]), phase=Phase.END)
    assert g.can("Cast Cast Down")
    g.do("Cast Cast Down")
    g.pay()
    assert not g.can_target(g.opp_perm("Gladecover Scout"))
    g.pick(g.opp_perm("Guttersnipe"))
    g.resolve()
    assert g.opp_perm("Guttersnipe") is None and "Guttersnipe" in g.gy_names(1)


# ---------------------------------------------------------------- Snuff Out
# "If you control a Swamp, you may pay 4 life rather than pay this spell's mana cost. / Destroy target nonblack creature.
#  It can't be regenerated."  Instant {3}{B}.
def test_snuff_out_hard_cast_nonblack_only():
    assert Game(me=seat(bf=["Swamp", "Island", "Island", "Island"], hand=["Snuff Out"]), opp=seat(bf=["Guttersnipe"])).can("Cast Snuff Out")
    assert not Game(me=seat(bf=["Swamp", "Island", "Island", "Island"], hand=["Snuff Out"]), opp=seat(bf=["Kitchen Imp"])).can("Cast Snuff Out")
    assert not Game(me=seat(bf=["Swamp", "Island", "Island"], hand=["Snuff Out"]), opp=seat(bf=["Guttersnipe"])).can("Cast Snuff Out")


def test_snuff_out_artifact_creature_colorless_is_nonblack():
    assert Game(me=seat(bf=["Swamp", "Island", "Island", "Island"], hand=["Snuff Out"]), opp=seat(bf=["Myr Enforcer"])).can("Cast Snuff Out")


def test_snuff_out_free_needs_swamp_and_four_life():
    assert Game(me=seat(bf=["Swamp"], hand=["Snuff Out"]), opp=seat(bf=["Guttersnipe"])).can("Cast Snuff Out (free)")
    assert Game(me=seat(bf=[("Swamp", {"tapped": True})], hand=["Snuff Out"]), opp=seat(bf=["Guttersnipe"])).can("Cast Snuff Out (free)")
    assert Game(me=seat(bf=["Contaminated Aquifer"], hand=["Snuff Out"]), opp=seat(bf=["Guttersnipe"])).can("Cast Snuff Out (free)")
    assert not Game(me=seat(bf=["Vault of Whispers"], hand=["Snuff Out"]), opp=seat(bf=["Guttersnipe"])).can("Cast Snuff Out (free)")
    assert not Game(me=seat(bf=["Swamp"], hand=["Snuff Out"]), opp=seat(bf=["Guttersnipe"]), life=(3, 20)).can("Cast Snuff Out (free)")
    assert Game(me=seat(bf=["Swamp"], hand=["Snuff Out"]), opp=seat(bf=["Guttersnipe"]), life=(4, 20)).can("Cast Snuff Out (free)")


def test_snuff_out_free_pays_four_life_and_destroys():
    g = Game(me=seat(bf=["Swamp"], hand=["Snuff Out"]), opp=seat(bf=["Guttersnipe"]), phase=Phase.END)
    g.cast("Cast Snuff Out (free)", g.opp_perm("Guttersnipe"))
    g.resolve()
    assert g.me.life_total == 16 and g.opp_perm("Guttersnipe") is None and not g.perm("Swamp").tapped


# ---------------------------------------------------------------- Unexpected Fangs
# "Put a +1/+1 counter and a lifelink counter on target creature."  Instant {1}{B}.
def test_unexpected_fangs_counters_and_lifelink_in_combat_damage_sense():
    g = Game(me=seat(bf=["Swamp", "Island", "Guttersnipe"], hand=["Unexpected Fangs"]))
    assert g.can("Cast Unexpected Fangs")
    gs = g.perm("Guttersnipe")
    g.cast("Cast Unexpected Fangs", gs)
    g.resolve()
    assert gs.counters.get("+1/+1") == 1 and gs.counters.get("lifelink") == 1
    assert g.power(gs) == 3 and g.toughness(gs) == 3 and g.has_kw(gs, "lifelink")
    assert not Game(me=seat(bf=["Swamp", "Island"], hand=["Unexpected Fangs"])).can("Cast Unexpected Fangs")


def test_a_fangs_lifelink_blocker_gains_its_life_in_the_same_combat_damage_event():
    """Combat damage is dealt simultaneously (510.2), and a lifelink source's damage gains its controller life as part
    of that event (702.15b), so the defender loses only if the life total the whole event leaves is 0 or less at the
    next state-based check (704.5a). At 2 life, I block one of two attacking 2/2 Guttersnipes with my own, 3/3 with
    lifelink from Unexpected Fangs: 2 - 2 + 3 = 3, and I am still in the game. D-74, fixed in the deviation batch
    (2026-12-28)."""
    g = Game(me=seat(bf=["Swamp", "Island", "Guttersnipe"], hand=["Unexpected Fangs"]),
             opp=seat(bf=["Guttersnipe", "Guttersnipe"]), life=(2, 20))
    mine = g.perm("Guttersnipe")
    g.cast("Cast Unexpected Fangs", mine)
    g.resolve()
    assert g.has_kw(mine, "lifelink") and g.power(mine) == 3
    unblocked, blocked = g.opp_perm("Guttersnipe"), g.opp_perm("Guttersnipe", n=1)
    g.state.active_idx = g.state.turn_player_idx = 1  # the opponent's combat; I defend
    g.state.attackers = [unblocked, blocked]
    g.state.blocked_by = {blocked: [mine]}
    combat_damage_step(g.state)
    assert g.me.life_total == 3
    assert g.state.turn_won is None and g.state.winner is None, "the defender survives the event as a whole"


# ---------------------------------------------------------------- Toxin Analysis
# "Target creature gains deathtouch and lifelink until end of turn. Investigate."  Instant {B}.
def test_toxin_analysis_keywords_until_eot_and_a_clue():
    g = Game(me=seat(bf=["Swamp", "Guttersnipe"], hand=["Toxin Analysis"]))
    assert g.can("Cast Toxin Analysis")
    gs = g.perm("Guttersnipe")
    g.cast("Cast Toxin Analysis", gs)
    g.resolve()
    assert g.has_kw(gs, "deathtouch") and g.has_kw(gs, "lifelink") and g.perm("Clue") is not None
    from game.effects.state_based import cleanup_step
    cleanup_step(g.state)
    assert not g.has_kw(gs, "deathtouch") and not g.has_kw(gs, "lifelink")
    assert not Game(me=seat(bf=["Swamp"], hand=["Toxin Analysis"])).can("Cast Toxin Analysis")


def test_clue_token_sacrifice_draws():
    g = Game(me=seat(bf=["Swamp", "Island", "Island", "Guttersnipe"], hand=["Toxin Analysis"], library=["Forest"]))
    g.cast("Cast Toxin Analysis", g.perm("Guttersnipe"), taps=["Tap Swamp"])
    g.resolve()
    assert g.can("Activate Clue (sac)")
    g.activate("Activate Clue (sac)")
    g.resolve()
    assert g.hand_names() == ["Forest"] and g.perm("Clue") is None


# ---------------------------------------------------------------- Vampire's Kiss
# "Target player loses 2 life and you gain 2 life. Create two Blood tokens."  Sorcery {1}{B}.
def test_vampires_kiss():
    g = Game(me=seat(bf=["Swamp", "Island"], hand=["Vampire's Kiss"]))
    assert g.can("Cast Vampire's Kiss")
    g.cast("Cast Vampire's Kiss", "Target: opponent")
    g.resolve()
    assert g.opp.life_total == 18 and g.me.life_total == 22 and len(g.perms("Blood")) == 2
    assert not Game(me=seat(bf=["Swamp", "Island"], hand=["Vampire's Kiss"]), phase=Phase.END).can("Cast Vampire's Kiss")


def test_vampires_kiss_targeting_myself_nets_zero():
    g = Game(me=seat(bf=["Swamp", "Island"], hand=["Vampire's Kiss"]))
    g.cast("Cast Vampire's Kiss", "Target: yourself")
    g.resolve()
    assert g.me.life_total == 20 and g.opp.life_total == 20


def test_blood_token_ability():
    """Blood: "{1}, {T}, Discard a card, Sacrifice this token: Draw a card." """
    g = Game(me=seat(bf=["Swamp", "Island", "Mountain"], hand=["Vampire's Kiss", "Plains"], library=["Forest"]))
    g.cast("Cast Vampire's Kiss", "Target: opponent", taps=["Tap Swamp", "Tap Island"])
    g.resolve()
    assert g.can("Activate Blood (sac)")
    g.activate("Activate Blood (sac)", "Choose: Plains")
    g.resolve()
    assert g.hand_names() == ["Forest"] and "Plains" in g.gy_names() and len(g.perms("Blood")) == 1


def test_blood_token_needs_a_card_to_discard():
    g = Game(me=seat(bf=["Swamp", "Island", "Mountain"], hand=["Vampire's Kiss"]))
    g.cast("Cast Vampire's Kiss", "Target: opponent", taps=["Tap Swamp", "Tap Island"])
    g.resolve()
    assert not g.can("Activate Blood (sac)")


# ---------------------------------------------------------------- Alms of the Vein
# "Target opponent loses 3 life and you gain 3 life. / Madness {B}"  Sorcery {2}{B}.
def test_alms_of_the_vein():
    g = Game(me=seat(bf=["Swamp", "Island", "Island"], hand=["Alms of the Vein"]))
    assert g.can("Cast Alms of the Vein")
    g.cast("Cast Alms of the Vein")
    g.resolve()
    assert g.opp.life_total == 17 and g.me.life_total == 23
    assert not Game(me=seat(bf=["Swamp", "Island", "Island"], hand=["Alms of the Vein"]), phase=Phase.END).can("Cast Alms of the Vein")


def test_alms_of_the_vein_madness_at_instant_speed():
    """Madness casts it when the madness trigger resolves, ignoring timing (702.35). (This
    test runs in main phase 1, so it does not exercise the timing exception.)"""
    g = Game(me=seat(bf=["Swamp", "Mountain"], hand=["Faithless Looting", "Alms of the Vein"], library=["Plains", "Plains"]))
    g.cast("Cast Faithless Looting", taps=["Tap Mountain"])
    g.resolve("Choose: Alms of the Vein", "Choose: Plains", "Cast (madness)")
    g.resolve()
    assert g.opp.life_total == 17 and g.me.life_total == 23 and "Alms of the Vein" in g.gy_names()


def test_alms_of_the_vein_madness_cast_is_one_spell_on_the_stack():
    """Cast with madness, it is one spell: the two players' passes resolve it, with no second stack object."""
    g = Game(me=seat(bf=["Swamp", "Mountain"], hand=["Faithless Looting", "Alms of the Vein"], library=["Plains", "Plains"]))
    g.cast("Cast Faithless Looting", taps=["Tap Mountain"])
    g.resolve("Choose: Alms of the Vein", "Choose: Plains")
    g.choose("Cast (madness)")
    g.pay()
    assert g.stack_names() == ["Alms of the Vein"]
    g.pass_()
    g.pass_()
    assert g.stack_names() == [] and g.opp.life_total == 17


def test_a_countered_madness_spell_goes_to_the_graveyard():
    """A spell cast from exile with madness and then countered goes to its owner's graveyard (701.6a), like any other."""
    g = Game(me=seat(bf=["Swamp", "Mountain"], hand=["Faithless Looting", "Alms of the Vein"], library=["Plains", "Plains"]),
             opp=seat(bf=["Island", "Island"], hand=["Counterspell"]))
    g.cast("Cast Faithless Looting", taps=["Tap Mountain"])
    g.resolve("Choose: Alms of the Vein", "Choose: Plains")
    g.choose("Cast (madness)")
    g.pay()
    g.pass_()
    g.cast("Cast Counterspell", g.state.stack[-1])
    g.resolve()
    assert g.opp.life_total == 20 and "Alms of the Vein" in g.gy_names() and g.exile_names() == []


# ---------------------------------------------------------------- Kitchen Imp
# "Flying, haste / Madness {B}"  {3}{B} 2/2.
def test_kitchen_imp_cast_and_madness():
    assert Game(me=seat(bf=["Swamp", "Island", "Island", "Island"], hand=["Kitchen Imp"])).can("Cast Kitchen Imp")
    assert not Game(me=seat(bf=["Island"] * 4, hand=["Kitchen Imp"])).can("Cast Kitchen Imp")
    g = Game(me=seat(bf=["Swamp", "Mountain"], hand=["Faithless Looting", "Kitchen Imp"], library=["Plains", "Plains"]))
    g.cast("Cast Faithless Looting", taps=["Tap Mountain"])
    g.resolve("Choose: Kitchen Imp", "Choose: Plains", "Cast (madness)")
    g.resolve()
    imp = g.perm("Kitchen Imp")
    from game.effects.stats import has_haste
    assert imp is not None and has_haste(g.state, imp) and g.has_kw(imp, "flying")


# ---------------------------------------------------------------- Balustrade Spy
# "Flying / When this creature enters, target player reveals cards from the top of their library until they reveal a
#  land card, then puts those cards into their graveyard."  {3}{B} 2/3.
def test_balustrade_spy_mills_to_first_land():
    g = Game(me=seat(bf=["Swamp", "Island", "Island", "Island"], hand=["Balustrade Spy"]),
             opp=seat(library=["Lightning Bolt", "Guttersnipe", "Forest", "Plains"]))
    assert g.can("Cast Balustrade Spy")
    g.cast("Cast Balustrade Spy")
    g.resolve("Target: opponent")
    assert g.gy_names(1) == ["Lightning Bolt", "Guttersnipe", "Forest"] and g.lib_names(1) == ["Plains"]


def test_balustrade_spy_no_land_mills_everything():
    g = Game(me=seat(bf=["Swamp", "Island", "Island", "Island"], hand=["Balustrade Spy"], library=["Lightning Bolt", "Guttersnipe"]))
    g.cast("Cast Balustrade Spy")
    g.resolve("Target: yourself")
    assert g.lib_names() == [] and sorted(g.gy_names()) == ["Guttersnipe", "Lightning Bolt"]


# ---------------------------------------------------------------- Lotleth Giant
# "Undergrowth — When this creature enters, it deals 1 damage to target opponent for each creature card in your graveyard."
def test_lotleth_giant():
    g = Game(me=seat(bf=["Swamp"] + ["Island"] * 6, hand=["Lotleth Giant"], gy=["Guttersnipe", "Kitchen Imp", "Lightning Bolt"]),
             opp=seat(gy=["Llanowar Elves"]))
    assert g.can("Cast Lotleth Giant")
    g.cast("Cast Lotleth Giant")
    g.resolve()
    assert g.opp.life_total == 18  # two creature cards in MY graveyard
    assert not Game(me=seat(bf=["Swamp"] + ["Island"] * 5, hand=["Lotleth Giant"])).can("Cast Lotleth Giant")


# ---------------------------------------------------------------- Mesmeric Fiend
# "When this creature enters, target opponent reveals their hand and you choose a nonland card from it. Exile that card.
#  / When this creature leaves the battlefield, return the exiled card to its owner's hand."  {1}{B} 1/1.
def test_mesmeric_fiend_exiles_nonland_and_returns_it():
    g = Game(me=seat(bf=["Swamp", "Island", "Mountain"], hand=["Mesmeric Fiend", "Lightning Bolt"]),
             opp=seat(hand=["Counterspell", "Forest"]))
    assert g.can("Cast Mesmeric Fiend")
    g.cast("Cast Mesmeric Fiend", taps=["Tap Swamp", "Tap Island"])
    g.resolve()
    cs = next(c for c in g.opp.hand if c.name == "Counterspell")
    forest = next(c for c in g.opp.hand if c.name == "Forest")
    assert g.can_target(cs) and not g.can_target(forest)
    g.pick(cs)
    g.resolve()
    assert g.hand_names(1) == ["Forest"]
    g.cast("Cast Lightning Bolt", g.perm("Mesmeric Fiend"))
    g.resolve()
    assert sorted(g.hand_names(1)) == ["Counterspell", "Forest"]


def test_mesmeric_fiend_card_is_in_exile_meanwhile():
    g = Game(me=seat(bf=["Swamp", "Island"], hand=["Mesmeric Fiend"]), opp=seat(hand=["Counterspell"]))
    g.cast("Cast Mesmeric Fiend")
    g.resolve(next(c for c in g.opp.hand if c.name == "Counterspell"))
    assert g.exile_names(1) == ["Counterspell"]


def test_mesmeric_fiend_put_into_a_library_still_returns_the_card():  # D-69
    """603.6c: its leaves ability triggers whatever zone it goes to, not only on death -- tucked by Deem Inferior, the
    Fiend still returns the card it exiled."""
    g = Game(me=seat(bf=["Swamp", "Mountain", "Island", "Mountain", "Mountain", "Mountain"],
                     hand=["Mesmeric Fiend", "Deem Inferior"]),
             opp=seat(hand=["Counterspell"]))
    g.cast("Cast Mesmeric Fiend", taps=["Tap Swamp", "Tap Mountain"])
    g.resolve(next(c for c in g.opp.hand if c.name == "Counterspell"))
    assert g.exile_names(1) == ["Counterspell"]
    g.cast("Cast Deem Inferior", g.perm("Mesmeric Fiend"))
    g.resolve("Tuck: bottom")
    assert g.hand_names(1) == ["Counterspell"] and g.exile_names(1) == [] and g.lib_names()[-1] == "Mesmeric Fiend"


def test_mesmeric_fiend_leaving_before_its_etb_resolves_exiles_forever():
    """The classic ordering: kill it in response to the ETB -- the leaves trigger resolves first (nothing to return),
    then the ETB exiles a card that never comes back."""
    g = Game(me=seat(bf=["Swamp", "Island", "Mountain"], hand=["Mesmeric Fiend", "Lightning Bolt"]),
             opp=seat(hand=["Counterspell"]))
    g.cast("Cast Mesmeric Fiend", taps=["Tap Swamp", "Tap Island"])
    g.pass_()
    g.pass_()  # Fiend resolves, ETB trigger goes on the stack
    assert g.perm("Mesmeric Fiend") is not None
    g.cast("Cast Lightning Bolt", g.perm("Mesmeric Fiend"))
    g.resolve(next(c for c in g.opp.hand if c.name == "Counterspell"))
    assert g.hand_names(1) == [] and g.perm("Mesmeric Fiend") is None


# ---------------------------------------------------------------- Gixian Infiltrator
# "Whenever you sacrifice another permanent, put a +1/+1 counter on this creature."  {1}{B} 2/1.
def test_gixian_infiltrator_counter_per_sacrifice_via_the_stack():
    g = Game(me=seat(bf=["Gixian Infiltrator", "Krark-Clan Shaman", "Great Furnace", "Seat of the Synod"]))
    gi = g.perm("Gixian Infiltrator")
    g.activate("Activate Krark-Clan Shaman (sweep)", g.perm("Great Furnace"))
    assert gi.counters.get("+1/+1", 0) == 0  # a triggered ability: nothing yet
    g.resolve()
    # the trigger resolves first (+1/+1 -> 3/2), then the sweep deals 1: it survives
    assert g.perm("Gixian Infiltrator") is gi and gi.counters.get("+1/+1") == 1


def test_gixian_infiltrator_not_for_itself_or_opponent_sacrifices():
    g = Game(me=seat(bf=["Gixian Infiltrator", "Swamp", "Island"], hand=["Fanatical Offering"]),
             opp=seat(bf=["Krark-Clan Shaman", "Great Furnace"]))
    g.cast("Cast Fanatical Offering", g.perm("Gixian Infiltrator"))
    g.resolve()
    assert g.perm("Gixian Infiltrator") is None


# ---------------------------------------------------------------- Fanatical Offering
# "As an additional cost to cast this spell, sacrifice an artifact or creature. / Draw two cards and create a Map token."
def test_fanatical_offering():
    assert not Game(me=seat(bf=["Swamp", "Island"], hand=["Fanatical Offering"])).can("Cast Fanatical Offering")
    assert not Game(me=seat(bf=["Swamp", "Island"], hand=["Fanatical Offering"]), opp=seat(bf=["Guttersnipe"])).can("Cast Fanatical Offering")
    g = Game(me=seat(bf=["Swamp", "Island", "Chromatic Star"], hand=["Fanatical Offering"], library=["Plains", "Forest", "Swamp"]),
             phase=Phase.END)
    assert g.can("Cast Fanatical Offering")
    g.cast("Cast Fanatical Offering", g.perm("Chromatic Star"), taps=["Tap Swamp", "Tap Island"])
    assert g.perm("Chromatic Star") is None and g.stack_names()[0] == "Fanatical Offering"  # paid as cast
    g.resolve()
    # Chromatic Star's own "draw a card" trigger + the two draws
    assert len(g.hand_names()) == 3 and g.perm("Map") is not None


def test_map_token_explore_land_goes_to_hand():
    """Map: "{1}, {T}, Sacrifice this token: Target creature you control explores. Activate only as a sorcery." Explore:
    reveal the top card; a land goes to hand, otherwise a +1/+1 counter and you may put the card in the graveyard."""
    g = Game(me=seat(bf=["Swamp", "Island", "Mountain", "Chromatic Star", "Llanowar Elves"], hand=["Fanatical Offering"],
                     library=["Plains", "Forest", "Lightning Bolt", "Swamp"]))
    g.cast("Cast Fanatical Offering", g.perm("Chromatic Star"), taps=["Tap Swamp", "Tap Island"])
    g.resolve()
    assert g.can("Activate Map (explore)")
    gs = g.perm("Llanowar Elves")
    g.activate("Activate Map (explore)", gs)
    g.resolve()
    # library top after 3 draws is Swamp: a land -> to hand
    assert "Swamp" in g.hand_names() and gs.counters.get("+1/+1", 0) == 0


# ---------------------------------------------------------------- Reckoner's Bargain
# "As an additional cost ..., sacrifice an artifact or creature. / You gain life equal to the sacrificed permanent's mana
#  value. Draw two cards."  Instant {1}{B}.
def test_reckoners_bargain_gains_mana_value():
    g = Game(me=seat(bf=["Swamp", "Island", "Guttersnipe"], hand=["Reckoner's Bargain"], library=["Plains", "Forest"]))
    assert g.can("Cast Reckoner's Bargain")
    g.cast("Cast Reckoner's Bargain", g.perm("Guttersnipe"))
    g.resolve()
    assert g.me.life_total == 23 and sorted(g.hand_names()) == ["Forest", "Plains"]
    assert not Game(me=seat(bf=["Swamp", "Island"], hand=["Reckoner's Bargain"])).can("Cast Reckoner's Bargain")


def test_reckoners_bargain_token_mana_value_zero():
    g = Game(me=seat(bf=["Swamp", "Island", "Mountain"], hand=["Reckoner's Bargain", "Voldaren Epicure"], library=["Plains", "Forest"]))
    g.cast("Cast Voldaren Epicure", taps=["Tap Mountain"])
    g.resolve()
    g.cast("Cast Reckoner's Bargain", g.perm("Blood"))
    g.resolve()
    assert g.me.life_total == 20


# ---------------------------------------------------------------- Eviscerator's Insight
# "As an additional cost ..., sacrifice an artifact or creature. / Draw two cards. / Flashback {4}{B}"  Instant {1}{B}.
def test_eviscerators_insight_and_flashback():
    g = Game(me=seat(bf=["Swamp", "Island", "Guttersnipe"], hand=["Eviscerator's Insight"], library=["Plains", "Forest"]))
    assert g.can("Cast Eviscerator's Insight")
    g.cast("Cast Eviscerator's Insight", g.perm("Guttersnipe"))
    g.resolve()
    assert sorted(g.hand_names()) == ["Forest", "Plains"] and "Eviscerator's Insight" in g.gy_names()
    g2 = Game(me=seat(bf=["Swamp"] + ["Island"] * 4 + ["Guttersnipe"], gy=["Eviscerator's Insight"], library=["Plains", "Forest"]))
    assert g2.can("Flashback Eviscerator's Insight")
    g2.cast("Flashback Eviscerator's Insight", g2.perm("Guttersnipe"))
    g2.resolve()
    assert sorted(g2.hand_names()) == ["Forest", "Plains"] and "Eviscerator's Insight" not in g2.gy_names()
    assert not Game(me=seat(bf=["Swamp"] + ["Island"] * 4, gy=["Eviscerator's Insight"])).can("Flashback Eviscerator's Insight")
    assert not Game(me=seat(bf=["Swamp"] + ["Island"] * 3 + ["Guttersnipe"], gy=["Eviscerator's Insight"])).can("Flashback Eviscerator's Insight")


def test_eviscerators_insight_flashback_exiled():
    g = Game(me=seat(bf=["Swamp"] + ["Island"] * 4 + ["Guttersnipe"], gy=["Eviscerator's Insight"]))
    g.cast("Flashback Eviscerator's Insight", g.perm("Guttersnipe"))
    g.resolve()
    assert g.exile_names() == ["Eviscerator's Insight"]


# ---------------------------------------------------------------- Dread Return
# "Return target creature card from your graveyard to the battlefield. / Flashback—Sacrifice three creatures."
def test_dread_return_hard_cast():
    assert not Game(me=seat(bf=["Swamp", "Swamp", "Island", "Island"], hand=["Dread Return"], gy=["Lightning Bolt"])).can("Cast Dread Return")
    assert not Game(me=seat(bf=["Swamp", "Swamp", "Island", "Island"], hand=["Dread Return"]), opp=seat(gy=["Guttersnipe"])).can("Cast Dread Return")
    assert not Game(me=seat(bf=["Swamp", "Island", "Island", "Island"], hand=["Dread Return"], gy=["Guttersnipe"])).can("Cast Dread Return")
    g = Game(me=seat(bf=["Swamp", "Swamp", "Island", "Island"], hand=["Dread Return"], gy=["Guttersnipe"]))
    assert g.can("Cast Dread Return")
    g.cast("Cast Dread Return", g.gy_card("Guttersnipe"))
    g.resolve()
    assert g.perm("Guttersnipe") is not None and g.gy_names() == ["Dread Return"]


def test_dread_return_flashback_sacrifice_three():
    g = Game(me=seat(bf=["Llanowar Elves", "Fyndhorn Elves", "Wellwisher"], gy=["Dread Return", "Guttersnipe"]))
    assert g.can("Flashback Dread Return")
    g.cast("Flashback Dread Return", g.gy_card("Guttersnipe"), g.perm("Llanowar Elves"), g.perm("Fyndhorn Elves"), g.perm("Wellwisher"))
    g.resolve()
    assert g.perm("Guttersnipe") is not None and g.perms("Llanowar Elves") == []
    assert not Game(me=seat(bf=["Llanowar Elves", "Fyndhorn Elves"], gy=["Dread Return", "Guttersnipe"])).can("Flashback Dread Return")
    assert not Game(me=seat(bf=["Llanowar Elves", "Fyndhorn Elves", "Wellwisher"], gy=["Dread Return", "Guttersnipe"]),
                    phase=Phase.END).can("Flashback Dread Return")


def test_dread_return_flashback_needs_a_target_before_the_sacrifice():
    """601.2c before 601.2h: the target is chosen before the sacrifice is paid, so with no creature card already in the
    graveyard there is no legal target and the spell can't be cast -- the creatures about to be sacrificed are not yet
    in the graveyard."""
    g = Game(me=seat(bf=["Llanowar Elves", "Fyndhorn Elves", "Wellwisher"], gy=["Dread Return"]))
    assert not g.can("Flashback Dread Return")


def test_dread_return_flashback_exiled():
    g = Game(me=seat(bf=["Llanowar Elves", "Fyndhorn Elves", "Wellwisher"], gy=["Dread Return", "Guttersnipe"]))
    g.cast("Flashback Dread Return", g.gy_card("Guttersnipe"), g.perm("Llanowar Elves"), g.perm("Fyndhorn Elves"), g.perm("Wellwisher"))
    g.resolve()
    assert g.exile_names() == ["Dread Return"]


# ---------------------------------------------------------------- Gurmag Angler
# "Delve"  {6}{B} 5/5.
def test_gurmag_angler_delve():
    gy = ["Plains", "Forest", "Island", "Lightning Bolt", "Guttersnipe", "Swamp"]
    assert Game(me=seat(bf=["Swamp"], gy=gy, hand=["Gurmag Angler"])).can("Cast Gurmag Angler")
    assert not Game(me=seat(bf=["Swamp"], gy=gy[:5], hand=["Gurmag Angler"])).can("Cast Gurmag Angler")
    assert not Game(me=seat(bf=["Island"], gy=gy + ["Plains"], hand=["Gurmag Angler"])).can("Cast Gurmag Angler")  # {B} can't be delved
    assert Game(me=seat(bf=["Swamp"] * 7, hand=["Gurmag Angler"])).can("Cast Gurmag Angler")  # delve 0
    g = Game(me=seat(bf=["Swamp", "Island", "Island"], gy=gy[:4], hand=["Gurmag Angler"]))
    g.cast("Cast Gurmag Angler", "Delve 4", *list(g.me.graveyard))
    g.resolve()
    assert g.perm("Gurmag Angler") is not None and g.gy_names() == []


def test_gurmag_angler_delved_cards_are_in_exile():
    g = Game(me=seat(bf=["Swamp"], gy=["Plains", "Forest", "Island", "Lightning Bolt", "Guttersnipe", "Swamp"], hand=["Gurmag Angler"]))
    g.cast("Cast Gurmag Angler", "Delve 6", *list(g.me.graveyard))
    g.resolve()
    assert len(g.exile_names()) == 6


def test_a_double_blocked_attacker_may_divide_its_damage_freely():
    """510.1c: an attacker blocked by two or more creatures assigns its combat damage "divided as its controller chooses
    among them", with no order and no rule that one blocker gets lethal damage before the next gets any. My Gurmag
    Angler (5/5), blocked by two 2/2 Guttersnipes, may put all 5 on the first and leave the second alive. D-80, fixed in
    the deviation batch (2026-12-28)."""
    g = Game(me=seat(bf=["Gurmag Angler"]), opp=seat(bf=["Guttersnipe", "Guttersnipe"]), phase=Phase.COMBAT_DAMAGE)
    angler, first, second = g.perm("Gurmag Angler"), g.opp_perm("Guttersnipe"), g.opp_perm("Guttersnipe", n=1)
    g.me.attackers = [angler]
    g.me.blocked_by = {angler: [first, second]}
    g.combat_damage()
    for _ in range(5):
        assert g.can_target(first) and g.can_target(second)
        g.pick(first)
    assert g.round_over and g.opp_perm("Guttersnipe") is second and second.damage_marked == 0
    assert angler.damage_marked == 4 and g.opp.life_total == 20


# ---------------------------------------------------------------- Blood Fountain
# "When this artifact enters, create a Blood token. / {3}{B}, {T}, Sacrifice this artifact: Return up to two target
#  creature cards from your graveyard to your hand."  Artifact {B}.
def test_blood_fountain_etb_blood_and_return_two():
    g = Game(me=seat(bf=["Swamp"], hand=["Blood Fountain"]))
    assert g.can("Cast Blood Fountain")
    g.cast("Cast Blood Fountain")
    g.resolve()
    assert g.perm("Blood") is not None
    g2 = Game(me=seat(bf=["Blood Fountain", "Swamp", "Island", "Island", "Island"], gy=["Guttersnipe", "Kitchen Imp", "Lightning Bolt"]))
    assert g2.can("Activate Blood Fountain (return)")
    g2.activate("Activate Blood Fountain (return)", g2.gy_card("Guttersnipe"), g2.gy_card("Kitchen Imp"))
    g2.resolve()
    assert sorted(g2.hand_names()) == ["Guttersnipe", "Kitchen Imp"] and sorted(g2.gy_names()) == ["Blood Fountain", "Lightning Bolt"]
    assert not Game(me=seat(bf=[("Blood Fountain", {"tapped": True}), "Swamp", "Island", "Island", "Island"])).can("Activate Blood Fountain (return)")
    assert not Game(me=seat(bf=["Blood Fountain", "Island", "Island", "Island", "Island"])).can("Activate Blood Fountain (return)")


def test_blood_fountain_up_to_two_zero_targets_allowed():
    g = Game(me=seat(bf=["Blood Fountain", "Swamp", "Island", "Island", "Island"]))
    assert g.can("Activate Blood Fountain (return)")


# ---------------------------------------------------------------- Refurbished Familiar
# "Affinity for artifacts / Flying / When this creature enters, each opponent discards a card. For each opponent who
#  can't, you draw a card."  Artifact Creature {3}{B} 2/1.
def test_refurbished_familiar_opponent_discards():
    g = Game(me=seat(bf=["Swamp", ("Great Furnace", {"tapped": True}), ("Seat of the Synod", {"tapped": True}), ("Vault of Whispers", {"tapped": True})],
                     hand=["Refurbished Familiar"]), opp=seat(hand=["Counterspell", "Forest"]))
    assert g.can("Cast Refurbished Familiar")  # 3 artifacts: {B}
    g.cast("Cast Refurbished Familiar")
    g.resolve()
    assert g.state.active_idx == 1  # the opponent chooses what to discard
    g.resolve("Choose: Forest")
    assert g.hand_names(1) == ["Counterspell"] and g.gy_names(1) == ["Forest"]


def test_refurbished_familiar_draw_if_opponent_cannot_discard():
    g = Game(me=seat(bf=["Swamp", "Island", "Island", "Island"], hand=["Refurbished Familiar"], library=["Plains"]))
    g.cast("Cast Refurbished Familiar")
    g.resolve()
    assert g.hand_names() == ["Plains"]
    assert not Game(me=seat(bf=["Swamp", "Island", "Island"], hand=["Refurbished Familiar"])).can("Cast Refurbished Familiar")


def test_map_token_explore_nonland_counter_and_may_mill():
    g = Game(me=seat(bf=["Swamp", "Island", "Mountain", "Chromatic Star", "Llanowar Elves"], hand=["Fanatical Offering"],
                     library=["Plains", "Forest", "Lightning Bolt", "Guttersnipe"]))
    g.cast("Cast Fanatical Offering", g.perm("Chromatic Star"), taps=["Tap Swamp", "Tap Island"])
    g.resolve()
    elf = g.perm("Llanowar Elves")
    g.activate("Activate Map (explore)", elf)
    g.resolve("Dispose (scry/surveil)")
    assert elf.counters.get("+1/+1") == 1 and "Guttersnipe" in g.gy_names()


def _with_map(phase=Phase.MAIN1, creature=True):
    from game.effects.tokens import MAP_TOKEN_CARD_DEF, create_token
    g = Game(me=seat(bf=["Island"] + (["Llanowar Elves"] if creature else [])), phase=phase, extra_names=["Fanatical Offering"])
    create_token(g.state, MAP_TOKEN_CARD_DEF)
    g._start_round()
    return g


def test_map_token_sorcery_speed():
    assert _with_map().can("Activate Map (explore)")
    assert not _with_map(phase=Phase.END).can("Activate Map (explore)")


def test_map_token_needs_a_creature_of_mine_to_target():
    """602.2b / 601.2c: an ability with a target can't be activated without a legal target."""
    assert not _with_map(creature=False).can("Activate Map (explore)")


@pytest.mark.parametrize("life", [3, 2, 1])
def test_vampires_kiss_on_yourself_is_judged_after_the_whole_spell(life):
    """"Target player loses 2 life and you gain 2 life": one effect, judged once it has finished (D-73, 704.5a), so a
    caster who goes to 0 or less and back above it has not lost."""
    g = Game(me=seat(bf=["Swamp", "Mountain"], hand=["Vampire's Kiss"]), life=(life, 20))
    g.cast("Cast Vampire's Kiss", "Target: yourself")
    g.resolve()
    assert g.me.life_total == life and g.state.winner is None and g.state.turn_won is None
    assert sum(p.card_def.name == "Blood" for p in g.me.battlefield) == 2


def test_vampires_kiss_still_kills_the_opponent():
    g = Game(me=seat(bf=["Swamp", "Mountain"], hand=["Vampire's Kiss"]), life=(20, 2))
    g.cast("Cast Vampire's Kiss", "Target: opponent")
    g.resolve()
    assert g.state.winner == 0 and g.me.life_total == 22
