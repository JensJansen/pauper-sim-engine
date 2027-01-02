"""Per-card record scenarios, payments (owner, 2026-12-25: payments fold into what they pay for).

A cast's or ability's paid_with lists exactly what paid for it, as sorted (name, slot, owner) refs: every permanent
whose mana ability made mana the payment spent, whether that tapped it (lands, mana creatures), sacrificed it (a
Treasure) or neither (Wall of Roots' counter), with what that ability's own cost tapped or sacrificed (Saruli
Caretaker's creature, a Chromatic Star) and what made a filter's spent mana; an ability's own {T}; a permanent
sacrificed, returned or exiled as a cost; a permanent another's cost tapped. None of them gets a mana or tap event,
but a permanent that left keeps its move and one another's cost tapped its tap, reason cost. A mana ability whose mana
the payment didn't spend (it floats) is a mana event, stored as the payment closes; of equal mana, the earliest the
payment made is taken as spent, and mana floated before it is never in a paid_with. A payment asked for while
something resolves (pay_unless) is a "pay" choice: paid, with its own paid_with; declined, with none."""
import pytest

from game import resolution, scenario as S
from game.effects.stack import resolve_top_of_stack
from game.effects.state_based import check_state_based_actions
from game.effects.tokens import TREASURE_TOKEN_CARD_DEF, create_token
from support.record_scenes import ability, act, board, cast, check, enter, ev, move, pay, resolve, rows


def test_a_land_tapped_for_a_spell_is_its_paid_with():
    st = board(S.seat(hand=["Lightning Bolt"], bf=["Mountain"]))
    table = rows("Lightning Bolt", "Mountain")
    act(st, table, "Cast Lightning Bolt")
    resolution.execute_choose_any_target_player(st, 1)
    act(st, table, "Tap Mountain")
    pay(st)
    check(st, [cast("Lightning Bolt", 0, targets=[("player", 1)], paid_with=[("Mountain", 1, 0)])])


def test_a_mana_creature_and_a_treasure_pay_for_a_creature_spell():
    st = board(S.seat(hand=["Masked Vandal"], bf=["Llanowar Elves"]))
    create_token(st, TREASURE_TOKEN_CARD_DEF)
    table = rows("Masked Vandal", "Llanowar Elves")
    act(st, table, "Cast Masked Vandal")
    act(st, table, "Tap Llanowar Elves")
    act(st, table, "Tap Treasure for G")
    pay(st)
    check(st, [
        enter("Treasure", 0, None),
        move("Treasure", 0, "battlefield", None, "sacrifice", slot=1),
        cast("Masked Vandal", 0, paid_with=[("Llanowar Elves", 1, 0), ("Treasure", 1, 0)]),
    ])


def test_wall_of_roots_pays_untapped_and_its_counter_shows_in_its_stats():
    """Its mana ability puts a -0/-1 counter on it instead of tapping it: in the paid_with all the same, the counter
    in its next stats event. That event's keywords are left unchecked: the engine keeps defender as a card flag, not a
    keyword, so the record lists none for it (a question for the owner)."""
    st = board(S.seat(hand=["Llanowar Elves"], bf=["Wall of Roots"]))
    table = rows("Llanowar Elves", "Wall of Roots")
    act(st, table, "Cast Llanowar Elves")
    act(st, table, "Tap Wall of Roots")
    pay(st)
    check(st, [cast("Llanowar Elves", 0, paid_with=[("Wall of Roots", 1, 0)])])
    assert not st.players[0].battlefield[0].tapped
    check_state_based_actions(st)
    wall = st.record_log[-1]
    assert (wall["kind"], wall["perm"], wall["toughness"], wall["counters"]) == (
        "stats", ("Wall of Roots", 1, 0), 4, {"-0/-1": 1})


@pytest.mark.parametrize("paying", [True, False])
def test_the_creature_saruli_caretakers_cost_taps_has_its_own_tap_event(paying):
    """"{T}, Tap an untapped creature you control": the other creature's tap is a tap event, reason cost, inside a
    payment too, so one whose own mana ability doesn't tap it (Wall of Roots) still shows tapped. Paying for a spell,
    both are its paid_with; with no payment open, Saruli's mana is a mana event."""
    st = board(S.seat(hand=["Llanowar Elves"], bf=["Saruli Caretaker", "Wall of Roots"]))
    table = rows("Llanowar Elves", "Saruli Caretaker", "Wall of Roots")
    if paying:
        act(st, table, "Cast Llanowar Elves")
    act(st, table, "Tap Saruli Caretaker")
    resolution.execute_mana_subdecision_target(st, st.players[0].battlefield[1])
    act(st, table, "Produce G")
    pay(st)
    saruli, wall = ("Saruli Caretaker", 1, 0), ("Wall of Roots", 1, 0)
    check(st, [
        ev("tap", perm=wall, tapped=True, reason="cost"),
        cast("Llanowar Elves", 0, paid_with=[saruli, wall]) if paying
        else ev("mana", source=saruli, produced=["G"], tapped=True),
    ])
    assert all(p.tapped for p in st.players[0].battlefield)


@pytest.mark.parametrize("source, label, extra", [
    ("Expedition Map", "Activate Expedition Map (activate)", 2),
    ("Tocasia's Dig Site", "Activate Tocasia's Dig Site (surveil)", 3),
])
def test_an_abilitys_own_tap_and_sacrifice_are_in_its_paid_with(source, label, extra):
    st = board(S.seat(bf=[source] + ["Island"] * extra), lib0=["Forest", "Mountain"])
    table = rows(source, "Island")
    act(st, table, label)
    for _ in range(extra):
        act(st, table, "Tap Island")
    pay(st)
    islands = [("Island", i, 0) for i in range(1, extra + 1)]
    sacrificed = [move(source, 0, "battlefield", "graveyard", "sacrifice", slot=1)] if source == "Expedition Map" else []
    check(st, sacrificed + [ability(source, 0, False, paid_with=sorted(islands + [(source, 1, 0)]), slot=1)])


def test_fanatical_offerings_sacrifice_and_mana_are_its_paid_with():
    st = board(S.seat(hand=["Fanatical Offering"], bf=["Llanowar Elves", "Swamp", "Swamp"]),
               lib0=["Forest", "Mountain", "Island"])
    table = rows("Fanatical Offering", "Llanowar Elves", "Swamp")
    act(st, table, "Cast Fanatical Offering")
    act(st, table, "Tap Swamp")
    act(st, table, "Tap Swamp")
    pay(st)
    resolution.execute_choose_permanent_option(st, "Llanowar Elves", 1)
    resolve_top_of_stack(st)
    check(st, [
        move("Llanowar Elves", 0, "battlefield", "graveyard", "sacrifice", slot=1),
        cast("Fanatical Offering", 0, paid_with=[("Llanowar Elves", 1, 0), ("Swamp", 1, 0), ("Swamp", 2, 0)]),
        resolve("Fanatical Offering", 0),
        move("Forest", 0, "library", "hand", "draw", from_pos=0),
        move("Mountain", 0, "library", "hand", "draw", from_pos=1),
        enter("Map", 0, None),
        move("Fanatical Offering", 0, "stack", "graveyard", "resolve"),
    ], hide1=(3, 4))


def test_crop_rotations_sacrificed_land_and_tapped_land_are_its_paid_with():
    st = board(S.seat(hand=["Crop Rotation"], bf=["Forest", "Forest"]), lib0=["Island", "Bojuka Bog"])
    table = rows("Crop Rotation", "Forest")
    act(st, table, "Cast Crop Rotation")
    act(st, table, "Tap Forest")
    pay(st)
    untapped = next(p.slot for p in st.players[0].battlefield if not p.tapped)
    resolution.execute_choose_permanent_option(st, "Forest", untapped)
    resolve_top_of_stack(st)
    resolution.execute_search_fetch_option(st, "Bojuka Bog")
    check(st, [
        move("Forest", 0, "battlefield", "graveyard", "sacrifice", slot=untapped),
        cast("Crop Rotation", 0, paid_with=[("Forest", 1, 0), ("Forest", 2, 0)]),
        resolve("Crop Rotation", 0),
        enter("Bojuka Bog", 0, "library", tapped=True),
        ev("shuffle", owner=0),
        move("Crop Rotation", 0, "stack", "graveyard", "resolve"),
    ])


@pytest.mark.parametrize("pays", [True, False])
def test_spell_pierces_payment_is_a_pay_choice(pays):
    st = board(S.seat(hand=["Lightning Bolt"], bf=["Mountain", "Mountain", "Mountain"]),
               S.seat(hand=["Spell Pierce"], bf=["Island"]))
    table = rows("Lightning Bolt", "Spell Pierce", "Mountain", "Island")
    act(st, table, "Cast Lightning Bolt")
    resolution.execute_choose_any_target_player(st, 1)
    act(st, table, "Tap Mountain")
    pay(st)
    st.active_idx = 1
    act(st, table, "Cast Spell Pierce")
    resolution.execute_choose_stack_target_option(st, resolution.choose_stack_target_options(st)[0])
    act(st, table, "Tap Island")
    pay(st)
    resolve_top_of_stack(st)
    expected = [
        cast("Lightning Bolt", 0, targets=[("player", 1)], paid_with=[("Mountain", 1, 0)]),
        cast("Spell Pierce", 1, targets=[("stack", "Lightning Bolt", 0, 1)], paid_with=[("Island", 1, 1)]),
        resolve("Spell Pierce", 1),
    ]
    if pays:
        act(st, table, "Pay (unless)")
        act(st, table, "Tap Mountain")
        act(st, table, "Tap Mountain")
        pay(st)
        expected += [ev("choice", player=0, what="pay", value=True, paid_with=[("Mountain", 2, 0), ("Mountain", 3, 0)]),
                     move("Spell Pierce", 1, "stack", "graveyard", "resolve")]
    else:
        act(st, table, "Don't pay (unless)")
        expected += [ev("choice", player=0, what="pay", value=False, paid_with=[]),
                     ev("countered", card="Lightning Bolt", controller=0, slot=1),
                     move("Lightning Bolt", 0, "stack", "graveyard", "countered"),
                     move("Spell Pierce", 1, "stack", "graveyard", "resolve")]
    check(st, expected)
    assert [e["card_def"].name for e in st.stack] == (["Lightning Bolt"] if pays else [])


def test_a_declined_payments_mana_ability_is_recorded_before_its_pay_choice():
    """A mana ability activated while a pay_unless is asked, then the payment declined: the ability is a mana event of
    its own, recorded when it happened, so before the "pay" choice (value False, paid_with empty)."""
    st = board(S.seat(hand=["Lightning Bolt"], bf=["Mountain", "Mountain", "Mountain"]),
               S.seat(hand=["Spell Pierce"], bf=["Island"]))
    table = rows("Lightning Bolt", "Spell Pierce", "Mountain", "Island")
    act(st, table, "Cast Lightning Bolt")
    resolution.execute_choose_any_target_player(st, 1)
    act(st, table, "Tap Mountain")
    pay(st)
    st.active_idx = 1
    act(st, table, "Cast Spell Pierce")
    resolution.execute_choose_stack_target_option(st, resolution.choose_stack_target_options(st)[0])
    act(st, table, "Tap Island")
    pay(st)
    resolve_top_of_stack(st)
    start = len(st.record_log)
    act(st, table, "Tap Mountain")
    act(st, table, "Don't pay (unless)")
    check(st, [ev("mana", source=("Mountain", 2, 0), produced=["R"], tapped=True),
               ev("choice", player=0, what="pay", value=False, paid_with=[]),
               ev("countered", card="Lightning Bolt", controller=0, slot=1),
               move("Lightning Bolt", 0, "stack", "graveyard", "countered"),
               move("Spell Pierce", 1, "stack", "graveyard", "resolve")], start=start)


@pytest.mark.parametrize("first", ["Forest", "Mountain"])
def test_a_source_whose_mana_the_payment_did_not_spend_is_a_mana_event(first):
    """Mana made while paying beyond what the payment spent floats (D-75): its source paid nothing, so it is a mana
    event, stored as the payment closes, just before the cast, and not in the paid_with. Of two Mountains' red, the
    one made first is taken as the one spent."""
    st = board(S.seat(hand=["Lightning Bolt"], bf=[first, "Mountain"]))
    table = rows("Lightning Bolt", *dict.fromkeys([first, "Mountain"]))
    act(st, table, "Cast Lightning Bolt")
    resolution.execute_choose_any_target_player(st, 1)
    act(st, table, f"Tap {first}")
    act(st, table, "Tap Mountain")
    pay(st)
    floated = ("Forest", 1, 0) if first == "Forest" else ("Mountain", 2, 0)
    check(st, [ev("mana", source=floated, produced=["G" if first == "Forest" else "R"], tapped=True),
               cast("Lightning Bolt", 0, targets=[("player", 1)], paid_with=[("Mountain", 1, 0)])])


def test_mana_floated_before_a_payment_is_never_in_its_paid_with():
    """Mountain 1's red, floated before Lightning Bolt is cast, is its own mana event; Mountain 2, tapped while paying,
    made the red taken as spent, so it is the paid_with, and the floated red is left in the pool."""
    st = board(S.seat(hand=["Lightning Bolt"], bf=["Mountain", "Mountain"]))
    table = rows("Lightning Bolt", "Mountain")
    act(st, table, "Tap Mountain")
    act(st, table, "Cast Lightning Bolt")
    resolution.execute_choose_any_target_player(st, 1)
    act(st, table, "Tap Mountain")
    pay(st)
    check(st, [ev("mana", source=("Mountain", 1, 0), produced=["R"], tapped=True),
               cast("Lightning Bolt", 0, targets=[("player", 1)], paid_with=[("Mountain", 2, 0)])])
    assert st.players[0].mana_pool == {"R": 1}


def test_a_creature_sacrificed_as_a_cost_after_its_mana_floated_is_in_the_paid_with():
    """Llanowar Elves' green, made while paying Fanatical Offering's {1}{B}, floats (the two Swamps paid), so it is a
    mana event; sacrificed as the spell's cost afterwards, the Elves paid all the same."""
    st = board(S.seat(hand=["Fanatical Offering"], bf=["Llanowar Elves", "Swamp", "Swamp"]))
    table = rows("Fanatical Offering", "Llanowar Elves", "Swamp")
    act(st, table, "Cast Fanatical Offering")
    act(st, table, "Tap Swamp")
    act(st, table, "Tap Swamp")
    act(st, table, "Tap Llanowar Elves")
    pay(st)
    resolution.execute_choose_permanent_option(st, "Llanowar Elves", 1)
    check(st, [
        ev("mana", source=("Llanowar Elves", 1, 0), produced=["G"], tapped=True),
        move("Llanowar Elves", 0, "battlefield", "graveyard", "sacrifice", slot=1),
        cast("Fanatical Offering", 0, paid_with=[("Llanowar Elves", 1, 0), ("Swamp", 1, 0), ("Swamp", 2, 0)]),
    ])


def test_saruli_caretakers_unspent_mana_takes_the_creature_its_cost_tapped_out_too():
    """The Forest's green paid; Saruli's floats, so neither Saruli nor the creature its own cost tapped paid: the
    creature's tap is still its tap event (reason cost), and Saruli's mana a mana event."""
    st = board(S.seat(hand=["Llanowar Elves"], bf=["Forest", "Saruli Caretaker", "Wall of Roots"]))
    table = rows("Llanowar Elves", "Forest", "Saruli Caretaker", "Wall of Roots")
    act(st, table, "Cast Llanowar Elves")
    act(st, table, "Tap Forest")
    act(st, table, "Tap Saruli Caretaker")
    resolution.execute_mana_subdecision_target(st, st.players[0].battlefield[2])
    act(st, table, "Produce G")
    pay(st)
    check(st, [
        ev("tap", perm=("Wall of Roots", 1, 0), tapped=True, reason="cost"),
        ev("mana", source=("Saruli Caretaker", 1, 0), produced=["G"], tapped=True),
        cast("Llanowar Elves", 0, paid_with=[("Forest", 1, 0)]),
    ])


@pytest.mark.parametrize("spent", [True, False])
def test_a_filters_mana_carries_what_made_its_input(spent):
    """Chromatic Star turns the Swamp's black into another color. Red pays Lightning Bolt, so the Star and the Swamp
    both paid (the Star's sacrifice keeps its move); green floats while a Mountain pays, so neither did, and the
    Swamp's and the Star's mana are mana events, in order."""
    st = board(S.seat(hand=["Lightning Bolt"], bf=["Swamp", "Chromatic Star"] + ([] if spent else ["Mountain"])))
    table = rows("Lightning Bolt", "Swamp", "Chromatic Star", "Mountain")
    act(st, table, "Cast Lightning Bolt")
    resolution.execute_choose_any_target_player(st, 1)
    act(st, table, "Tap Swamp")
    act(st, table, "Filter Chromatic Star, paying B")
    act(st, table, "Produce R" if spent else "Produce G")
    if not spent:
        act(st, table, "Tap Mountain")
    pay(st)
    star = move("Chromatic Star", 0, "battlefield", "graveyard", "sacrifice", slot=1)
    bolt = {"targets": [("player", 1)]}
    if spent:
        check(st, [star, cast("Lightning Bolt", 0, paid_with=[("Chromatic Star", 1, 0), ("Swamp", 1, 0)], **bolt)])
    else:
        check(st, [ev("mana", source=("Swamp", 1, 0), produced=["B"], tapped=True), star,
                   ev("mana", source=("Chromatic Star", 1, 0), produced=["G"], tapped=True),
                   cast("Lightning Bolt", 0, paid_with=[("Mountain", 1, 0)], **bolt)])


def test_a_paid_pay_unless_lists_only_the_mana_it_spent():
    """Spell Pierce's {2} paid with three Mountains tapped: the two made first are taken as what paid, and the third's
    red floats, a mana event recorded in order, before the "pay" choice."""
    st = board(S.seat(hand=["Lightning Bolt"], bf=["Mountain"] * 4), S.seat(hand=["Spell Pierce"], bf=["Island"]))
    table = rows("Lightning Bolt", "Spell Pierce", "Mountain", "Island")
    act(st, table, "Cast Lightning Bolt")
    resolution.execute_choose_any_target_player(st, 1)
    act(st, table, "Tap Mountain")
    pay(st)
    st.active_idx = 1
    act(st, table, "Cast Spell Pierce")
    resolution.execute_choose_stack_target_option(st, resolution.choose_stack_target_options(st)[0])
    act(st, table, "Tap Island")
    pay(st)
    resolve_top_of_stack(st)
    start = len(st.record_log)
    act(st, table, "Pay (unless)")
    for _ in range(3):
        act(st, table, "Tap Mountain")
    pay(st)
    check(st, [ev("mana", source=("Mountain", 4, 0), produced=["R"], tapped=True),
               ev("choice", player=0, what="pay", value=True, paid_with=[("Mountain", 2, 0), ("Mountain", 3, 0)]),
               move("Spell Pierce", 1, "stack", "graveyard", "resolve")], start=start)


def test_relic_of_progenitus_exiling_itself_as_its_cost_is_in_its_paid_with():
    """{1}, Exile Relic of Progenitus: a permanent that leaves as a cost paid, as a sacrificed one does; it keeps its
    move (reason cost) and is in the paid_with, with the land that paid the {1}."""
    st = board(S.seat(bf=["Relic of Progenitus", "Island"]), lib0=["Forest"])
    table = rows("Relic of Progenitus", "Island")
    act(st, table, "Activate Relic of Progenitus (draw)")
    act(st, table, "Tap Island")
    pay(st)
    check(st, [move("Relic of Progenitus", 0, "battlefield", "exile", "cost", slot=1),
               ability("Relic of Progenitus", 0, False, paid_with=[("Island", 1, 0), ("Relic of Progenitus", 1, 0)],
                       slot=1)])
