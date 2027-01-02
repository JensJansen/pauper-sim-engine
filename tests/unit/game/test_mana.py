"""Tests for game.mana's cast-then-pay mana system: activate_mana_source,
begin_pay_cost/execute_pool_spend, the can_pay/available_mana_units
affordability solver behind plan_payment, the Boggles-style mana-fixing Auras
(Utopia Sprawl automatic bonus, Abundant Growth competing granted ability), and
discount_departing_source (the sacrifice/untap mana-burn-tag discount)."""

import random

import pytest

from game import mana, registry
from game.cards import CardDef, CardType, EffectId
from game.state import GameState, Permanent


def _u(*colors):
    return frozenset(colors)


@pytest.mark.parametrize("units,cost,expected,why", [
    # -- the total-count condition, on its own --
    ([_u("G")], {"G": 1}, True, "trivial"),
    ([_u("G")], {"G": 1, "generic": 1}, False, "one unit cannot pay two pips"),
    ([], {}, True, "a free cost is payable with nothing"),
    ([_u("C"), _u("C")], {"generic": 2}, True, "colorless pays generic"),
    ([_u("C")], {"R": 1}, False, "colorless cannot pay a colored pip"),
    ([_u("G"), _u("R"), _u("W")], {"G": 1, "generic": 2}, True, "leftovers cover generic"),

    # -- Hall's condition alone: enough units in total, but not enough that
    #    can make the specific colors demanded --
    ([_u("G", "R"), _u("R")], {"G": 2}, False, "only one unit can make G"),
    ([_u("G", "R"), _u("G", "R")], {"G": 2}, True, "both duals can make G"),
    ([_u("G", "R"), _u("G", "R")], {"G": 1, "R": 1}, True, "the duals split"),
    ([_u("G"), _u("G")], {"G": 1, "R": 1}, False, "nothing can make R"),

    # -- the JOINT case: each color passes alone and the total passes, but
    #    the PAIR is short -- the case a greedy solver gets wrong.
    ([_u("B", "U"), _u("B", "U"), _u("B", "U"), _u("W")], {"U": 2, "B": 2}, False,
     "{U,B} jointly needs 4 units, only 3 can make either"),
    ([_u("B", "U"), _u("B", "U"), _u("B", "U"), _u("U")], {"U": 2, "B": 2}, True,
     "the fourth unit makes U, so the pair is covered"),
    ([_u("B", "U"), _u("B", "U"), _u("U"), _u("U")], {"U": 2, "B": 2}, True,
     "duals take the B half, singles take the U half"),
    ([_u("B", "U"), _u("U"), _u("U"), _u("U")], {"U": 2, "B": 2}, False,
     "only one unit can make B"),
    ([_u("W", "U"), _u("U", "B"), _u("B", "W")], {"W": 1, "U": 1, "B": 1}, True,
     "a three-colour cycle splits perfectly"),
    ([_u("W", "U"), _u("W", "U"), _u("W", "U")], {"W": 1, "U": 1, "B": 1}, False,
     "nothing can make B"),
])
def test_can_pay_is_exact_in_both_directions(units, cost, expected, why):
    """can_pay must be EXACT, not merely safe. A false positive lets a
    payment begin that cannot finish (all-False mask, hard error); a false
    negative hides a legal cast."""
    assert mana.can_pay(units, cost) is expected, why


def test_available_mana_units_counts_pool_and_sources_in_one_currency():
    """A floating pip and a symbol from an untapped source are
    interchangeable for affordability."""
    state = GameState(on_the_play=True)
    state.battlefield = [
        Permanent(CardDef("Mountain", CardType.LAND, None, EffectId.MOUNTAIN)),
        Permanent(CardDef("Swamp", CardType.LAND, None, EffectId.SWAMP)),
    ]
    assert sorted("".join(sorted(u)) for u in mana.available_mana_units(state)) == ["B", "R"]
    assert mana.plan_payment(state, {"R": 1, "B": 1}) is not None, "castable off untapped lands alone"
    assert mana.plan_payment(state, {"R": 2}) is None, "only one red source exists"

    # Tapping moves a unit from the source half to the pool half; total unchanged.
    mana.activate_mana_source(state, state.battlefield[0])
    assert sorted("".join(sorted(u)) for u in mana.available_mana_units(state)) == ["B", "R"]
    assert mana.plan_payment(state, {"R": 1, "B": 1}) is not None

    # A tapped source with nothing floating contributes nothing.
    state.mana_pool.clear()
    assert sorted("".join(sorted(u)) for u in mana.available_mana_units(state)) == ["B"]
    assert mana.plan_payment(state, {"R": 1}) is None


def test_fixed_multi_source_floats_both_symbols_at_once():
    # fixed_multi: one tap of a Rakdos-Carnarium-like source covers both
    # an outstanding B need and an outstanding R need at once, since it
    # floats both symbols from a single activation.
    filler_backup = registry.EFFECT_REGISTRY[EffectId.FILLER]
    registry.EFFECT_REGISTRY[EffectId.FILLER] = {"mana": ("fixed_multi", ("B", "R"))}
    try:
        state = GameState(on_the_play=True)
        state.battlefield = [Permanent(CardDef("Carnarium-ish", CardType.LAND, None, EffectId.FILLER))]
        assert mana.mana_output(state.battlefield[0], state) == ["B", "R"]
        mana.activate_mana_source(state, state.battlefield[0])  # one activation floats BOTH symbols
        assert state.mana_pool == {"B": 1, "R": 1} and state.battlefield[0].tapped
        assert mana.pool_can_pay(state.mana_pool, {"B": 1, "R": 1})
        assert state.mana_pool_single_pip == {}  # a 2-symbol event -- never single-pip-tagged
    finally:
        registry.EFFECT_REGISTRY[EffectId.FILLER] = filler_backup


def test_count_source_produces_one_symbol_per_matching_permanent():
    # Overgrown Battlement ("count" kind): 3 Defenders on the battlefield
    # means ONE tap alone produces 3 G, not just 1.
    state = GameState(on_the_play=True)
    state.battlefield = [
        Permanent(CardDef("Overgrown Battlement", CardType.CREATURE, {"G": 1}, EffectId.OVERGROWN_BATTLEMENT, defender=True)),
        Permanent(CardDef("Wall of Roots", CardType.CREATURE, {"generic": 1, "G": 1}, EffectId.WALL_OF_ROOTS, defender=True)),
        Permanent(CardDef("Wall of Roots", CardType.CREATURE, {"generic": 1, "G": 1}, EffectId.WALL_OF_ROOTS, defender=True)),
    ]
    for p in state.battlefield:
        p.summoning_sick = False  # Overgrown Battlement's {T} mana ability needs no summoning sickness (302.6)
    battlement = state.battlefield[0]
    assert mana.mana_output(battlement, state) == ["G", "G", "G"]  # 3 Defenders, itself included
    assert ("Overgrown Battlement", None) in mana.mana_ability_options(state)
    mana.activate_mana_source(state, battlement)  # one activation floats all 3 G into the pool
    assert state.mana_pool == {"G": 3} and battlement.tapped
    assert mana.pool_can_pay(state.mana_pool, {"G": 3}) and not mana.pool_can_pay(state.mana_pool, {"G": 4})
    assert state.mana_pool_single_pip == {}  # a 3-symbol event -- never single-pip-tagged


def test_available_mana_units_exclude_recomputes_a_count_sources_own_value():
    # Overgrown Battlement + Wall of Roots -- 2 Defenders, so Battlement's
    # own untapped contribution is 2G. exclude (what units_after passes for a
    # source whose mana ability sacrifices it, gone at once) must not just
    # drop the excluded permanent's own unit, it must ALSO recompute
    # Battlement's still-untapped contribution down to 1G, as if it were
    # already gone. The Wall stands in for such a defender here: no card in
    # the pool both sacrifices itself for mana and is counted by another.
    state = GameState(on_the_play=True)
    battlement = Permanent(CardDef("Overgrown Battlement", CardType.CREATURE, {"G": 1}, EffectId.OVERGROWN_BATTLEMENT, defender=True))
    wall = Permanent(CardDef("Wall of Roots", CardType.CREATURE, {"generic": 1, "G": 1}, EffectId.WALL_OF_ROOTS, defender=True))
    state.battlefield = [battlement, wall]
    for p in state.battlefield:
        p.summoning_sick = False
    assert mana.mana_output(battlement, state) == ["G", "G"]  # 2 Defenders, both alive

    units_with_wall = mana.available_mana_units(state)
    assert sorted("".join(sorted(u)) for u in units_with_wall) == ["G", "G", "G"]  # 2 from Battlement + Wall's own 1

    units_wall_excluded = mana.available_mana_units(state, exclude={wall})
    assert sorted("".join(sorted(u)) for u in units_wall_excluded) == ["G"], (
        "Battlement's own contribution must drop to 1G when Wall is excluded, not stay at the stale 2G")


def test_units_after_a_wall_of_roots_its_own_counter_kills_still_counts_for_the_battlement():
    # D-100: Wall of Roots tapped for its own ability mid-payment on its last -0/-1 counter is left at toughness 0, but
    # state-based actions wait until the payment is over (704.3), so Overgrown Battlement still counts it: its 2G plus
    # the Wall's own produced G. Uses the real CardDefs (base toughness 5). Until 2026-12-28 the engine judged the Wall
    # gone at once here, and refused a legal tap.
    state = GameState(on_the_play=True)
    battlement = Permanent(registry.CARD_DEFS["Overgrown Battlement"])
    wall = Permanent(registry.CARD_DEFS["Wall of Roots"])
    wall.counters["-0/-1"] = 4  # toughness 1 -- one more activation leaves it at 0
    state.battlefield = [battlement, wall]
    for p in state.battlefield:
        p.summoning_sick = False
    after = mana.units_after(state, tapped=[wall], produced=[frozenset({"G"})], own_ability_tap=wall)
    assert sorted("".join(sorted(u)) for u in after) == ["G", "G", "G"]


def test_units_after_a_source_that_sacrifices_itself_is_gone_at_once():
    # An Eldrazi Spawn's "Sacrifice this token: Add {C}": the sacrifice is part of the cost, so after it the Spawn is no
    # longer there to be Saruli Caretaker's fodder.
    from game.effects.tokens import ELDRAZI_SPAWN_TOKEN_CARD_DEF
    state = GameState(on_the_play=True)
    saruli, spawn = Permanent(registry.CARD_DEFS["Saruli Caretaker"]), Permanent(ELDRAZI_SPAWN_TOKEN_CARD_DEF)
    saruli.summoning_sick = False
    state.battlefield = [saruli, spawn]
    after = mana.units_after(state, tapped=[spawn], produced=[frozenset({"C"})], own_ability_tap=spawn)
    assert mana.can_pay(after, {"generic": 1}) and not mana.can_pay(after, {"R": 1})


def test_single_pip_tag_on_fixed_source():
    # A plain land's tap is always a 1-symbol event -> tagged single-pip.
    state = GameState(on_the_play=True)
    state.battlefield = [Permanent(CardDef("Mountain", CardType.LAND, None, EffectId.MOUNTAIN))]
    mana.activate_mana_source(state, state.battlefield[0])
    assert state.mana_pool == {"R": 1}
    assert state.mana_pool_single_pip == {"R": 1}


def test_spend_one_pip_untagged_first():
    # spend_one_pip's spend-order convention: an UNTAGGED pip of a color is
    # always consumed before a TAGGED one.
    state = GameState(on_the_play=True)
    mana.float_mana(state, ["R", "G"])  # 2-symbol event -- untagged
    mana.float_mana(state, ["R"])       # 1-symbol event -- tagged
    assert state.mana_pool == {"R": 2, "G": 1}
    assert state.mana_pool_single_pip == {"R": 1}

    mana.spend_one_pip(state, "R")  # untagged R spent first
    assert state.mana_pool == {"R": 1, "G": 1}
    assert state.mana_pool_single_pip == {"R": 1}  # untouched -- the tagged pip is still floating

    mana.spend_one_pip(state, "R")  # only the tagged R remains
    assert "R" not in state.mana_pool
    assert "R" not in state.mana_pool_single_pip


def test_float_mana_taggable_false_forces_no_tag():
    # taggable=False overrides the len==1 rule -- used only by drl_env's
    # mana-filter output, which must never be tagged.
    state = GameState(on_the_play=True)
    mana.float_mana(state, ["U"], taggable=False)
    assert state.mana_pool == {"U": 1}
    assert state.mana_pool_single_pip == {}


def test_pool_can_pay_edges():
    # pool affordability edges: colorless pays generic but never a colored pip.
    assert mana.pool_can_pay({"C": 2}, {"generic": 2}) and not mana.pool_can_pay({"C": 1}, {"R": 1})
    assert mana.pool_can_pay({}, {})  # free cost


def test_begin_pay_cost_empty_cost_completes_immediately():
    # An empty cost (e.g. Lotus Petal's {} cast cost) completes immediately.
    state = GameState(on_the_play=True)
    resolved = []
    mana.begin_pay_cost(state, {}, on_complete=lambda s: resolved.append(True))
    assert state.pending_resolution is None
    assert resolved == [True]


def test_utopia_sprawl_automatic_bonus_mana():
    # Utopia Sprawl's bonus is automatic (always on top of the land's own
    # output), unlike Abundant Growth's competing ability. Exercised
    # against a real Forest with a synthetic Aura permanent.
    state = GameState(on_the_play=True)
    forest = Permanent(CardDef("Forest", CardType.LAND, None, EffectId.FOREST))
    utopia_sprawl = Permanent(CardDef("Utopia Sprawl", CardType.ENCHANTMENT, {"G": 1}, EffectId.UTOPIA_SPRAWL))
    utopia_sprawl.flags["enchanting"] = forest
    utopia_sprawl.flags["bonus_mana_color"] = "W"
    state.battlefield = [forest, utopia_sprawl]

    assert mana.mana_output(forest, state) == ["G", "W"]  # native G, plus Utopia Sprawl's automatic bonus
    mana.activate_mana_source(state, forest)  # one activation floats native G AND the automatic bonus W
    assert state.mana_pool == {"G": 1, "W": 1} and forest.tapped
    assert state.mana_pool_single_pip == {}  # a 2-symbol event -- never single-pip-tagged
    mana.begin_pay_cost(state, {"W": 1}, on_complete=lambda s: None)
    assert state.pending_resolution is not None
    mana.execute_pool_spend(state, "W")
    assert state.pending_resolution is None  # {W} paid from the pool
    assert state.mana_pool.get("G", 0) == 1  # the native G stays floating, unneeded here
    assert state.cost_paid_this_phase is True  # dense mana-burn-penalty exemption signal


def test_abundant_growth_competing_granted_ability():
    # Abundant Growth: Plains gets a competing "any of {G, W}" ability --
    # both its native W and the grant stay usable.
    state = GameState(on_the_play=True)
    plains = Permanent(CardDef("Plains", CardType.LAND, None, EffectId.PLAINS))
    abundant_growth = Permanent(CardDef("Abundant Growth", CardType.ENCHANTMENT, {"G": 1}, EffectId.ABUNDANT_GROWTH))
    abundant_growth.flags["enchanting"] = plains
    abundant_growth.flags["bonus_mana_colors"] = {"G", "W"}
    state.battlefield = [plains, abundant_growth]

    assert mana.mana_output(plains, state) == ["W"]  # native, no color_choice
    assert mana.mana_output(plains, state, "G") == ["G"]  # via the grant
    assert ("Plains", "G") in mana.mana_ability_options(state)  # the grant color is offered as a tap option
    mana.activate_mana_source(state, plains, "G")  # float G via the grant, chosen at tap time
    assert state.mana_pool == {"G": 1} and plains.tapped
    assert state.mana_pool_single_pip == {"G": 1}  # a 1-symbol event -- tagged single-pip
    mana.begin_pay_cost(state, {"G": 1}, on_complete=lambda s: None)
    mana.execute_pool_spend(state, "G")
    assert state.pending_resolution is None  # {G} covered via the granted color


def test_abundant_growth_granted_color_only_via_enchanted_permanent():
    # mana_ability_options must offer the granted color only via the
    # ENCHANTED Plains, even with an identical plain Plains also in play --
    # same-named sources are normally interchangeable; a granted-mana Aura
    # is the one case that breaks that.
    state = GameState(on_the_play=True)
    plain_plains = Permanent(CardDef("Plains", CardType.LAND, None, EffectId.PLAINS))
    grant_plains = Permanent(CardDef("Plains", CardType.LAND, None, EffectId.PLAINS))
    abundant_growth2 = Permanent(CardDef("Abundant Growth", CardType.ENCHANTMENT, {"G": 1}, EffectId.ABUNDANT_GROWTH))
    abundant_growth2.flags["enchanting"] = grant_plains
    abundant_growth2.flags["bonus_mana_colors"] = {"G", "W"}
    state.battlefield = [plain_plains, grant_plains, abundant_growth2]

    assert ("Plains", "G") in mana.mana_ability_options(state)  # only the ENCHANTED Plains can make G
    mana.activate_mana_source(state, grant_plains, "G")
    assert grant_plains.tapped and not plain_plains.tapped
    assert state.mana_pool_single_pip == {"G": 1}  # a 1-symbol event -- tagged single-pip
    with pytest.raises(ValueError):
        mana.mana_output(plain_plains, state, "G")


def test_discount_departing_source_ignores_permanent_without_mana_spec():
    # No registry "mana" spec at all (e.g. a plain non-mana creature) is a no-op.
    state = GameState(on_the_play=True)
    mana.float_mana(state, ["R"])
    creature = Permanent(CardDef("Some Creature", CardType.CREATURE, {"generic": 1}, EffectId.FILLER))
    mana.discount_departing_source(state, creature, 0)
    assert state.mana_pool_single_pip == {"R": 1}  # untouched


def test_discount_departing_source_no_op_when_nothing_tagged():
    state = GameState(on_the_play=True)
    mountain = Permanent(CardDef("Mountain", CardType.LAND, None, EffectId.MOUNTAIN))
    mana.discount_departing_source(state, mountain, 0)  # nothing floating at all
    assert state.mana_pool_single_pip == {}


def test_discount_departing_source_fixed_color_discounts_tag():
    # Fireblast's scenario: a Mountain tapped for {R}, then sacrificed --
    # the tag (not the mana itself) is excused.
    state = GameState(on_the_play=True)
    mountain = Permanent(CardDef("Mountain", CardType.LAND, None, EffectId.MOUNTAIN))
    state.battlefield = [mountain]
    mana.activate_mana_source(state, mountain)
    assert state.mana_pool_single_pip == {"R": 1}
    mana.discount_departing_source(state, mountain, 0)
    assert state.mana_pool_single_pip == {}
    assert state.mana_pool == {"R": 1}  # the floating mana itself is untouched


def test_discount_departing_source_flexible_picks_higher_tagged_candidate():
    # A dual land (flexible kind) discounts whichever candidate color
    # currently has the most tagged mana floating, not a fixed choice.
    filler_backup = registry.EFFECT_REGISTRY[EffectId.FILLER]
    registry.EFFECT_REGISTRY[EffectId.FILLER] = {"mana": ("flexible", {"W", "U"})}
    try:
        state = GameState(on_the_play=True)
        dual = Permanent(CardDef("Dual-ish", CardType.LAND, None, EffectId.FILLER))
        mana.float_mana(state, ["W"])
        mana.float_mana(state, ["W"])
        mana.float_mana(state, ["U"])
        assert state.mana_pool_single_pip == {"W": 2, "U": 1}
        mana.discount_departing_source(state, dual, 0)
        assert state.mana_pool_single_pip == {"W": 1, "U": 1}  # W had more tagged, so W is discounted
    finally:
        registry.EFFECT_REGISTRY[EffectId.FILLER] = filler_backup


def test_discount_departing_source_flexible_tie_break_uses_state_rng():
    # On a tie, the choice comes from state.rng, reproducible given the same seed.
    filler_backup = registry.EFFECT_REGISTRY[EffectId.FILLER]
    registry.EFFECT_REGISTRY[EffectId.FILLER] = {"mana": ("flexible", {"W", "U"})}
    try:
        state = GameState(on_the_play=True, rng=random.Random(0))
        dual = Permanent(CardDef("Dual-ish", CardType.LAND, None, EffectId.FILLER))
        mana.float_mana(state, ["W"])
        mana.float_mana(state, ["U"])
        assert state.mana_pool_single_pip == {"W": 1, "U": 1}  # a genuine tie

        expected = random.Random(0).choice(["U", "W"])  # sorted candidate order, same seed
        mana.discount_departing_source(state, dual, 0)
        remaining = "U" if expected == "W" else "W"
        assert state.mana_pool_single_pip == {remaining: 1}
    finally:
        registry.EFFECT_REGISTRY[EffectId.FILLER] = filler_backup


def test_discount_departing_source_out_of_scope_kind_is_a_no_op():
    # fixed_multi/tron/count/count_all are deliberately out of scope.
    filler_backup = registry.EFFECT_REGISTRY[EffectId.FILLER]
    registry.EFFECT_REGISTRY[EffectId.FILLER] = {"mana": ("fixed_multi", ("B", "R"))}
    try:
        state = GameState(on_the_play=True)
        source = Permanent(CardDef("Carnarium-ish", CardType.LAND, None, EffectId.FILLER))
        mana.float_mana(state, ["B"])  # pretend a genuine single-pip B is floating from elsewhere
        assert state.mana_pool_single_pip == {"B": 1}
        mana.discount_departing_source(state, source, 0)
        assert state.mana_pool_single_pip == {"B": 1}  # untouched
    finally:
        registry.EFFECT_REGISTRY[EffectId.FILLER] = filler_backup


# Mana filters (Conduit Pylons / Barrels of Blasting Jelly / Chromatic Star)
# are activated by the action layer (drl_env._actions_mana._filter_mana_*), whose own test
# lives with that code; their affordability (game.mana.Filter) is tested in
# test_colorless_cards (test_can_pay_with_filters).


def test_can_pay_resolves_an_either_or_unit_by_trying_each_alternative():
    # a source that makes {B}{R} OR one mana of any color (e.g. Rakdos Carnarium carrying Abundant Growth)
    either = mana.EitherOr(((frozenset("B"), frozenset("R")), (frozenset("WUBRG"),)))
    assert mana.can_pay([either], {"B": 1, "R": 1})
    assert mana.can_pay([either], {"U": 1})
    assert mana.can_pay([either], {"generic": 2})
    assert not mana.can_pay([either], {"B": 1, "U": 1})
    assert not mana.can_pay([either], {"generic": 3})
    assert mana.can_pay([either, frozenset("U")], {"B": 1, "U": 1})  # granted B + the plain U unit
    assert mana.can_pay([either, either], {"U": 1, "G": 1})            # both used the granted way
    assert not mana.can_pay([either, either], {"generic": 5})


def test_an_either_or_unit_is_removed_from_a_unit_list_by_value():
    either = mana.EitherOr(((frozenset("B"), frozenset("R")), (frozenset("WUBRG"),)))
    units = [either, frozenset("G")]
    units.remove(either)
    assert units == [frozenset("G")]


def test_an_urza_land_has_no_colour_choice_unless_an_aura_grants_one():
    """D-101: Urza's Mine makes {C} (or {C}{C} with Tron); only an enchanting Abundant Growth adds "one mana of any
    color". A plain Mine asked for {B} used to answer {C}, so "Tap Urza's Mine for B" could tap it."""
    state = GameState(on_the_play=True)
    plain, grown = Permanent(registry.CARD_DEFS["Urza's Mine"]), Permanent(registry.CARD_DEFS["Urza's Mine"])
    growth = Permanent(registry.CARD_DEFS["Abundant Growth"])
    growth.flags["enchanting"] = grown
    growth.flags["bonus_mana_colors"] = {"W", "U", "B", "R", "G"}
    state.battlefield = [plain, grown, growth]
    assert mana.mana_output(plain, state) == ["C"]
    with pytest.raises(ValueError):
        mana.mana_output(plain, state, "B")
    assert mana.mana_output(grown, state, "B") == ["B"]


# ---- Saruli Caretaker: "{T}, Tap an untapped creature you control: Add one mana of any color" (game.mana.Convert) ----
# A mana ability like any other (605.1a), so it counts toward affordability (D-82, fixed 2026-12-28): unused, or
# tapping one creature, which then stops making its own mana.

ANY = frozenset("WUBRG")


def _board(*names, sick=(), tapped=()):
    state = GameState(on_the_play=True)
    state.battlefield = [Permanent(registry.CARD_DEFS[n]) for n in names]
    for i, p in enumerate(state.battlefield):
        p.slot = i
        p.summoning_sick = i in sick
        p.tapped = i in tapped
    return state


def test_can_pay_resolves_a_convert_unit_unused_or_tapping_each_fodder():
    a_vandal = mana.Convert((1, ((2, ()),), ANY))  # its one fodder makes no mana: a gain
    assert mana.can_pay([a_vandal], {"R": 1})
    assert not mana.can_pay([a_vandal], {"generic": 2})
    elves = mana.Convert((1, ((2, (_u("G"),)),), ANY))  # its one fodder makes {G}: a swap, not a gain
    assert mana.can_pay([_u("G"), elves], {"R": 1})
    assert mana.can_pay([_u("G"), elves], {"G": 1})  # unused
    assert not mana.can_pay([_u("G"), elves], {"R": 1, "G": 1})
    assert not mana.can_pay([_u("G"), elves], {"generic": 2})


def test_two_converts_never_tap_one_creature_twice_nor_a_saruli_that_is_used():
    s1 = mana.Convert((1, ((2, ()), (3, ())), ANY))  # Saruli 1 may tap Saruli 2 or creature 3
    s2 = mana.Convert((2, ((1, ()), (3, ())), ANY))
    assert mana.can_pay([s1, s2], {"generic": 1})
    assert not mana.can_pay([s1, s2], {"generic": 2}), "one creature besides the Sarulis: only one Saruli can be used"
    s1 = mana.Convert((1, ((2, ()), (3, ()), (4, ())), ANY))
    s2 = mana.Convert((2, ((1, ()), (3, ()), (4, ())), ANY))
    assert mana.can_pay([s1, s2], {"R": 1, "U": 1}), "two creatures that lose the same (nothing): each Saruli taps one"


def test_saruli_counts_toward_a_cost_only_by_tapping_another_creature():
    state = _board("Saruli Caretaker", "Llanowar Elves")
    assert mana.plan_payment(state, {"R": 1})  # Saruli taps itself and the Elves
    assert mana.plan_payment(state, {"G": 1})
    assert mana.plan_payment(state, {"R": 1, "G": 1}) is None, "the Elves can't both make {G} and pay Saruli's cost"
    assert mana.plan_payment(state, {"generic": 2}) is None


def test_saruli_is_no_supply_when_its_own_tap_is_not_free_or_it_has_nothing_to_tap():
    assert mana.plan_payment(_board("Saruli Caretaker", "Llanowar Elves", sick=(0,)), {"R": 1}) is None  # 302.6
    assert mana.plan_payment(_board("Saruli Caretaker", "Llanowar Elves", tapped=(0,)), {"R": 1}) is None
    assert mana.plan_payment(_board("Saruli Caretaker"), {"R": 1}) is None
    assert mana.plan_payment(_board("Saruli Caretaker", "Llanowar Elves", tapped=(1,)), {"R": 1}) is None


def test_saruli_may_tap_a_summoning_sick_creature():
    assert mana.plan_payment(_board("Saruli Caretaker", "Masked Vandal", sick=(1,)), {"R": 1})  # not its own {T}: 302.6


def test_wall_of_roots_tapped_for_saruli_s_cost_still_makes_its_mana():
    # Wall of Roots' ability has no {T} (the Lotleth Giant crash, 2026-08-23): Saruli may tap it, and it still adds {G}
    state = _board("Saruli Caretaker", "Wall of Roots")
    assert mana.plan_payment(state, {"R": 1, "G": 1})
    assert mana.plan_payment(state, {"generic": 3}) is None


def test_overgrown_battlement_or_wall_of_roots_as_saruli_s_fodder():
    # Battlement {G}{G}{G} (three defenders: Saruli is one) + Wall {G} + Saruli tapping the Wall (which keeps its {G}):
    # one of any colour. Tapping the Battlement instead would trade its three for one.
    state = _board("Saruli Caretaker", "Overgrown Battlement", "Wall of Roots")
    assert mana.plan_payment(state, {"R": 1, "generic": 4})
    assert mana.plan_payment(state, {"generic": 6}) is None
    assert mana.plan_payment(state, {"R": 1, "U": 1}) is None  # one Saruli, one non-green mana


def test_two_sarulis_need_a_creature_each():
    assert mana.plan_payment(_board("Saruli Caretaker", "Saruli Caretaker"), {"R": 1})  # one taps the other
    assert mana.plan_payment(_board("Saruli Caretaker", "Saruli Caretaker"), {"generic": 2}) is None
    assert mana.plan_payment(_board("Saruli Caretaker", "Saruli Caretaker", "Masked Vandal"), {"generic": 2}) is None
    assert mana.plan_payment(_board("Saruli Caretaker", "Saruli Caretaker", "Masked Vandal", "Masked Vandal"),
                             {"R": 1, "U": 1})


def test_a_creature_paying_t_for_the_cost_is_no_saruli_fodder():
    state = _board("Saruli Caretaker", "Llanowar Elves")
    saruli, elves = state.battlefield
    state.pending_resolution = {"kind": "pay_cost", "reserved": [elves], "remaining": {"R": 1}}
    assert mana.extra_choose_fodder(state, saruli) == []  # 601.2h
    assert not mana.can_pay(mana.available_mana_units(state), {"R": 1})


def test_units_after_saruli_s_cost_spends_its_supply_and_the_creature_s():
    state = _board("Saruli Caretaker", "Llanowar Elves", "Forest")
    saruli, elves, _forest = state.battlefield
    after = mana.units_after(state, tapped=[saruli, elves], produced=[mana.COLORS])
    assert sorted("".join(sorted(u)) for u in after) == ["BGRUW", "G"]  # the Forest's {G} and the one of any colour


def test_units_after_wall_of_roots_s_own_ability_leaves_it_saruli_s_fodder():
    state = _board("Saruli Caretaker", "Wall of Roots")
    _saruli, wall = state.battlefield
    after = mana.units_after(state, tapped=[wall], produced=[_u("G")], own_ability_tap=wall)  # it doesn't tap
    assert mana.can_pay(after, {"R": 1, "G": 1})


def test_units_after_a_withheld_creature_is_still_saruli_s_fodder():
    from game.effects.tokens import ELDRAZI_SPAWN_TOKEN_CARD_DEF
    state = _board("Saruli Caretaker")
    spawn = Permanent(ELDRAZI_SPAWN_TOKEN_CARD_DEF)
    state.battlefield.append(spawn)
    after = mana.units_after(state, withheld=[spawn])  # its own {C} kept unused (a sacrifice cost's only fodder)
    assert mana.can_pay(after, {"R": 1})  # Saruli may still tap it
    assert not mana.can_pay(after, {"generic": 2})
    assert not mana.can_pay(mana.units_after(state, tapped=[spawn]), {"R": 1})  # tapped: no fodder


def test_plan_payment_sees_an_aura_that_came_or_left_since_the_last_call():
    """Asked directly, with no legal_action_mask between: Abundant Growth on the Forest makes {U} payable, and its
    leaving makes it unpayable again."""
    state = _board("Forest")
    assert mana.plan_payment(state, {"U": 1}) is None
    growth = Permanent(registry.CARD_DEFS["Abundant Growth"])
    growth.flags.update(enchanting=state.battlefield[0], bonus_mana_colors=set("WUBRG"))
    state.battlefield.append(growth)
    assert mana.plan_payment(state, {"U": 1})
    state.battlefield.remove(growth)
    assert mana.plan_payment(state, {"U": 1}) is None


def test_the_aura_index_is_kept_only_during_a_mask_sweep():
    state = _board("Forest")
    mana.plan_payment(state, {"G": 1})
    assert mana._enchanting_cache is None
    mana.reset_mana_cache(sweeping=True)
    mana.plan_payment(state, {"G": 1})
    assert mana._enchanting_cache[0] is state, "one scan serves the whole sweep"
    mana.reset_mana_cache()
    assert mana._enchanting_cache is None
