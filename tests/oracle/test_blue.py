"""Blue cards against their oracle text (tests/oracle/data/scryfall_oracle.json). Per card: castable with the right
resources and a legal target / not castable without / the result. A test marked deviation("D-xx") fails while the
engine deviates (REPORT.md)."""
import pytest

from game.turn import Phase
from oracle.harness import Game, seat

XF = pytest.mark.deviation


# ---------------------------------------------------------------- Island / Seat of the Synod
@pytest.mark.parametrize("land", ["Island", "Seat of the Synod"])
def test_blue_land_taps_for_U(land):
    g = Game(me=seat(hand=[land]))
    g.do(f"Play land: {land}")
    g.do(f"Tap {land}")
    assert g.me.mana_pool == {"U": 1}


# ---------------------------------------------------------------- Counterspell
# "Counter target spell."  Instant {U}{U}.
def test_counterspell_needs_a_spell_target_and_UU():
    g = Game(me=seat(bf=["Island", "Island"], hand=["Counterspell"]))
    assert not g.can("Cast Counterspell")  # no spell on the stack
    g2 = Game(me=seat(bf=["Island", "Island"], hand=["Counterspell"]), opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]), active=1)
    g2.cast("Cast Lightning Bolt", "Target any: opponent")
    g2.pass_()
    assert g2.state.active_idx == 0 and g2.can("Cast Counterspell")
    g3 = Game(me=seat(bf=["Island", "Mountain"], hand=["Counterspell"]), opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]), active=1)
    g3.cast("Cast Lightning Bolt", "Target any: opponent")
    g3.pass_()
    assert not g3.can("Cast Counterspell")


def test_counterspell_counters_a_creature_spell_and_my_own_spell_is_a_legal_target():
    g = Game(me=seat(bf=["Island", "Island", "Mountain"], hand=["Counterspell", "Lightning Bolt"]))
    g.cast("Cast Lightning Bolt", "Target any: opponent", taps=["Tap Mountain"])
    assert g.can("Cast Counterspell")  # "target spell": my own spell counts
    g2 = Game(me=seat(bf=["Island", "Island"], hand=["Counterspell"]),
              opp=seat(bf=["Mountain", "Mountain", "Mountain"], hand=["Guttersnipe"]), active=1)
    g2.cast("Cast Guttersnipe")
    g2.pass_()
    g2.cast("Cast Counterspell", g2.state.stack[0])
    g2.resolve()
    assert g2.opp_perm("Guttersnipe") is None and "Guttersnipe" in g2.gy_names(1) and "Counterspell" in g2.gy_names()


def test_counterspell_fizzles_if_its_target_already_resolved_or_left():
    g = Game(me=seat(bf=["Island", "Island", "Island", "Island"], hand=["Counterspell", "Counterspell"]),
             opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]), active=1)
    g.cast("Cast Lightning Bolt", "Target any: opponent")
    g.pass_()
    bolt = g.state.stack[0]
    g.cast("Cast Counterspell", bolt)
    g.cast("Cast Counterspell", bolt)  # two counters on one spell: the second to resolve fizzles
    g.resolve()
    assert g.gy_names().count("Counterspell") == 2 and "Lightning Bolt" in g.gy_names(1) and g.me.life_total == 20


# ---------------------------------------------------------------- Dispel
# "Counter target instant spell."  Instant {U}.
def test_dispel_only_instants():
    g = Game(me=seat(bf=["Island"], hand=["Dispel"]), opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]), active=1)
    g.cast("Cast Lightning Bolt", "Target any: opponent")
    g.pass_()
    assert g.can("Cast Dispel")
    g.cast("Cast Dispel", g.state.stack[0])
    g.resolve()
    assert g.me.life_total == 20 and "Lightning Bolt" in g.gy_names(1)
    g2 = Game(me=seat(bf=["Island"], hand=["Dispel"]), opp=seat(bf=["Mountain"], hand=["Chain Lightning"]), active=1)
    g2.cast("Cast Chain Lightning", "Target any: opponent")
    g2.pass_()
    assert not g2.can("Cast Dispel")  # a sorcery is not an instant spell


# ---------------------------------------------------------------- Spell Pierce
# "Counter target noncreature spell unless its controller pays {2}."  Instant {U}.
def test_spell_pierce_targets_noncreature_only():
    g = Game(me=seat(bf=["Island"], hand=["Spell Pierce"]), opp=seat(bf=["Mountain"], hand=["Goblin Tomb Raider"]), active=1)
    g.cast("Cast Goblin Tomb Raider")
    g.pass_()
    assert not g.can("Cast Spell Pierce")


def test_spell_pierce_counters_unless_two_paid():
    g = Game(me=seat(bf=["Island"], hand=["Spell Pierce"]), opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]), active=1)
    g.cast("Cast Lightning Bolt", "Target any: opponent")
    g.pass_()
    g.cast("Cast Spell Pierce", g.state.stack[0])
    g.resolve()
    if g.pending is not None:  # the Bolt's controller can't pay {2}
        assert g.state.active_idx == 1 and "Pay (unless)" not in g.labels()
        g.resolve("Don't pay (unless)")
    assert g.me.life_total == 20 and "Lightning Bolt" in g.gy_names(1)


def test_spell_pierce_controller_pays_two_and_spell_resolves():
    g = Game(me=seat(bf=["Island"], hand=["Spell Pierce"]),
             opp=seat(bf=["Mountain", "Mountain", "Mountain"], hand=["Lightning Bolt"]), active=1)
    g.cast("Cast Lightning Bolt", "Target any: opponent", taps=["Tap Mountain"])
    g.pass_()
    g.cast("Cast Spell Pierce", g.state.stack[0])
    g.resolve()
    assert g.state.active_idx == 1 and "Pay (unless)" in g.labels()
    g.resolve("Pay (unless)")
    assert g.me.life_total == 17 and all(p.tapped for p in g.opp.battlefield)


# ---------------------------------------------------------------- Brainstorm
# "Draw three cards, then put two cards from your hand on top of your library in any order."  Instant {U}.
def test_brainstorm():
    g = Game(me=seat(bf=["Island"], hand=["Brainstorm", "Mountain"], library=["Swamp", "Forest", "Plains", "Island"]))
    assert g.can("Cast Brainstorm")
    g.cast("Cast Brainstorm")
    g.resolve("Choose: Mountain", "Choose: Swamp")
    assert sorted(g.hand_names()) == ["Forest", "Plains"]
    assert sorted(g.lib_names()[:2]) == ["Mountain", "Swamp"] and g.lib_names()[2] == "Island"
    assert not Game(me=seat(bf=["Mountain"], hand=["Brainstorm"])).can("Cast Brainstorm")
    assert Game(me=seat(bf=["Island"], hand=["Brainstorm"]), phase=Phase.END).can("Cast Brainstorm")


def test_brainstorm_order_is_the_casters_choice():
    """'in any order': the two cards go back in the order chosen."""
    for first, second in (("Mountain", "Swamp"), ("Swamp", "Mountain")):
        g = Game(me=seat(bf=["Island"], hand=["Brainstorm", "Mountain"], library=["Swamp", "Forest", "Plains", "Island"]))
        g.cast("Cast Brainstorm")
        g.resolve(f"Choose: {first}", f"Choose: {second}")
        tops = g.lib_names()[:2]
        assert set(tops) == {first, second}
        # whichever convention the engine uses, the two different orders must give two different libraries
        if first == "Mountain":
            order_a = tops
        else:
            assert tops != order_a


# ---------------------------------------------------------------- Ponder
# "Look at the top three cards of your library, then put them back in any order. You may shuffle. / Draw a card."
def test_ponder_castable_sorcery_only():
    assert Game(me=seat(bf=["Island"], hand=["Ponder"])).can("Cast Ponder")
    assert not Game(me=seat(bf=["Island"], hand=["Ponder"]), phase=Phase.END).can("Cast Ponder")


def test_ponder_reorder_then_draw():
    g = Game(me=seat(bf=["Island"], hand=["Ponder"], library=["Swamp", "Forest", "Plains", "Island"]))
    g.cast("Cast Ponder")
    g.resolve()
    assert g.pending is not None
    assert "Shuffle (Ponder)" in g.labels()
    # put them back: Plains on top
    g.resolve("Choose: Plains", "Choose: Swamp", "Choose: Forest")
    assert len(g.hand_names()) == 1 and g.hand_names()[0] in {"Plains", "Forest"}
    assert sorted(g.lib_names() + g.hand_names()) == sorted(["Swamp", "Forest", "Plains", "Island"])


def test_ponder_shuffle_then_draw():
    g = Game(me=seat(bf=["Island"], hand=["Ponder"], library=["Swamp", "Forest", "Plains", "Island"]))
    g.cast("Cast Ponder")
    g.resolve("Shuffle (Ponder)")
    assert len(g.hand_names()) == 1 and len(g.lib_names()) == 3


# ---------------------------------------------------------------- Mental Note
# "Mill two cards. / Draw a card."  Instant {U}.
def test_mental_note():
    g = Game(me=seat(bf=["Island"], hand=["Mental Note"], library=["Swamp", "Forest", "Plains"]))
    assert g.can("Cast Mental Note")
    g.cast("Cast Mental Note")
    g.resolve()
    assert sorted(g.gy_names()) == ["Forest", "Mental Note", "Swamp"] and g.hand_names() == ["Plains"]


# ---------------------------------------------------------------- Thought Scour
# "Target player mills two cards. / Draw a card."  Instant {U}.
def test_thought_scour_target_opponent_mills_i_draw():
    g = Game(me=seat(bf=["Island"], hand=["Thought Scour"], library=["Plains"]), opp=seat(library=["Swamp", "Forest", "Island"]))
    assert g.can("Cast Thought Scour")
    g.cast("Cast Thought Scour", "Target: opponent")
    g.resolve()
    assert sorted(g.gy_names(1)) == ["Forest", "Swamp"] and g.hand_names() == ["Plains"] and g.gy_names() == ["Thought Scour"]


def test_thought_scour_target_self():
    g = Game(me=seat(bf=["Island"], hand=["Thought Scour"], library=["Swamp", "Forest", "Plains"]))
    g.cast("Cast Thought Scour", "Target: yourself")
    g.resolve()
    assert sorted(g.gy_names()) == ["Forest", "Swamp", "Thought Scour"] and g.hand_names() == ["Plains"]


# ---------------------------------------------------------------- Lórien Revealed
# "Draw three cards. / Islandcycling {1}"  Sorcery {3}{U}{U}.
def test_lorien_revealed_cast():
    g = Game(me=seat(bf=["Island", "Island", "Mountain", "Mountain", "Mountain"], hand=["Lórien Revealed"], library=["Swamp", "Forest", "Plains"]))
    assert g.can("Cast Lórien Revealed")
    g.cast("Cast Lórien Revealed")
    g.resolve()
    assert sorted(g.hand_names()) == ["Forest", "Plains", "Swamp"]
    assert not Game(me=seat(bf=["Island", "Mountain", "Mountain", "Mountain", "Mountain"], hand=["Lórien Revealed"])).can("Cast Lórien Revealed")


def test_lorien_revealed_islandcycling_any_time_finds_island_cards():
    g = Game(me=seat(bf=["Mountain"], hand=["Lórien Revealed"], library=["Plains", "Ice Tunnel", "Island"]), phase=Phase.END)
    assert g.can("Cycle Lórien Revealed")  # cycling is instant speed
    g.activate("Cycle Lórien Revealed")
    g.resolve()
    assert "Lórien Revealed" in g.gy_names()
    assert "Choose: Ice Tunnel" in g.labels() and "Choose: Island" in g.labels() and "Choose: Plains" not in g.labels()
    g.resolve("Choose: Ice Tunnel")
    assert g.hand_names() == ["Ice Tunnel"]
    assert not Game(me=seat(hand=["Lórien Revealed"])).can("Cycle Lórien Revealed")


# ---------------------------------------------------------------- Deep Analysis
# "Target player draws two cards. / Flashback—{1}{U}, Pay 3 life."  Sorcery {3}{U}.
def test_deep_analysis_cast_target_player_draws_two():
    g = Game(me=seat(bf=["Island", "Mountain", "Mountain", "Mountain"], hand=["Deep Analysis"]), opp=seat(library=["Swamp", "Forest"]))
    assert g.can("Cast Deep Analysis")
    g.cast("Cast Deep Analysis", "Target: opponent")
    g.resolve()
    assert sorted(g.hand_names(1)) == ["Forest", "Swamp"] and g.gy_names() == ["Deep Analysis"]


def test_deep_analysis_flashback_costs_1U_and_3_life():
    g = Game(me=seat(bf=["Island", "Mountain"], gy=["Deep Analysis"], library=["Swamp", "Forest"]))
    assert g.can("Flashback Deep Analysis")
    g.cast("Flashback Deep Analysis", "Target: yourself")
    g.resolve()
    assert g.me.life_total == 17 and sorted(g.hand_names()) == ["Forest", "Swamp"] and "Deep Analysis" not in g.gy_names()
    assert not Game(me=seat(bf=["Island", "Mountain"], gy=["Deep Analysis"]), life=(2, 20)).can("Flashback Deep Analysis")
    assert Game(me=seat(bf=["Island", "Mountain"], gy=["Deep Analysis"]), life=(3, 20)).can("Flashback Deep Analysis")
    assert not Game(me=seat(bf=["Island", "Mountain"], gy=["Deep Analysis"]), phase=Phase.END).can("Flashback Deep Analysis")


def test_deep_analysis_flashback_is_exiled():
    g = Game(me=seat(bf=["Island", "Mountain"], gy=["Deep Analysis"]))
    g.cast("Flashback Deep Analysis", "Target: yourself")
    g.resolve()
    assert g.exile_names() == ["Deep Analysis"]


# ---------------------------------------------------------------- Abandon Attachments
# "You may discard a card. If you do, draw two cards."  Instant {1}{U/R} (AUTHORIZED: {1}{U}).
def test_abandon_attachments():
    g = Game(me=seat(bf=["Island", "Mountain"], hand=["Abandon Attachments", "Plains"], library=["Swamp", "Forest"]))
    assert g.can("Cast Abandon Attachments")
    g.cast("Cast Abandon Attachments")
    g.resolve("Choose: Plains")
    assert sorted(g.hand_names()) == ["Forest", "Swamp"]
    g2 = Game(me=seat(bf=["Island", "Mountain"], hand=["Abandon Attachments", "Plains"]))
    g2.cast("Cast Abandon Attachments")
    g2.resolve("Decline (discard)")
    assert g2.hand_names() == ["Plains"]
    assert not Game(me=seat(bf=["Mountain", "Mountain"], hand=["Abandon Attachments"])).can("Cast Abandon Attachments")  # authorized {1}{U}


# ---------------------------------------------------------------- Thoughtcast
# "Affinity for artifacts / Draw two cards."  Sorcery {4}{U}.
T = {"tapped": True}  # artifact lands also make mana: tap them so only the affinity count matters


def test_thoughtcast_affinity():
    # 4 artifacts: costs {U}
    g = Game(me=seat(bf=["Island", ("Seat of the Synod", T), ("Great Furnace", T), ("Vault of Whispers", T), "Chromatic Star"],
                     hand=["Thoughtcast"], library=["Swamp", "Forest"]))
    assert g.can("Cast Thoughtcast")
    g.cast("Cast Thoughtcast")
    g.resolve()
    assert sorted(g.hand_names()) == ["Forest", "Swamp"]
    # 3 artifacts: {1}{U}, one land is not enough
    assert not Game(me=seat(bf=["Island", ("Great Furnace", T), ("Vault of Whispers", T), "Chromatic Star"], hand=["Thoughtcast"])).can("Cast Thoughtcast")
    # the opponent's artifacts don't count
    assert not Game(me=seat(bf=["Island"], hand=["Thoughtcast"]), opp=seat(bf=["Great Furnace"] * 4)).can("Cast Thoughtcast")
    assert not Game(me=seat(bf=["Island", ("Seat of the Synod", T), ("Great Furnace", T), ("Vault of Whispers", T), "Chromatic Star"],
                        hand=["Thoughtcast"]), phase=Phase.END).can("Cast Thoughtcast")


# ---------------------------------------------------------------- Utrom Monitor
# "Affinity for artifacts / Flying"  Artifact Creature {4}{U} 3/3.
def test_utrom_monitor_affinity():
    assert Game(me=seat(bf=["Island", ("Seat of the Synod", T), ("Great Furnace", T), ("Vault of Whispers", T), "Chromatic Star"],
                        hand=["Utrom Monitor"])).can("Cast Utrom Monitor")
    assert not Game(me=seat(bf=["Island", ("Great Furnace", T), ("Vault of Whispers", T), "Chromatic Star"], hand=["Utrom Monitor"])).can("Cast Utrom Monitor")


def test_utrom_monitor_affinity_counts_robot_token():
    g = Game(me=seat(bf=["Island", "Island", "Island", "Island", ("Seat of the Synod", T), ("Great Furnace", T), ("Vault of Whispers", T),
                         "Melded Moxite"], hand=["Utrom Monitor"]))
    g.activate("Activate Melded Moxite (sac)")
    g.resolve()  # Moxite gone, Robot in: still 4 artifacts -> {U}, with one Island left
    assert g.can("Cast Utrom Monitor")


def test_utrom_monitor_affinity_counts_artifact_creature_golem():
    assert Game(me=seat(bf=["Island", ("Seat of the Synod", T), ("Great Furnace", T), ("Vault of Whispers", T), "Boulderbranch Golem"],
                        hand=["Utrom Monitor"])).can("Cast Utrom Monitor")


# ---------------------------------------------------------------- Tolarian Terror
# "This spell costs {1} less to cast for each instant and sorcery card in your graveyard. / Ward {2}"  {6}{U} 5/5.
def test_tolarian_terror_cost_reduction():
    gy = ["Lightning Bolt", "Ponder", "Counterspell", "Brainstorm", "Mental Note", "Chain Lightning"]
    assert Game(me=seat(bf=["Island"], gy=gy, hand=["Tolarian Terror"])).can("Cast Tolarian Terror")
    assert not Game(me=seat(bf=["Island"], gy=gy[:5], hand=["Tolarian Terror"])).can("Cast Tolarian Terror")
    assert not Game(me=seat(bf=["Island"], gy=gy[:5] + ["Island"], hand=["Tolarian Terror"])).can("Cast Tolarian Terror")  # a land doesn't count
    assert not Game(me=seat(bf=["Island"], hand=["Tolarian Terror"]), opp=seat(gy=gy)).can("Cast Tolarian Terror")  # your graveyard
    assert not Game(me=seat(bf=["Mountain"], gy=gy + ["Ponder"], hand=["Tolarian Terror"])).can("Cast Tolarian Terror")  # {U} is never reduced


def test_tolarian_terror_sagu_wildling_is_not_a_sorcery_card():
    gy = ["Lightning Bolt", "Ponder", "Counterspell", "Brainstorm", "Mental Note", "Sagu Wildling"]
    assert not Game(me=seat(bf=["Island"], gy=gy, hand=["Tolarian Terror"])).can("Cast Tolarian Terror")


def test_tolarian_terror_ward_counters_unpaid_targeting():
    g = Game(me=seat(bf=["Tolarian Terror"]), opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]), active=1)
    g.cast("Cast Lightning Bolt", g.perm("Tolarian Terror"))
    g.resolve()
    if g.pending is not None:
        assert "Pay (unless)" not in g.labels()  # the opponent has no mana left for {2}
        g.resolve("Don't pay (unless)")
    assert g.perm("Tolarian Terror").damage_marked == 0 and "Lightning Bolt" in g.gy_names(1)


def test_tolarian_terror_ward_paid_spell_resolves():
    g = Game(me=seat(bf=["Tolarian Terror"]), opp=seat(bf=["Mountain", "Mountain", "Mountain"], hand=["Lightning Bolt"]), active=1)
    g.cast("Cast Lightning Bolt", g.perm("Tolarian Terror"), taps=["Tap Mountain"])
    g.resolve()
    assert "Pay (unless)" in g.labels()
    g.resolve("Pay (unless)")
    assert g.perm("Tolarian Terror").damage_marked == 3


def test_ward_counters_an_ability_and_its_source_stays_put():  # D-57
    """701.6a: a countered ability just leaves the stack; only a countered spell goes to the graveyard."""
    g = Game(me=seat(bf=["Tolarian Terror"]), opp=seat(bf=["Quirion Ranger", "Forest"]), active=1)
    g.activate("Activate Quirion Ranger (untap)", g.perm("Tolarian Terror"), g.opp_perm("Forest"))
    g.resolve("Don't pay (unless)")
    assert not g.state.stack and g.opp_perm("Quirion Ranger") is not None and g.gy_names(1) == []
    assert g.hand_names(1) == ["Forest"]  # the cost stays paid


def test_ward_counters_the_spell_that_targeted_not_a_trigger_above_it():  # D-58
    """Ward counters "it", the spell that targeted. Guttersnipe's cast trigger (the active player's) goes on the stack
    above the Bolt and below the ward trigger (APNAP, 603.3b), so the ward trigger's top-of-stack neighbour is not it."""
    g = Game(me=seat(bf=["Tolarian Terror"]), opp=seat(bf=["Guttersnipe", "Mountain"], hand=["Lightning Bolt"]), active=1)
    g.cast("Cast Lightning Bolt", g.perm("Tolarian Terror"))
    g.resolve("Don't pay (unless)")
    assert g.perm("Tolarian Terror").damage_marked == 0 and g.gy_names(1) == ["Lightning Bolt"]
    assert g.me.life_total == 18 and g.opp_perm("Guttersnipe") is not None  # the Guttersnipe trigger resolves


def test_tolarian_terror_ward_does_not_trigger_on_my_own_spells():
    g = Game(me=seat(bf=["Tolarian Terror", "Mountain"], hand=["Lightning Bolt"]))
    g.cast("Cast Lightning Bolt", g.perm("Tolarian Terror"))
    g.resolve()
    assert g.perm("Tolarian Terror").damage_marked == 3


# ---------------------------------------------------------------- Cryptic Serpent
# "This spell costs {1} less to cast for each instant and sorcery card in your graveyard."  {5}{U}{U} 6/5.
def test_cryptic_serpent_cost_reduction():
    gy = ["Lightning Bolt", "Ponder", "Counterspell", "Brainstorm", "Mental Note"]
    assert Game(me=seat(bf=["Island", "Island"], gy=gy, hand=["Cryptic Serpent"])).can("Cast Cryptic Serpent")
    assert not Game(me=seat(bf=["Island", "Island"], gy=gy[:4], hand=["Cryptic Serpent"])).can("Cast Cryptic Serpent")
    assert not Game(me=seat(bf=["Island", "Mountain"], gy=gy + ["Ponder"], hand=["Cryptic Serpent"])).can("Cast Cryptic Serpent")


# ---------------------------------------------------------------- Deem Inferior
# "This spell costs {1} less to cast for each card you've drawn this turn. / The owner of target nonland permanent puts
#  it into their library second from the top or on the bottom."  Sorcery {3}{U}.
def test_deem_inferior_needs_nonland_target_and_reduction():
    assert not Game(me=seat(bf=["Island", "Mountain", "Mountain", "Mountain"], hand=["Deem Inferior"]), opp=seat(bf=["Island"])).can("Cast Deem Inferior")
    assert Game(me=seat(bf=["Island", "Mountain", "Mountain", "Mountain"], hand=["Deem Inferior"]), opp=seat(bf=["Guttersnipe"])).can("Cast Deem Inferior")
    g = Game(me=seat(bf=["Island", "Mountain"], hand=["Deem Inferior"]), opp=seat(bf=["Guttersnipe"]))
    assert not g.can("Cast Deem Inferior")
    g.me.cards_drawn_this_turn = 2
    assert g.can("Cast Deem Inferior")
    assert not Game(me=seat(bf=["Island", "Mountain", "Mountain", "Mountain"], hand=["Deem Inferior"]), opp=seat(bf=["Gladecover Scout"])).can("Cast Deem Inferior")  # hexproof


def test_deem_inferior_owner_chooses_second_from_top():
    g = Game(me=seat(bf=["Island", "Mountain", "Mountain", "Mountain"], hand=["Deem Inferior"]),
             opp=seat(bf=["Guttersnipe"], library=["Swamp", "Forest"]))
    g.cast("Cast Deem Inferior", g.opp_perm("Guttersnipe"))
    g.resolve()
    assert g.state.active_idx == 1, "the permanent's owner chooses top-2 or bottom"
    g.resolve("Tuck: 2nd from top")
    assert g.lib_names(1) == ["Swamp", "Guttersnipe", "Forest"]


def test_deem_inferior_bottom():
    g = Game(me=seat(bf=["Island", "Mountain", "Mountain", "Mountain"], hand=["Deem Inferior"]),
             opp=seat(bf=["Guttersnipe"], library=["Swamp", "Forest"]))
    g.cast("Cast Deem Inferior", g.opp_perm("Guttersnipe"))
    g.resolve("Tuck: bottom")
    assert g.lib_names(1) == ["Swamp", "Forest", "Guttersnipe"]


def test_deem_inferior_puts_rancor_into_the_library_where_it_stays():  # D-69's other half
    """Rancor returns only when "put into a graveyard from the battlefield"; put into a library, it stays there."""
    g = Game(me=seat(bf=["Forest", "Llanowar Elves", "Island", "Mountain", "Mountain", "Mountain"],
                     hand=["Rancor", "Deem Inferior"], library=["Swamp"]))
    g.cast("Cast Rancor", g.perm("Llanowar Elves"))
    g.resolve()
    g.cast("Cast Deem Inferior", g.perm("Rancor"))
    g.resolve("Tuck: bottom")
    assert g.lib_names() == ["Swamp", "Rancor"] and "Rancor" not in g.hand_names() and g.stack_names() == []


def test_deem_inferior_token_ceases_to_exist():
    """111.7/704.5d: a token put into a library ceases to exist."""
    g = Game(me=seat(bf=["Island", "Mountain", "Mountain", "Mountain"], hand=["Deem Inferior"]),
             opp=seat(bf=["Mountain"], hand=["Rally at the Hornburg"], library=["Swamp", "Forest"]))
    g.state.players[1].battlefield.clear()
    from game.effects.tokens import create_token, HUMAN_SOLDIER_TOKEN_CARD_DEF
    g.state.active_idx = 1
    create_token(g.state, HUMAN_SOLDIER_TOKEN_CARD_DEF)
    g.state.active_idx = 0
    g._start_round()
    g.cast("Cast Deem Inferior", g.opp_perm("Human Soldier"))
    g.resolve()  # no "2nd from top or bottom" choice: the token is gone either way
    assert g.lib_names(1) == ["Swamp", "Forest"] and g.opp_perm("Human Soldier") is None


# ---------------------------------------------------------------- Sleep of the Dead
# "Tap target creature. It doesn't untap during its controller's next untap step. / Escape—{2}{U}, Exile three other
#  cards from your graveyard."  Sorcery {U}.
def test_sleep_of_the_dead_taps_and_skips_next_untap():
    g = Game(me=seat(bf=["Island"], hand=["Sleep of the Dead"]), opp=seat(bf=["Guttersnipe"]))
    assert g.can("Cast Sleep of the Dead")
    gs = g.opp_perm("Guttersnipe")
    g.cast("Cast Sleep of the Dead", gs)
    g.resolve()
    assert gs.tapped
    g.give_turn_to(1, phase=Phase.UNTAP)
    g.state.active_idx = 1
    from game.turn import untap_step
    untap_step(g.state)
    assert gs.tapped
    untap_step(g.state)  # the untap step after that
    assert not gs.tapped
    assert not Game(me=seat(bf=["Island"], hand=["Sleep of the Dead"])).can("Cast Sleep of the Dead")  # no creature


def test_sleep_of_the_dead_escape_cost_and_availability():
    gy = ["Sleep of the Dead", "Swamp", "Forest", "Plains"]
    assert Game(me=seat(bf=["Island", "Mountain", "Mountain"], gy=gy), opp=seat(bf=["Guttersnipe"])).can("Escape Sleep of the Dead")
    assert not Game(me=seat(bf=["Island", "Mountain", "Mountain"], gy=gy[:3]), opp=seat(bf=["Guttersnipe"])).can("Escape Sleep of the Dead")
    assert not Game(me=seat(bf=["Island", "Mountain"], gy=gy), opp=seat(bf=["Guttersnipe"])).can("Escape Sleep of the Dead")
    assert not Game(me=seat(bf=["Island", "Mountain", "Mountain"], gy=gy), opp=seat(bf=["Guttersnipe"]), phase=Phase.END).can("Escape Sleep of the Dead")


def _escape_sleep():
    g = Game(me=seat(bf=["Island", "Mountain", "Mountain"], gy=["Sleep of the Dead", "Swamp", "Forest", "Plains"]),
             opp=seat(bf=["Guttersnipe"]))
    gy = g.me.graveyard
    others = [c for c in gy if c.name != "Sleep of the Dead"]
    g.cast("Escape Sleep of the Dead", g.opp_perm("Guttersnipe"), *others)
    g.resolve()
    return g


def test_sleep_of_the_dead_escape_taps_target():
    g = _escape_sleep()
    assert g.opp_perm("Guttersnipe").tapped and g.gy_names() in (["Sleep of the Dead"], [])


def test_sleep_of_the_dead_escaped_returns_to_graveyard_and_cost_cards_are_in_exile():
    """An escaped instant/sorcery goes to the graveyard as usual (only 'escapes with' permanents and flashback-like
    riders change that); the three cards are exiled (702.138)."""
    g = _escape_sleep()
    assert g.gy_names() == ["Sleep of the Dead"]
    assert sorted(g.exile_names()) == ["Forest", "Plains", "Swamp"]


# ---------------------------------------------------------------- Delver of Secrets
# "At the beginning of your upkeep, look at the top card of your library. You may reveal that card. If an instant or
#  sorcery card is revealed this way, transform this creature."  // Insectile Aberration 3/2 Flying.
def test_delver_transforms_on_instant_or_sorcery():
    g = Game(me=seat(bf=["Delver of Secrets"], library=["Lightning Bolt", "Plains"]))
    g.enter_phase(Phase.UPKEEP)
    g.resolve("Reveal top card")
    d = g.me.battlefield[0]
    assert d.card_def.name == "Insectile Aberration" and g.power(d) == 3 and g.toughness(d) == 2 and g.has_kw(d, "flying")
    assert g.lib_names() == ["Lightning Bolt", "Plains"]  # the card stays on top


def test_delver_may_decline_to_reveal():
    g = Game(me=seat(bf=["Delver of Secrets"], library=["Lightning Bolt"]))
    g.enter_phase(Phase.UPKEEP)
    g.resolve("Don't reveal top card")
    assert g.me.battlefield[0].card_def.name == "Delver of Secrets"


def test_delver_may_reveal_a_land_and_does_not_transform():  # D-67
    """"You may reveal that card" holds whatever the card is; only an instant or sorcery revealed this way transforms
    Delver. The engine used to offer the reveal only on an instant or sorcery."""
    g = Game(me=seat(bf=["Delver of Secrets"], library=["Plains", "Lightning Bolt"]))
    g.state.event_log = []
    g.enter_phase(Phase.UPKEEP)
    g.resolve()
    assert g.pending == "may_reveal" and {"Reveal top card", "Don't reveal top card"} <= set(g.labels())
    g.resolve("Reveal top card")
    assert g.me.battlefield[0].card_def.name == "Delver of Secrets" and g.lib_names() == ["Plains", "Lightning Bolt"]
    assert [e["card"] for e in g.state.event_log if e["kind"] == "reveal"] == ["Plains"]


def test_delver_only_on_its_controllers_upkeep():
    g = Game(me=seat(bf=["Delver of Secrets"], library=["Lightning Bolt"]), active=1)
    g.enter_phase(Phase.UPKEEP)
    g.resolve()
    assert g.pending is None and g.me.battlefield[0].card_def.name == "Delver of Secrets"


def test_transformed_delver_returns_as_front_face_to_graveyard():
    g = Game(me=seat(bf=["Delver of Secrets"], library=["Lightning Bolt"]), opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]))
    g.enter_phase(Phase.UPKEEP)
    g.resolve("Reveal top card")
    g.set_phase(Phase.MAIN1)
    g.give_turn_to(1)
    g.cast("Cast Lightning Bolt", g.state.players[0].battlefield[0])
    g.resolve()
    assert g.gy_names() == ["Delver of Secrets"]


def test_insectile_aberration_has_no_upkeep_trigger():  # D-56
    """The back face is only "Flying" (712.8e): a transformed Delver doesn't trigger at the next upkeep, and so still
    dies as Delver of Secrets."""
    g = Game(me=seat(bf=["Delver of Secrets"], library=["Lightning Bolt", "Brainstorm"]),
             opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]))
    g.enter_phase(Phase.UPKEEP)
    g.resolve("Reveal top card")
    g.enter_phase(Phase.UPKEEP)
    assert g.pending is None and not g.state.stack and not g.state.trigger_queue
    g.set_phase(Phase.MAIN1)
    g.give_turn_to(1)
    g.cast("Cast Lightning Bolt", g.state.players[0].battlefield[0])
    g.resolve()
    assert g.gy_names() == ["Delver of Secrets"]


# ---------------------------------------------------------------- Murmuring Mystic
# "Whenever you cast an instant or sorcery spell, create a 1/1 blue Bird Illusion creature token with flying."
def test_murmuring_mystic_makes_a_bird_per_instant_or_sorcery():
    g = Game(me=seat(bf=["Murmuring Mystic", "Mountain", "Island"], hand=["Lightning Bolt", "Mental Note"]))
    g.cast("Cast Lightning Bolt", "Target any: opponent", taps=["Tap Mountain"])
    g.cast("Cast Mental Note")
    g.resolve()
    birds = g.perms("Bird Illusion")
    assert len(birds) == 2 and all(g.power(b) == 1 and g.toughness(b) == 1 and g.has_kw(b, "flying") for b in birds)


def test_murmuring_mystic_not_for_creature_or_opponent_spells():
    g = Game(me=seat(bf=["Murmuring Mystic", "Mountain"], hand=["Goblin Tomb Raider"]), opp=seat(bf=["Mountain"], hand=["Lightning Bolt"]))
    g.cast("Cast Goblin Tomb Raider")
    g.resolve()
    g.give_turn_to(1)
    g.cast("Cast Lightning Bolt", "Target any: opponent")
    g.resolve()
    assert g.perms("Bird Illusion") == []


# ---------------------------------------------------------------- Sewer-veillance Cam
# "Flash / When this artifact enters or leaves the battlefield, you may tap or untap target creature. / {3}{U},
#  Sacrifice this artifact: Draw two cards."  Artifact {U}.
def test_sewer_cam_flash():
    assert Game(me=seat(bf=["Island"], hand=["Sewer-veillance Cam"]), phase=Phase.END).can("Cast Sewer-veillance Cam")
    assert not Game(me=seat(bf=["Mountain"], hand=["Sewer-veillance Cam"])).can("Cast Sewer-veillance Cam")


def test_sewer_cam_etb_tap_target_creature():
    g = Game(me=seat(bf=["Island"], hand=["Sewer-veillance Cam"]), opp=seat(bf=["Guttersnipe"]))
    g.cast("Cast Sewer-veillance Cam")
    g.resolve(g.opp_perm("Guttersnipe"), "Toggle target (tap or untap)")
    assert g.opp_perm("Guttersnipe").tapped


def test_sewer_cam_etb_untap_my_creature():
    g = Game(me=seat(bf=["Island", ("Guttersnipe", {"tapped": True})], hand=["Sewer-veillance Cam"]))
    g.cast("Cast Sewer-veillance Cam")
    g.resolve(g.perm("Guttersnipe"), "Toggle target (tap or untap)")
    assert not g.perm("Guttersnipe").tapped


def test_sewer_cam_must_target_but_may_leave_the_target_as_it_is():  # D-70
    """"You may tap or untap target creature": with a creature to target, one is targeted as the trigger goes on the
    stack (601.2c, 603.3d) -- "may" is no "up to one" -- and whether to tap or untap it is chosen as it resolves
    (608.2d), where leaving it as it is stays open."""
    g = Game(me=seat(bf=["Island"], hand=["Sewer-veillance Cam"]), opp=seat(bf=["Guttersnipe"]))
    g.cast("Cast Sewer-veillance Cam")
    g.resolve()
    assert g.pending == "choose_any_target" and not g.can("Choose no target")
    g.pick(g.opp_perm("Guttersnipe"))
    assert g.stack_names() == ["Sewer-veillance Cam"]  # the trigger waits on the stack, its target chosen
    g.resolve()
    assert g.pending == "may_tap_or_untap" and {"Toggle target (tap or untap)", "Leave target as it is"} <= set(g.labels())
    g.resolve("Leave target as it is")
    assert not g.opp_perm("Guttersnipe").tapped and g.stack_names() == []


def test_sewer_cam_with_no_creature_to_target_its_trigger_leaves_the_stack():  # D-70
    """603.3d: with no creature to target, the trigger is removed from the stack -- nothing waits there."""
    g = Game(me=seat(bf=["Island"], hand=["Sewer-veillance Cam"]))
    g.cast("Cast Sewer-veillance Cam")
    g.pass_()
    g.pass_()  # the Cam resolves; its trigger finds no creature
    assert g.perm("Sewer-veillance Cam") is not None and g.pending is None and g.stack_names() == []


def test_sewer_cam_exiled_still_triggers():  # D-69
    """603.6c: "leaves the battlefield" is any zone -- exiled by Masked Vandal, the Cam's trigger still targets and may
    tap a creature."""
    g = Game(me=seat(bf=["Forest", "Island"], hand=["Masked Vandal"], gy=["Guttersnipe"]),
             opp=seat(bf=["Sewer-veillance Cam"]))
    g.cast("Cast Masked Vandal")
    g.resolve(g.opp_perm("Sewer-veillance Cam"), g.gy_card("Guttersnipe"))
    assert g.exile_names(1) == ["Sewer-veillance Cam"] and g.pending == "choose_any_target"
    g.resolve(g.perm("Masked Vandal"), "Toggle target (tap or untap)")
    assert g.perm("Masked Vandal").tapped


def test_sewer_cam_sac_draws_two_and_ltb_trigger():
    g = Game(me=seat(bf=["Sewer-veillance Cam", "Island", "Mountain", "Mountain", "Mountain"], library=["Swamp", "Forest"]),
             opp=seat(bf=["Guttersnipe"]))
    assert g.can("Activate Sewer-veillance Cam (draw)")
    g.activate("Activate Sewer-veillance Cam (draw)")
    assert g.perm("Sewer-veillance Cam") is None
    g.resolve(g.opp_perm("Guttersnipe"), "Toggle target (tap or untap)")
    assert sorted(g.hand_names()) == ["Forest", "Swamp"] and g.opp_perm("Guttersnipe").tapped
    assert not Game(me=seat(bf=["Sewer-veillance Cam", "Island", "Mountain", "Mountain"])).can("Activate Sewer-veillance Cam (draw)")
