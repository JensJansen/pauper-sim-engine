"""Green-identity card catalog: cards whose real mana cost is mono-green (or,
for a land, whose only mana output is green). Costs/types/oracle text and
creature power/toughness are Scryfall data. Same
GREEN_CARD_CATALOG / GREEN_EFFECT_REGISTRY shape as every color file, unioned
by game/registry.py."""

from .. import resolution
from ..cards import CardDef, CardType, EffectId, card_subtypes, has_creature_type, is_artifact, is_enchantment
from ..effects.casting import (
    _log_target_fizzle, capture_any_target, cast_aura, cast_permanent_from_hand, enters_battlefield,
    target_still_legal,
)
from ..effects.shared import (
    any_creature_on_either_battlefield, any_land_on_either_battlefield, discard_from_hand_to_graveyard,
    find_and_remove_by_name, find_to_hand,
 shuffle_library, set_tapped, tap_for_cost,
)
from ..effects.stack import add_cast_cost, push_ability_to_stack, push_to_stack
from ..effects.state_based import check_state_based_actions, leave_battlefield, sacrifice_to_graveyard
from ..effects.stats import can_be_targeted, controller_idx, enchantment_count, has_keyword, permanent_power, permanent_toughness
from ..effects.tokens import (
    ELDRAZI_SPAWN_TOKEN_CARD_DEF, FOOD_TOKEN_CARD_DEF, activate_food_sac, create_token,
)
from ..effects import undercity
from ..effects.win_check import deal_damage, gain_life, queue_damage_life_triggers
from ..mana import COLORS, discount_departing_source, tap_summoning_locked

GREEN_CARD_CATALOG = {
    "Forest": CardDef("Forest", CardType.LAND, None, EffectId.FOREST, basic=True, subtypes=("Forest",)),
    # Enters tapped unless you control 3+ other Forests; untapped entry
    # creates a Food token. Has the Forest subtype itself.
    "Gingerbread Cabin": CardDef(
        "Gingerbread Cabin", CardType.LAND, None, EffectId.GINGERBREAD_CABIN, subtypes=("Forest",),
    ),
    "Generous Ent": CardDef(
        "Generous Ent", CardType.CREATURE, {"generic": 5, "G": 1}, EffectId.GENEROUS_ENT,
        forestcycling_cost={"generic": 1}, power=5, toughness=7,
        subtypes=("Treefolk",),
    ),
    "Masked Vandal": CardDef(
        "Masked Vandal", CardType.CREATURE, {"generic": 1, "G": 1}, EffectId.MASKED_VANDAL, power=1, toughness=3,
        subtypes=("Shapeshifter",), changeling=True,  # every creature type (cards.has_creature_type)
    ),
    "Saruli Caretaker": CardDef(
        "Saruli Caretaker", CardType.CREATURE, {"G": 1}, EffectId.SARULI_CARETAKER, defender=True, power=0, toughness=3,
        subtypes=("Dryad",),
    ),
    "Overgrown Battlement": CardDef(
        "Overgrown Battlement", CardType.CREATURE, {"generic": 1, "G": 1}, EffectId.OVERGROWN_BATTLEMENT, defender=True,
        power=0, toughness=4,
        subtypes=("Wall",),
    ),
    "Wall of Roots": CardDef(
        "Wall of Roots", CardType.CREATURE, {"generic": 1, "G": 1}, EffectId.WALL_OF_ROOTS, defender=True,
        power=0, toughness=5,
        subtypes=("Plant", "Wall"),
    ),
    "Sagu Wildling": CardDef(
        "Sagu Wildling", CardType.CREATURE, {"generic": 4, "G": 1}, EffectId.SAGU_WILDLING, power=3, toughness=3,
        subtypes=("Dragon",),
    ),
    "Gatecreeper Vine": CardDef(
        "Gatecreeper Vine", CardType.CREATURE, {"generic": 1, "G": 1}, EffectId.GATECREEPER_VINE, defender=True,
        power=0, toughness=2,
        subtypes=("Plant",),
    ),
    "Nyxborn Hydra": CardDef("Nyxborn Hydra", CardType.CREATURE, {"G": 1}, EffectId.NYXBORN_HYDRA, power=0, toughness=1, subtypes=("Hydra",), enchantment=True),
    "Quirion Ranger": CardDef("Quirion Ranger", CardType.CREATURE, {"G": 1}, EffectId.QUIRION_RANGER, power=1, toughness=1, subtypes=("Elf", "Ranger")),
    "Winding Way": CardDef("Winding Way", CardType.SORCERY, {"generic": 1, "G": 1}, EffectId.WINDING_WAY),
    "Lead the Stampede": CardDef("Lead the Stampede", CardType.SORCERY, {"generic": 2, "G": 1}, EffectId.LEAD_THE_STAMPEDE),
    "Land Grant": CardDef("Land Grant", CardType.SORCERY, {"generic": 1, "G": 1}, EffectId.LAND_GRANT),
    "Crop Rotation": CardDef("Crop Rotation", CardType.INSTANT, {"G": 1}, EffectId.CROP_ROTATION),
    "Ancient Stirrings": CardDef("Ancient Stirrings", CardType.SORCERY, {"G": 1}, EffectId.ANCIENT_STIRRINGS),
    "Bramble Wurm": CardDef(
        "Bramble Wurm", CardType.CREATURE, {"generic": 6, "G": 1}, EffectId.BRAMBLE_WURM, power=7, toughness=6,
        gy_ability_cost={"generic": 2, "G": 1},
        subtypes=("Wurm",),
    ),

    # --- boggles deck ---
    "Gladecover Scout": CardDef(
        "Gladecover Scout", CardType.CREATURE, {"G": 1}, EffectId.GLADECOVER_SCOUT, power=1, toughness=1,
        # Real type line is "Creature -- Elf Scout"; it carried no subtypes here, so Elf-counting cards (Priest of
        # Titania / Wellwisher / Timberwatch Elf) ignored it. Corrected 2026-11-12 (repo owner).
        subtypes=("Elf", "Scout"),
    ),
    "Silhana Ledgewalker": CardDef(
        "Silhana Ledgewalker", CardType.CREATURE, {"generic": 1, "G": 1}, EffectId.SILHANA_LEDGEWALKER,
        power=1, toughness=1,
        subtypes=("Elf", "Rogue"),
    ),
    "Rancor": CardDef("Rancor", CardType.ENCHANTMENT, {"G": 1}, EffectId.RANCOR, subtypes=("Aura",)),
    "Ancestral Mask": CardDef("Ancestral Mask", CardType.ENCHANTMENT, {"generic": 2, "G": 1}, EffectId.ANCESTRAL_MASK, subtypes=("Aura",)),
    "Utopia Sprawl": CardDef("Utopia Sprawl", CardType.ENCHANTMENT, {"G": 1}, EffectId.UTOPIA_SPRAWL, subtypes=("Aura",)),
    "Abundant Growth": CardDef("Abundant Growth", CardType.ENCHANTMENT, {"G": 1}, EffectId.ABUNDANT_GROWTH, subtypes=("Aura",)),
    "Malevolent Rumble": CardDef(
        "Malevolent Rumble", CardType.SORCERY, {"generic": 1, "G": 1}, EffectId.MALEVOLENT_RUMBLE,
    ),
    # One-sided fight: your creature deals its power to an opponent's
    # creature (trample overflow to its controller). Requires 2 players.
    "Ram Through": CardDef("Ram Through", CardType.INSTANT, {"generic": 1, "G": 1}, EffectId.RAM_THROUGH),

    # --- G3: jund_wildfire ---
    "Pulse of Murasa": CardDef("Pulse of Murasa", CardType.INSTANT, {"generic": 2, "G": 1}, EffectId.PULSE_OF_MURASA),

    # --- G9: elves ---
    "Llanowar Elves": CardDef("Llanowar Elves", CardType.CREATURE, {"G": 1}, EffectId.LLANOWAR_ELVES, power=1, toughness=1, subtypes=("Elf", "Druid")),
    "Fyndhorn Elves": CardDef("Fyndhorn Elves", CardType.CREATURE, {"G": 1}, EffectId.FYNDHORN_ELVES, power=1, toughness=1, subtypes=("Elf", "Druid")),
    "Priest of Titania": CardDef("Priest of Titania", CardType.CREATURE, {"generic": 1, "G": 1}, EffectId.PRIEST_OF_TITANIA, power=1, toughness=1, subtypes=("Elf", "Druid")),
    "Wellwisher": CardDef("Wellwisher", CardType.CREATURE, {"generic": 1, "G": 1}, EffectId.WELLWISHER, power=1, toughness=1, subtypes=("Elf",)),
    "Timberwatch Elf": CardDef("Timberwatch Elf", CardType.CREATURE, {"generic": 2, "G": 1}, EffectId.TIMBERWATCH_ELF, power=1, toughness=2, subtypes=("Elf",)),

    # --- G12: initiative (elves) ---
    "Avenging Hunter": CardDef("Avenging Hunter", CardType.CREATURE, {"generic": 4, "G": 1}, EffectId.AVENGING_HUNTER, power=5, toughness=4, subtypes=("Dragon", "Ranger")),
}


def _is_elf(permanent):
    return has_creature_type(permanent.card_def, "Elf")


def _count_elves(state):
    """Elves on both players' battlefields (Priest of Titania / Wellwisher /
    Timberwatch Elf's shared count)."""
    return sum(1 for player in state.players for p in player.battlefield if _is_elf(p))


def wellwisher_activate(state, permanent):
    """{T}: You gain 1 life for each Elf on the battlefield (counted at
    resolution)."""
    tap_for_cost(state, permanent)
    push_ability_to_stack(state, permanent.card_def, lambda st: gain_life(st, _count_elves(st)), source=permanent)


def timberwatch_elf_activate(state, permanent):
    """{T}: Target creature gets +X/+X until end of turn, X = # Elves on the
    battlefield (counted at resolution). Target locked at activation; the
    {T} is paid after it (602.2b)."""
    add_cast_cost(state, lambda s, done: (tap_for_cost(s, permanent), done(s)))
    idx = state.active_idx

    def _on_target(state, descriptor):
        captured = capture_any_target(state, descriptor)

        def _resolve(st, cd):
            if captured is None or not target_still_legal(st, captured):
                _log_target_fizzle(st, cd, None)
                return
            x = _count_elves(st)
            captured[1].temp_power += x
            captured[1].temp_toughness += x
            st.log_event("pump", target=(captured[1].card_def.name, captured[1].slot), amount=x)

        push_to_stack(state, permanent.card_def, _resolve, reserves_hand_card=False, is_spell=False,
                      targets=() if captured is None else (captured,), source=permanent)

    resolution.begin_choose_any_target(
        state, lambda p: p.card_type == CardType.CREATURE and can_be_targeted(state, p, idx),
        _on_target, allow_players=False,
    )

# Roost Seek, Sagu Wildling's Omen spell: the characteristics the card has
# on the stack when cast as an Omen. Not registered in GREEN_CARD_CATALOG --
# the card everywhere else is the Sagu Wildling creature above; only reached
# via SAGU_WILDLING's "omen" registry spec.
ROOST_SEEK_CARD_DEF = CardDef("Roost Seek", CardType.SORCERY, {"G": 1}, EffectId.ROOST_SEEK)


def _is_forest_card(card_def):
    """Has the Forest land subtype ("a Forest card", "Enchant Forest"): a basic Forest, Gingerbread Cabin, Wooded
    Ridgeline -- not just a card named Forest."""
    return "Forest" in card_subtypes(card_def)


def _search_for_a_forest_card(state):
    """"Search your library for a Forest card, reveal it, put it into your hand, then shuffle": which Forest card is
    the player's choice (a search_fetch decision)."""
    resolution.begin_search_fetch(state, _is_forest_card, find_to_hand)


def _is_defender(permanent):
    return permanent.card_def.extra.get("defender", False)


def forestcycle_generous_ent(state, card_def):
    """{1}, discard from hand (the cost): search library for a Forest card
    to hand, shuffle -- the effect, an ability on the stack (702.29a)."""
    discard_from_hand_to_graveyard(state, card_def)
    push_ability_to_stack(state, card_def, _search_for_a_forest_card)


def _wall_of_roots_mana_available(state, permanent):
    """Enforces "Activate only once each turn" (real card has no {T} cost;
    the registry's mana_no_tap flag skips the tap itself)."""
    return not permanent.flags.get("used_this_turn", False)


def _wall_of_roots_on_tap(state, permanent):
    """Adds a -0/-1 counter; death from toughness reaching 0 is handled by
    the ordinary state-based-action check, not bespoke logic here."""
    permanent.flags["used_this_turn"] = True
    permanent.counters["-0/-1"] = permanent.counters.get("-0/-1", 0) + 1


def cast_roost_seek(state, card_def):
    """Roost Seek, Sagu Wildling's Omen: "Search your library for a basic
    land card, reveal it, put it into your hand, then shuffle. (Also
    shuffle this card.)" -- `card_def` is the spell (ROOST_SEEK_CARD_DEF);
    the card itself, Sagu Wildling, is shuffled into the library instead of
    going to the graveyard (the Omen rule), as the last part of the
    resolution like any spell's move (608.2n): on the stack during the
    search, so not in the library being searched.
    game.effects.stack.finish_resolution does it. The creature can be cast
    once it is drawn again."""
    state.resolving_entry["goes_to"] = "library"
    resolution.begin_search_fetch(state, lambda c: c.card_type == CardType.LAND and c.extra.get("basic", False), find_to_hand)


def gatecreeper_vine_etb(state):
    """ETB: may search a basic land or Gate card to hand, optional even with
    a legal target. No Gate cards exist in this pool yet; the predicate stays
    correct if one is added."""
    resolution.begin_search_fetch(
        state, lambda c: c.card_type == CardType.LAND and (c.extra.get("basic", False) or "Gate" in card_subtypes(c)),
        find_to_hand, optional=True,
    )


NYXBORN_HYDRA_MAX_X = 10  # ponytail: bounds the action table only; plan_payment masks unaffordable X. Raise if this ever binds in a real game.


def cast_nyxborn_hydra_creature(x):
    """{X}{G} cast: ETB with X +1/+1 counters on the 0/1 base. Returns the
    (state, card_def) resolve callable that build_action_table's x_cast_modes
    loop expects, one closure per X value."""
    def resolve(state, card_def):
        permanent = cast_permanent_from_hand(state, card_def)
        if x:
            permanent.counters["+1/+1"] = x
    return resolve


def cast_nyxborn_hydra_bestow(x):
    """Bestow: {G}{G}{X}, enchant target creature (any creature, either side
    -- no "you control" restriction). Cast as an Aura via cast_aura, with a
    precast target choice.

    on_attached sets type_override=ENCHANTMENT (so combat eligibility,
    state-based death, and "another creature" checks treat it as NOT a
    creature while attached) and X +1/+1 counters, which pt_bonus/
    toughness_bonus read back dynamically to size the bonus. Falling off is
    handled by state_based.orphan_unattached_auras' becomes_creature_when_orphaned
    branch, not here.

    no_target_fallback (702.103e): if there's no legal creature to enchant
    at resolution, the spell does NOT fizzle to the graveyard like an
    ordinary Aura -- it enters the battlefield as a creature with its X
    +1/+1 counters instead, reusing cast_nyxborn_hydra_creature directly."""
    def resolve(state, card_def):
        def _on_attached(state, aura):
            aura.type_override = CardType.ENCHANTMENT
            if x:
                aura.counters["+1/+1"] = x
        cast_aura(state, card_def, lambda p: p.card_type == CardType.CREATURE, on_attached=_on_attached,
                  no_target_fallback=cast_nyxborn_hydra_creature(x))
    return resolve


def cast_land_grant(state, card_def):
    """Search library for a Forest card, put to hand, shuffle. The pure effect,
    shared by the normal {1}{G} cast (already deferred by drl_env.
    _cast_execute's mana push) and the free alt-cost cast below (which
    pushes itself) -- they differ only in cost/stack handling, not the
    effect."""
    discard_from_hand_to_graveyard(state, card_def)
    _search_for_a_forest_card(state)


def cast_land_grant_alt(state, card_def):
    """Free alt-cost path: nothing to pay, so pushes itself to the stack
    immediately (drl_env._alt_cast_execute begins the cast with an empty
    cost, as for Snuff Out's alternative cost). The hand it reveals goes
    into the public game record (game.record) before its cast event, as
    every cost does (601.2h, before 601.2i), and is the rest of the hand:
    the card moved to the stack first (601.2a), so the record leaves it out
    (`without`)."""
    state.record_event("reveal", owner=state.active_idx, cards=state.hand, zone="hand", reason="cost", without=card_def)
    push_to_stack(state, card_def, cast_land_grant)


def land_grant_alt_cost_legal(state):
    """Free alt-cost ("reveal your hand" instead of paying) is legal only
    with no land cards in hand. The reveal is the public game record's
    (cast_land_grant_alt; D-50, closed by it)."""
    return not any(c.card_type == CardType.LAND for c in state.hand)


def quirion_ranger_untap_legal(state, permanent):
    """Legal once each turn (used_this_turn, reset at every turn's start) with a
    Forest controlled. No {T} in the real cost, so this permanent's own
    tapped state doesn't matter."""
    if permanent.flags.get("used_this_turn", False):
        return False
    return any(_is_forest_card(p.card_def) for p in state.battlefield)


def quirion_ranger_untap_resolve(state, permanent):
    """"Return a Forest you control to its owner's hand: Untap target creature." The target (any creature, either
    battlefield, hexproof-aware) is chosen first (602.2b, 601.2c); then the cost: which Forest returns is the player's
    own choice among every eligible one (601.2h) -- Forests stop being fungible once one carries something like
    Utopia Sprawl. The untap is an activated ability on the stack and fizzles if its target has left the battlefield
    by then (608.2b) or is illegal. If the target was tapped, also discounts whatever mana it could have produced
    (mana.discount_departing_source)."""
    permanent.flags["used_this_turn"] = True

    def _pay(state, done):
        def _on_forest_chosen(state, choice):
            name, slot = choice
            forest = next(p for p in state.battlefield if p.card_def.name == name and p.slot == slot)
            leave_battlefield(state, state.players[state.active_idx], forest)
            state.hand.append(forest.card_def)
            state.log_event(
                "zone_move", permanent=(forest.card_def.name, forest.slot), from_zone="battlefield", to_zone="hand",
                reason="quirion_ranger_bounce",
            )
            state.record_event("move", perm=forest, from_zone="battlefield", to_zone="hand", reason="cost")
            done(state)

        resolution.begin_choose_permanent(state, lambda p: _is_forest_card(p.card_def), _on_forest_chosen)

    add_cast_cost(state, _pay)

    def _on_target(state, target_descriptor):
        captured = capture_any_target(state, target_descriptor)

        def _resolve(state, card_def):
            if captured is None or not target_still_legal(state, captured):
                where = (captured[1].card_def.name, captured[1].slot) if captured is not None else None
                _log_target_fizzle(state, card_def, where)
                return
            target = captured[1]
            was_tapped = target.tapped
            if was_tapped:
                # Free untap -- excuse any floating mana this source could have produced.
                discount_departing_source(state, target, controller_idx(state, target))
            set_tapped(state, target, False, reason="quirion_ranger")

        push_to_stack(state, permanent.card_def, _resolve, reserves_hand_card=False, is_spell=False,  # activated ability -- not a spell
                      targets=() if captured is None else (captured,), source=permanent)

    resolution.begin_choose_any_target(
        state,
        lambda p: p.card_type == CardType.CREATURE and can_be_targeted(state, p, state.active_idx),
        _on_target,
        allow_players=False,
    )


def cast_winding_way(state, card_def):
    """"Choose creature or land. Reveal the top four cards of your library.
    Put all cards of the chosen type revealed this way into your hand and
    the rest into your graveyard." The choice is no mode (700.2): it is made
    on resolution (608.2d), so it sees whatever the top four are by then."""
    discard_from_hand_to_graveyard(state, card_def)
    resolution.begin_choose_card_type(state, _winding_way_reveal)


def _winding_way_reveal(state, chosen_type):
    revealed = state.library[:4]
    del state.library[:4]
    if revealed:
        state.record_event("reveal", owner=state.active_idx, cards=revealed, zone="library", reason="effect")
    for card in revealed:
        if card.card_type == chosen_type:
            state.hand.append(card)
            state.record_event("move", card=card, owner=state.active_idx, from_zone="library", to_zone="hand",
                               reveal=True, reason="effect")
        else:
            state.move_card(card, state.graveyard)
            state.record_event("move", card=card, owner=state.active_idx, from_zone="library", to_zone="graveyard",
                               reason="effect")


def begin_select_to_hand(state, n, eligible_predicate, on_complete):
    """Lead the Stampede: reveal top n; model keeps (if eligible) or bottoms
    each card in turn, then orders any 2+ bottomed cards. Mirrors
    resolution.begin_scry_surveil's shape, except kept cards go to hand and
    only eligible cards may be kept."""
    revealed = state.library[:n]
    del state.library[:n]
    if revealed:  # looked at: the caster's alone, in the public game record
        state.record_event("look", owner=state.active_idx, looker=state.active_idx, cards=revealed)
    resolution.begin_resolution(
        state, "select_to_hand", on_complete,
        remaining=revealed, eligible=eligible_predicate, kept=[], disposed=[], ordered=None,
    )
    if not revealed:
        resolution.complete_resolution(state)  # empty library -- nothing to decide, complete immediately


def select_to_hand_options(state):
    """Deciding: keep (if the front card is eligible) or bottom. Ordering
    (remaining empty, 2+ disposed): one option per distinct name still
    waiting to be bottomed."""
    pending = state.pending_resolution
    if pending["remaining"]:
        front = pending["remaining"][0]
        return ["keep", "bottom"] if pending["eligible"](front) else ["bottom"]
    if pending["ordered"] is not None:
        return sorted({c.name for c in pending["disposed"]})
    return []


def _finish_select_to_hand(state):
    pending = state.pending_resolution
    # "You may reveal any number of creature cards": the public game record's choice, True if any was
    state.record_event("choice", player=state.active_idx, what="reveal", value=bool(pending["kept"]))
    # UNAUTHORIZED DEVIATION (D-89): "put the revealed cards into your hand. Put the rest on the bottom of your library
    # in any order": the kept cards are in hand while that order is chosen (608.2c, the text's order); here they reach
    # it only once the order is chosen -- recorded 2026-12-26.
    state.hand.extend(pending["kept"])
    disposed_final = pending["ordered"] if pending["ordered"] is not None else pending["disposed"]
    state.library.extend(disposed_final)
    # Public game record: the kept creatures are revealed; the rest go to the bottom, how many public, which not.
    state.record_event("move", cards=pending["kept"], owner=state.active_idx, from_zone="library", to_zone="hand",
                       reveal=True, reason="effect")
    state.record_event("move", cards=disposed_final, owner=state.active_idx, from_zone="library", to_zone="library",
                       to_pos="bottom", reason="effect")
    resolution.complete_resolution(state)


def execute_select_to_hand_option(state, option):
    pending = state.pending_resolution
    if pending["remaining"]:
        card = pending["remaining"].pop(0)
        (pending["kept"] if option == "keep" else pending["disposed"]).append(card)
        if pending["remaining"]:
            return  # more cards still to decide
        if len(pending["disposed"]) <= 1:
            _finish_select_to_hand(state)  # 0 or 1 bottomed -- no ordering choice to make
        else:
            pending["ordered"] = []  # 2+ bottomed -- enter the ordering phase
        return

    # Ordering phase: option is the name of the next card to bottom.
    idx = next(i for i, c in enumerate(pending["disposed"]) if c.name == option)
    pending["ordered"].append(pending["disposed"].pop(idx))
    if not pending["disposed"]:
        _finish_select_to_hand(state)


def cast_lead_the_stampede(state, card_def):
    """{2}{G}: look at top 5, may reveal any number of creatures to hand,
    rest to the bottom in any order."""
    discard_from_hand_to_graveyard(state, card_def)
    begin_select_to_hand(state, 5, lambda c: c.card_type == CardType.CREATURE, on_complete=lambda s: None)


def is_colorless(card_def):
    """No colored mana symbol in the mana cost (202.2; no card here has a color indicator)."""
    if card_def.cast_cost is None:
        return True  # a land -- no mana cost, therefore colorless
    return not any(k in COLORS for k in card_def.cast_cost)


def cast_crop_rotation(state, card_def):
    """{G}, sacrifice a land: search library for a land, put it onto the
    battlefield (its own tapped/ETB rules apply), shuffle.

    The sacrifice is an additional cost, paid before the spell is fully
    cast -- this function runs at the cast (precast_choice), not deferred
    onto the stack; begin_sacrifice takes the mana first, so the land that
    tapped for {G} may be the one sacrificed. Only the search (the spell's
    actual effect) is pushed to the stack; the card stays on it (reserved
    in hand) until it resolves."""
    def _on_sacrificed(state, _ok):
        def _resolve(state, card_def):
            discard_from_hand_to_graveyard(state, card_def)

            def _on_fetch_chosen(state, land_name):
                found = find_and_remove_by_name(state, land_name)
                shuffle_library(state, record=False)
                if found:
                    enters_battlefield(state, found, record_from_zone="library")
                state.record_event("shuffle", owner=state.active_idx)  # "put that card onto the battlefield, then shuffle"

            resolution.begin_search_fetch(state, lambda c: c.card_type == CardType.LAND, _on_fetch_chosen)

        push_to_stack(state, card_def, _resolve)

    resolution.begin_sacrifice(
        state,
        lambda p: p.card_def.card_type == CardType.LAND,
        1,
        _on_sacrificed,
    )


def begin_ancient_stirrings(state, revealed, on_complete):
    """Model picks at most one colorless card from `revealed`, or declines
    -- a single decision, not a sequential walk like scry/surveil -- then,
    with 2+ cards left, orders them onto the bottom one name at a time
    ("in any order"; `ordered` is None until then). on_complete(state,
    chosen_card_or_None) runs once the last card is bottomed. `revealed`
    is looked at, the caster's alone in the public game record."""
    if revealed:
        state.record_event("look", owner=state.active_idx, looker=state.active_idx, cards=revealed)
    resolution.begin_resolution(state, "ancient_stirrings", on_complete, revealed=revealed, ordered=None, chosen=None)


def ancient_stirrings_options(state):
    pending = state.pending_resolution
    if pending["ordered"] is not None:
        return sorted({c.name for c in pending["revealed"]})  # ordering: the next card to bottom
    eligible_names = sorted({c.name for c in pending["revealed"] if is_colorless(c)})
    return eligible_names + ["decline"]


def _finish_ancient_stirrings(state):
    pending = state.pending_resolution
    bottomed = (pending["ordered"] or []) + pending["revealed"]
    state.library.extend(bottomed)
    state.record_event("move", cards=bottomed, owner=state.active_idx, from_zone="library", to_zone="library",
                       to_pos="bottom", reason="effect")
    resolution.complete_resolution(state, pending["chosen"])


def execute_ancient_stirrings_option(state, option):
    pending = state.pending_resolution
    revealed = pending["revealed"]
    if pending["ordered"] is not None:
        pending["ordered"].append(revealed.pop(next(i for i, c in enumerate(revealed) if c.name == option)))
        if len(revealed) <= 1:
            _finish_ancient_stirrings(state)
        return
    # "You may reveal a colorless card from among them": the public game record's choice
    state.record_event("choice", player=state.active_idx, what="reveal", value=option != "decline")
    if option != "decline":
        pending["chosen"] = revealed.pop(next(i for i, c in enumerate(revealed) if c.name == option))
    if len(revealed) <= 1:
        _finish_ancient_stirrings(state)  # 0 or 1 left -- no order to choose
    else:
        pending["ordered"] = []  # the rest (all of it, if declined) goes to the bottom in the order chosen


def cast_ancient_stirrings(state, card_def):
    """{G}: look at top 5, may reveal a colorless card and put it in hand,
    rest to the bottom in any order."""
    discard_from_hand_to_graveyard(state, card_def)
    top = state.library[:5]
    del state.library[:5]

    def _on_chosen(state, chosen):
        # UNAUTHORIZED DEVIATION (D-89): "put it into your hand. Then put the rest on the bottom of your library in any
        # order": the chosen card is in hand while that order is chosen; here it reaches it only once the order is
        # chosen (_finish_ancient_stirrings runs first) -- recorded 2026-12-26.
        if chosen is not None:
            state.hand.append(chosen)
            state.record_event("move", card=chosen, owner=state.active_idx, from_zone="library", to_zone="hand",
                               reveal=True, reason="effect")

    begin_ancient_stirrings(state, top, _on_chosen)


def rancor_return(state, permanent):
    """"When this Aura is put into a graveyard from the battlefield, return it
    to its owner's hand": the card that went there (400.7), so a no-op once it
    has left that graveyard (exiled in response, say)."""
    owner = state.players[permanent.flags["owner_idx"]]
    inst = permanent.flags.get("graveyard_instance")
    if inst is not None and inst in owner.graveyard:
        owner.graveyard.remove(inst)
        owner.hand.append(inst.card_def)
        state.log_event("zone_move", card=inst.name, from_zone="graveyard", to_zone="hand", reason="rancor")
        state.record_event("move", card=inst, owner=owner, from_zone="graveyard", to_zone="hand", reason="return")


def cast_rancor(state, card_def):
    cast_aura(state, card_def, lambda p: p.card_type == CardType.CREATURE)


def cast_ancestral_mask(state, card_def):
    cast_aura(state, card_def, lambda p: p.card_type == CardType.CREATURE)


def _utopia_sprawl_as_enters(state, enter):
    """"As this Aura enters, choose a color": chosen on resolution, as it enters (not on cast)."""
    resolution.begin_choose_a_color(state, lambda state, color: enter(state, {"bonus_mana_color": color}))


def cast_utopia_sprawl(state, card_def):
    """Enchant Forest (any Forest card, not any land; target chosen at cast).
    As it enters, its controller chooses a color, recorded on the Aura's
    flags; mana.py's _bonus_mana_symbols reads it to add that color
    alongside the Forest's own G whenever it's tapped."""
    cast_aura(state, card_def, lambda p: _is_forest_card(p.card_def), as_enters=_utopia_sprawl_as_enters)


def abundant_growth_attach(state, aura):
    state.draw(1)
    aura.flags["bonus_mana_colors"] = set(COLORS)  # enchanted land taps for any of the 5 colors


def cast_abundant_growth(state, card_def):
    cast_aura(state, card_def, lambda p: p.card_def.card_type == CardType.LAND, on_attached=abundant_growth_attach)


def begin_malevolent_rumble(state, revealed, on_complete):
    """Reveal top 4; model may take one permanent card to hand, then the
    rest go to the graveyard, in the printed order (D-91). Its own
    resolution kind, distinct from ancient_stirrings'
    similar-looking shape (the disposal zone differs: graveyard here,
    library bottom there)."""
    if revealed:
        state.record_event("reveal", owner=state.active_idx, cards=revealed, zone="library", reason="effect")
    resolution.begin_resolution(state, "malevolent_rumble", on_complete, revealed=revealed)


_PERMANENT_CARD_TYPES = (CardType.LAND, CardType.ARTIFACT, CardType.CREATURE, CardType.ENCHANTMENT)


def malevolent_rumble_options(state):
    revealed = state.pending_resolution["revealed"]
    eligible_names = sorted({c.name for c in revealed if c.card_type in _PERMANENT_CARD_TYPES})
    return eligible_names + ["decline"]


def execute_malevolent_rumble_option(state, option):
    # "You may put a permanent card from among them into your hand. Put the rest into your graveyard.": the public
    # game record's choice, then the card into the hand, then the rest into the graveyard, in that order (D-91)
    state.record_event("choice", player=state.active_idx, what="put_in_hand", value=option != "decline")
    revealed = state.pending_resolution["revealed"]
    chosen = None
    if option != "decline":
        chosen = revealed.pop(next(i for i, c in enumerate(revealed) if c.name == option))
        state.hand.append(chosen)
        state.record_event("move", card=chosen, owner=state.active_idx, from_zone="library", to_zone="hand",
                           reveal=True, reason="effect")
    for c in revealed:  # order is never read again
        state.move_card(c, state.graveyard)
    state.record_event("move", cards=revealed, owner=state.active_idx, from_zone="library", to_zone="graveyard",
                       reason="effect")
    resolution.complete_resolution(state, chosen)


def cast_malevolent_rumble(state, card_def):
    """{1}{G}: reveal top 4, may take one permanent card to hand, rest to
    graveyard, then create a 0/1 Eldrazi Spawn token: the printed order, all
    as it resolves (D-91: the token came first, before the choice). The
    spell itself goes to its graveyard last (608.2n). No Madness (real card
    has none)."""
    discard_from_hand_to_graveyard(state, card_def)
    top = state.library[:4]
    del state.library[:4]
    begin_malevolent_rumble(state, top, lambda s, _chosen: create_token(s, ELDRAZI_SPAWN_TOKEN_CARD_DEF))


def activate_bramble_wurm_gy(state, inst):
    """{2}{G}, exile this card from your graveyard: gain 5 life. Exiling
    from the graveyard is a cost, paid after the {2}{G} (601.2g-h); the life
    gain is the effect and goes on the stack.

    inst: the exact graveyard CardInstance this ability belongs to -- see
    black_cards.flashback_dread_return."""
    state.graveyard.remove(inst)
    state.players[state.active_idx].put_in_exile(inst)
    state.record_event("move", card=inst, owner=state.active_idx, from_zone="graveyard", to_zone="exile",
                       reason="cost")
    push_ability_to_stack(state, inst, lambda st: gain_life(st, 5))


def _ram_through_extra_legal(state):
    """Legal only with both a creature you control and one you don't to
    target. No-op in a 1-player config (no opponent creature)."""
    if len(state.players) < 2:
        return False
    idx = state.active_idx
    mine = any(p.card_type == CardType.CREATURE and can_be_targeted(state, p, idx) for p in state.battlefield)
    theirs = any(p.card_type == CardType.CREATURE and can_be_targeted(state, p, idx) for p in state.opponent.battlefield)
    return mine and theirs


def cast_ram_through(state, card_def):
    """{1}{G} instant: target creature you control deals damage equal to its
    power to target creature you don't control; trample overflow goes to
    that creature's controller instead.

    Both targets locked at cast, rechecked at resolution -- nothing happens
    if either has left the battlefield or become illegal by then, and the
    spell fizzles only if both have (608.2b). Damage goes through
    win_check.deal_damage (deathtouch, lifelink: D-12), the overflow to the
    creature's controller included, and lethality is resolved by the shared
    state-based-action check."""
    idx = state.active_idx

    def _on_source_chosen(state, source_descriptor):
        cap_source = capture_any_target(state, source_descriptor)

        def _on_target_chosen(state, target_descriptor):
            cap_target = capture_any_target(state, target_descriptor)

            def _resolve(state, card_def):
                discard_from_hand_to_graveyard(state, card_def)  # Ram Through itself -> graveyard
                source_legal = cap_source is not None and target_still_legal(state, cap_source)
                target_legal = cap_target is not None and target_still_legal(state, cap_target)
                if not (source_legal and target_legal):
                    where = (cap_target[1].card_def.name, cap_target[1].slot) if cap_target is not None else None
                    # one target still legal: it resolves and does nothing; neither: it fizzles (608.2b)
                    _log_target_fizzle(state, card_def, where, record=not (source_legal or target_legal))
                    return
                source, target = cap_source[1], cap_target[1]
                power = permanent_power(state, source)
                if power <= 0:
                    return  # deals 0 damage -- nothing happens
                if has_keyword(state, source, "trample"):
                    # excess beyond lethal damage; from a deathtouch source, 1 is lethal
                    lethal = 1 if has_keyword(state, source, "deathtouch") else max(
                        permanent_toughness(state, target) - target.damage_marked, 0)
                    to_creature = min(power, lethal)
                    to_controller = power - to_creature
                else:
                    to_creature, to_controller = power, 0
                deal_damage(state, source, to_creature, permanent=target, life_triggers=False)
                state.log_event(
                    "fight_damage", source=(source.card_def.name, source.slot),
                    target=(target.card_def.name, target.slot), amount=to_creature,
                    trample_excess_to_controller=to_controller,
                )
                if to_controller > 0:
                    deal_damage(state, source, to_controller, player_idx=controller_idx(state, target), life_triggers=False)
                queue_damage_life_triggers(state, source, power)  # one damage event: one Armadillo Cloak trigger
                check_state_based_actions(state)  # a no-op while this resolves: the priority round's check kills (704.3)

            push_to_stack(state, card_def, _resolve, targets=tuple(t for t in (cap_source, cap_target) if t is not None))

        # Second target: a creature you don't control, hexproof/shroud-aware.
        resolution.begin_choose_any_target(
            state,
            lambda p: p not in state.battlefield and p.card_type == CardType.CREATURE and can_be_targeted(state, p, idx),
            _on_target_chosen,
            allow_players=False,
        )

    # First target: a creature you control. Shroud blocks even your own
    # creature; hexproof only stops opponents.
    resolution.begin_choose_any_target(
        state,
        lambda p: p in state.battlefield and p.card_type == CardType.CREATURE and can_be_targeted(state, p, idx),
        _on_source_chosen,
        allow_players=False,
    )


def masked_vandal_etb(state, permanent):
    """When Masked Vandal enters, you may exile a creature card from your
    graveyard. If you do, exile target artifact or enchantment an opponent
    controls. (Changeling is cards.has_creature_type.)

    The target (opponent artifact/enchantment) is chosen and captured at
    trigger time; with no legal target the ability isn't put on the stack
    (603.3d). At resolution the target is checked first: with its only
    target gone the ability doesn't resolve (608.2b), so nothing is
    offered and nothing is exiled. Otherwise the "may exile" choice, and if
    taken, the exile of the target. Declining the graveyard exile is not
    itself a fizzle. D-84, fixed in the deviation batch (owner,
    2026-12-28)."""
    if len(state.players) < 2:
        return

    def _targetable(p):
        return ((is_artifact(p.card_def) or p.card_type == CardType.ENCHANTMENT or is_enchantment(p.card_def))
                and can_be_targeted(state, p, state.active_idx))

    if not any(_targetable(p) for p in state.opponent.battlefield):
        return  # no legal target -> not put on the stack (603.3d)

    def _on_target(state, choice):
        if choice is None:
            return  # unreachable: legality confirmed above
        tname, tslot = choice
        target = next(p for p in state.opponent.battlefield if p.card_def.name == tname and p.slot == tslot)  # captured at promotion

        def _resolve(state, card_def):
            if not target_still_legal(state, ("creature", target)):
                _log_target_fizzle(state, card_def, (target.card_def.name, target.slot))
                return  # 608.2b: its only target is gone, so none of it happens

            def _after_gy(state, chosen):
                if chosen is None:
                    return  # declined -- "if you do" doesn't happen
                state.graveyard.remove(chosen)  # exile the chosen creature
                state.players[state.active_idx].put_in_exile(chosen)
                state.log_event("zone_move", card=chosen.name, from_zone="graveyard", to_zone="exile", reason="masked_vandal")
                state.record_event("move", card=chosen, owner=state.active_idx, from_zone="graveyard",
                                   to_zone="exile", reason="exile")
                # The target was legal as the ability began to resolve (checked above).
                owner = next((pl for pl in state.players if target in pl.battlefield), None)
                if owner is None:
                    return  # it left during the resolution itself: a new object, nothing to exile (400.7)
                leave_battlefield(state, owner, target)
                owner.put_in_exile(target)  # a token ceases to exist instead
                state.log_event(
                    "zone_move", permanent=(target.card_def.name, target.slot), from_zone="battlefield",
                    to_zone="exile", reason="masked_vandal",
                )
                state.record_event("move", perm=target, from_zone="battlefield", to_zone="exile", reason="exile")

            resolution.begin_choose_graveyard_card(state, lambda c: c.card_type == CardType.CREATURE, _after_gy, optional=True,
                                                   may="exile")

        push_to_stack(state, permanent.card_def, _resolve, reserves_hand_card=False, is_spell=False,
                      triggered=True, targets=(("creature", target),), source=permanent)  # ETB effect -- not a spell

    resolution.begin_choose_opponent_permanent(state, _targetable, _on_target)


def _gingerbread_cabin_enters_tapped(state):
    """Enters tapped unless controlling 3+ other Forests. Counts
    Forest-subtype permanents already on the battlefield (this Cabin isn't
    added yet, so all counted are genuinely "other")."""
    forests = sum(1 for p in state.battlefield if "Forest" in card_subtypes(p.card_def))
    return forests < 3


def gingerbread_cabin_etb(state, permanent):
    """Untapped entry creates a Food token. Reads flags["entered_tapped"]
    (set by enters_battlefield) rather than current tapped state, which a
    later mana tap could flip before this ETB resolves."""
    if not permanent.flags.get("entered_tapped", False):
        create_token(state, FOOD_TOKEN_CARD_DEF)


def _pulse_of_murasa_eligible(card_def):
    return card_def.card_type in (CardType.CREATURE, CardType.LAND)


def cast_pulse_of_murasa(state, card_def):
    """{2}{G}: return target creature or land card from a graveyard to its
    owner's hand; gain 6 life. Target chosen at cast from either player's
    graveyard, rechecked at resolution -- fizzles (no lifegain) if it's
    since left (608.2b). The card returns to its owner's hand. The target is
    the exact card chosen (begin_choose_graveyard_card), so same-named cards
    are distinct choices."""
    def _on_chosen(state, chosen):
        def _resolve(state, card_def):
            discard_from_hand_to_graveyard(state, card_def)  # Pulse itself -> caster's graveyard
            # fizzle (608.2b) if the locked instance has since left the graveyard
            owner_idx = (next((i for i, pl in enumerate(state.players) if chosen in pl.graveyard), None)
                         if chosen is not None else None)
            if owner_idx is None:
                _log_target_fizzle(state, card_def, None)  # target left the graveyard -> fizzle, no lifegain
                return
            state.players[owner_idx].graveyard.remove(chosen)
            state.players[owner_idx].hand.append(chosen.card_def)  # to its OWNER's hand (hand DEFERRED -- CardDef)
            state.log_event("zone_move", card=chosen.name, from_zone="graveyard", to_zone="hand", reason="pulse_of_murasa")
            state.record_event("move", card=chosen, owner=owner_idx, from_zone="graveyard", to_zone="hand",
                               reason="return")
            gain_life(state, 6)  # caster (active_idx at resolution) gains

        push_to_stack(state, card_def, _resolve, targets=() if chosen is None else (("graveyard_card", chosen),))

    combined = [c for pl in state.players for c in pl.graveyard]  # A graveyard = either player's
    resolution.begin_choose_graveyard_card(state, _pulse_of_murasa_eligible, _on_chosen, graveyard=combined)


GREEN_EFFECT_REGISTRY = {
    EffectId.FOREST: {
        "mana": ("fixed", "G"),
    },
    EffectId.PULSE_OF_MURASA: {
        "cast": {
            "resolve": lambda state, card_def: cast_pulse_of_murasa(state, card_def),
            "extra_legal": lambda state: any(
                _pulse_of_murasa_eligible(c) for pl in state.players for c in pl.graveyard),  # A graveyard, either player
            "precast_choice": True,  # target graveyard card locked at cast
        },
        "pending_kinds": {"choose_graveyard_card"},
    },
    # --- G9: elves ---
    EffectId.LLANOWAR_ELVES: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "mana": ("fixed", "G"),  # {T}: Add {G}
    },
    EffectId.FYNDHORN_ELVES: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "mana": ("fixed", "G"),  # {T}: Add {G}
    },
    EffectId.PRIEST_OF_TITANIA: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "mana": ("count_all", "G", _is_elf),  # {T}: Add {G} for each Elf on the battlefield (both sides)
    },
    EffectId.WELLWISHER: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "activated_abilities": {
            "lifegain": {  # {T}: gain 1 life per Elf
                "legal": lambda state, permanent: not permanent.tapped and not tap_summoning_locked(state, permanent),  # summoning-sickness gated (302.6)
                "taps": True, "resolve": lambda state, permanent: wellwisher_activate(state, permanent),
            },
        },
    },
    EffectId.TIMBERWATCH_ELF: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "activated_abilities": {
            "pump": {  # {T}: target creature +X/+X (X = # Elves) until EOT
                "legal": lambda state, permanent: not permanent.tapped and not tap_summoning_locked(state, permanent),  # summoning-sickness gated (302.6)
                "taps": True, "resolve": lambda state, permanent: timberwatch_elf_activate(state, permanent),
            },
        },
        "pending_kinds": {"choose_any_target"},
    },
    EffectId.GINGERBREAD_CABIN: {
        "mana": ("fixed", "G"),
        "enters_tapped": _gingerbread_cabin_enters_tapped,  # callable(state) -- see enters_battlefield
        "etb_trigger": lambda state, permanent: gingerbread_cabin_etb(state, permanent),
    },
    EffectId.GENEROUS_ENT: {
        # Reach + ETB creates a Food token, alongside its Forestcycling {1}.
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "keywords": {"reach"},
        "etb_trigger": lambda state, permanent: create_token(state, FOOD_TOKEN_CARD_DEF),
        "forestcycle": {
            "cost_key": "forestcycling_cost",
            "resolve": lambda state, card_def: forestcycle_generous_ent(state, card_def),
        },
        "pending_kinds": {"search_fetch"},
    },
    EffectId.FOOD_TOKEN: {
        # "{2}, {T}, Sacrifice: gain 3 life." Only ever created by Generous
        # Ent's ETB.
        "activated_abilities": {
            "sac": {
                "cost_key": "sac_ability_cost",
                "taps": True, "resolve": lambda state, permanent: activate_food_sac(state, permanent),
            },
        },
    },
    EffectId.MASKED_VANDAL: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        # "you may exile a creature card from your graveyard. If you do,
        # exile target artifact or enchantment an opponent controls."
        "etb_trigger": lambda state, permanent: masked_vandal_etb(state, permanent),
        "etb_targets": True,  # target chosen at promotion; the "you may exile a creature" + fizzle at resolution
        "pending_kinds": {"choose_graveyard_card", "choose_opponent_permanent"},
    },
    EffectId.SARULI_CARETAKER: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "mana": ("flexible", set(COLORS)),
        # CONFIRMED WITH REPO OWNER (2026-08-23, after repeat confusion on this
        # exact point across multiple sessions): the full, correct activation
        # cost is "{T}, Tap an untapped creature you control: Add one mana of
        # any color" -- TWO tap costs. Saruli DOES tap itself; no
        # "mana_no_tap" entry here is correct and must stay that way. Do not
        # "fix" this again.
        #
        # The untapped-creature half is a cost choice made as the cost is paid
        # (601.2h), so the agent picks which. Two sequential steps (tap choice,
        # then color choice) via a mana_subdecision (drl_env._mana_extra_choose_legal/
        # _execute) -- separate from pending_resolution, so it can run while a
        # payment is open (605.3a) without clobbering it. See
        # state.mana_subdecision's own docstring.
        "mana_extra_choose": lambda p: p.card_type == CardType.CREATURE,
    },
    EffectId.OVERGROWN_BATTLEMENT: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "mana": ("count", "G", _is_defender),
    },
    EffectId.WALL_OF_ROOTS: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "mana": ("fixed", "G"),
        "mana_no_tap": True,
        "mana_extra_available": lambda state, permanent: _wall_of_roots_mana_available(state, permanent),
        "on_tap": lambda state, permanent: _wall_of_roots_on_tap(state, permanent),
        # One more -0/-1 counter than it currently has -- mirrors
        # state_based.check_state_based_actions' own death condition
        # (damage_marked >= toughness) exactly, so a Wall already carrying
        # combat damage this turn is correctly judged lethal sooner too.
        "mana_tap_removes_self": lambda state, permanent: (
            permanent.damage_marked >= permanent_toughness(state, permanent) - 1
        ),
    },
    EffectId.SAGU_WILDLING: {
        # {4}{G} 3/3 Dragon, Flying, ETB gain 3 -- or cast as its Omen, Roost Seek ({G} sorcery).
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "omen": {
            "card_def": ROOST_SEEK_CARD_DEF,
            "cost": {"G": 1},
            "resolve": lambda state, card_def: cast_roost_seek(state, card_def),
        },
        "etb_trigger": lambda state, permanent: gain_life(state, 3),
        "keywords": {"flying"},
        "pending_kinds": {"search_fetch"},  # Roost Seek's search
    },
    EffectId.GATECREEPER_VINE: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "etb_trigger": lambda state, permanent: gatecreeper_vine_etb(state),
        "pending_kinds": {"search_fetch"},
    },
    EffectId.NYXBORN_HYDRA: {
        # Two cast modes, one action per X (0..NYXBORN_HYDRA_MAX_X) via
        # build_action_table's x_cast_modes loop.
        "x_cast_modes": {
            "creature": {"cost": {"G": 1}, "max_x": NYXBORN_HYDRA_MAX_X, "resolve": cast_nyxborn_hydra_creature},
            "bestow": {
                "cost": {"G": 2}, "max_x": NYXBORN_HYDRA_MAX_X, "precast_choice": True,
                "extra_legal": lambda state: any_creature_on_either_battlefield(state),
                "resolve": cast_nyxborn_hydra_bestow,
            },
        },
        # Reach and trample: the creature's own, and while bestowed what the
        # enchanted creature gets ("... and has reach and trample") -- an
        # Aura's registry keywords are granted to what it enchants.
        "keywords": {"reach", "trample"},
        # Read back only while Bestowed -- the bonus is this permanent's own
        # +1/+1 counters, not a fixed constant like Rancor's +2.
        "pt_bonus": lambda state, aura: aura.counters.get("+1/+1", 0),
        "toughness_bonus": lambda state, aura: aura.counters.get("+1/+1", 0),
        # Bestow fall-off: stays on the battlefield and becomes a creature
        # again, per state_based.orphan_unattached_auras' becomes_creature_when_orphaned branch.
        "becomes_creature_when_orphaned": True,
    },
    EffectId.QUIRION_RANGER: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "activated_abilities": {
            "untap": {
                "legal": lambda state, permanent: quirion_ranger_untap_legal(state, permanent),
                "taps": False, "resolve": lambda state, permanent: quirion_ranger_untap_resolve(state, permanent),
            },
        },
        # Forest choice is choose_permanent; the untap target (any creature,
        # either side) is choose_any_target.
        "pending_kinds": {"choose_permanent", "choose_any_target"},
    },
    EffectId.RAM_THROUGH: {
        "cast": {
            "resolve": lambda state, card_def: cast_ram_through(state, card_def),
            "extra_legal": lambda state: _ram_through_extra_legal(state),
            "precast_choice": True,  # both targets locked at cast; the one-sided fight waits on the stack
        },
        "pending_kinds": {"choose_any_target"},
    },
    EffectId.WINDING_WAY: {
        "cast": {"resolve": lambda state, card_def: cast_winding_way(state, card_def)},
        "pending_kinds": {"choose_card_type"},  # "Choose creature or land", on resolution
    },
    EffectId.LEAD_THE_STAMPEDE: {
        "cast": {"resolve": lambda state, card_def: cast_lead_the_stampede(state, card_def)},
        "pending_kinds": {"select_to_hand"},
    },
    EffectId.LAND_GRANT: {
        "cast": {"resolve": lambda state, card_def: cast_land_grant(state, card_def)},
        "alt_cast": {
            "extra_legal": lambda state: land_grant_alt_cost_legal(state),
            "resolve": lambda state, card_def: cast_land_grant_alt(state, card_def),
        },
        "pending_kinds": {"search_fetch"},
    },
    EffectId.CROP_ROTATION: {
        "cast": {
            "resolve": lambda state, card_def: cast_crop_rotation(state, card_def),
            "extra_legal": lambda state: any(p.card_def.card_type == CardType.LAND for p in state.battlefield),
            "cost_legal": lambda state: any(p.card_def.card_type == CardType.LAND for p in state.battlefield),
            # NOT targeted -- "sacrifice a land" is an additional cost, paid
            # alongside the {G} mana cost before the spell is fully cast.
            # Reuses precast_choice routing because it needs "resolve
            # immediately, manage its own push_to_stack," not because this
            # is a target.
            "precast_choice": True,
        },
        "pending_kinds": {"choose_permanent", "search_fetch"},
    },
    EffectId.ANCIENT_STIRRINGS: {
        "cast": {"resolve": lambda state, card_def: cast_ancient_stirrings(state, card_def)},
        "pending_kinds": {"ancient_stirrings"},
    },
    EffectId.BRAMBLE_WURM: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "etb_trigger": lambda state, permanent: gain_life(state, 5),
        # Trample + Reach; Reach lets it block flyers (combat.can_block).
        "keywords": {"trample", "reach"},
        "graveyard_ability": {
            "cost_key": "gy_ability_cost",
            "resolve": lambda state, card_def: activate_bramble_wurm_gy(state, card_def),
        },
    },

    # --- boggles deck ---
    EffectId.GLADECOVER_SCOUT: {
        # Hexproof is a real targeting restriction (stats.can_be_targeted),
        # same as Slippery Bogle.
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "keywords": {"hexproof"},
    },
    EffectId.SILHANA_LEDGEWALKER: {
        # Hexproof + "can't be blocked except by flying" (an attacker-side
        # restriction, combat.can_block) -- distinct from real flying, so
        # Silhana can't block flyers itself.
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "keywords": {"cant_be_blocked_except_by_flying", "hexproof"},
    },
    EffectId.RANCOR: {
        # Also grants trample; put into a graveyard from the battlefield, it
        # triggers to return to its owner's hand (rancor_return, a triggered
        # ability on the stack). +2/+0, power only -- no toughness_bonus (unlike the symmetric
        # +X/+X Auras: Ancestral Mask/Ethereal Armor/Cartouche of
        # Solidarity/Armadillo Cloak).
        "cast": {
            "resolve": lambda state, card_def: cast_rancor(state, card_def),
            "extra_legal": lambda state: any_creature_on_either_battlefield(state),
            "precast_choice": True,  # enchant target creature -- chosen before the stack
        },
        "pending_kinds": {"choose_any_target"},  # Aura: any creature, either side, hexproof-aware
        "pt_bonus": lambda state, aura: 2,
        "ltb_trigger": lambda state, permanent: rancor_return(state, permanent),
        "keywords": {"trample"},
    },
    EffectId.ANCESTRAL_MASK: {
        # +2/+2 per OTHER enchantment on the battlefield, either side
        # (excludes itself; Ethereal Armor counts only its controller's).
        "cast": {
            "resolve": lambda state, card_def: cast_ancestral_mask(state, card_def),
            "extra_legal": lambda state: any_creature_on_either_battlefield(state),
            "precast_choice": True,  # enchant target creature -- chosen before the stack
        },
        "pending_kinds": {"choose_any_target"},  # Aura: any creature, either side, hexproof-aware
        "pt_bonus": lambda state, aura: 2 * (enchantment_count(state, aura, everyone=True) - 1),
        "toughness_bonus": lambda state, aura: 2 * (enchantment_count(state, aura, everyone=True) - 1),
    },
    EffectId.UTOPIA_SPRAWL: {
        # Enchant Forest, target chosen at cast; the color is chosen as it enters (choose_a_color).
        "cast": {
            "resolve": lambda state, card_def: cast_utopia_sprawl(state, card_def),
            # D-49: the target pick's own filter -- a Forest on either battlefield the caster can target (303.4a).
            "extra_legal": lambda state: any(_is_forest_card(p.card_def) and can_be_targeted(state, p, state.active_idx)
                                             for player in state.players for p in player.battlefield),
            "precast_choice": True,  # enchant target Forest -- chosen before the stack
        },
        "pending_kinds": {"choose_any_target", "choose_a_color"},  # Aura: any Forest, either side, hexproof/shroud aware
    },
    EffectId.ABUNDANT_GROWTH: {
        "cast": {
            "resolve": lambda state, card_def: cast_abundant_growth(state, card_def),
            # any_land_on_either_battlefield, not just the caster's own: the
            # target predicate is "any land, either side" (real "Enchant
            # land" has no "you control" restriction) -- a land-screwed
            # caster with only an opponent's land still has a legal target
            # (601.2c).
            "extra_legal": lambda state: any_land_on_either_battlefield(state),
            "precast_choice": True,  # enchant target land -- chosen before the stack
        },
        "pending_kinds": {"choose_any_target"},  # Aura: any land, either side, hexproof/shroud aware
        # Static fact for build_action_table's pre-registration (which
        # "Tap <land> for <color>" rows exist, before any game state does)
        # -- kept in sync by hand with abundant_growth_attach's runtime
        # value (all five colors).
        "grants_mana_colors": set(COLORS),
    },
    EffectId.MALEVOLENT_RUMBLE: {
        "cast": {"resolve": lambda state, card_def: cast_malevolent_rumble(state, card_def)},
        "pending_kinds": {"malevolent_rumble"},
    },
    EffectId.ELDRAZI_SPAWN_TOKEN: {
        # "Sacrifice this token: Add {C}." -- a mana ability (605.1a) with no {T} in its cost, so summoning sickness
        # and being tapped never gate it; the sacrifice is its cost (Writhing Chrysalis's on_sacrifice sees it).
        "mana": ("fixed", "C"),
        "mana_no_tap": True,
        "on_tap": lambda state, permanent: sacrifice_to_graveyard(state, permanent),
        "mana_tap_removes_self": lambda state, permanent: True,
    },
    # --- G12: initiative / Undercity ---
    EffectId.AVENGING_HUNTER: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "keywords": {"trample"},
        # Controller takes the initiative on ETB; take_initiative also queues the venture.
        "etb_trigger": lambda state, permanent: undercity.take_initiative(state, state.active_idx),
        # Every resolution kind an Undercity venture can open, so
        # build_action_table pre-registers matching actions.
        "pending_kinds": {"choose_room", "throne_reveal", "search_fetch", "scry", "choose_any_target", "choose_target_player"},
    },
    EffectId.SKELETON_TOKEN: {"keywords": {"menace"}},  # 4/1 Undercity Catacombs Skeleton
}

