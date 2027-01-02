"""Colorless-identity card catalog: lands/artifacts with no colored mana
symbol in cost or output. COLORLESS_CARD_CATALOG (name -> CardDef) and
COLORLESS_EFFECT_REGISTRY (EffectId -> spec). Cost/type/oracle text and
power/toughness are from Scryfall.

Rooftop Percher / Boulderbranch Golem / Maelstrom Colossus / Pinnacle
Kill-Ship are cast at their real cost/stats; each one's complicating
clause is handled as follows:
- Rooftop Percher: Changeling is every creature type (cards.
  has_creature_type). Its "exile up to two target cards from graveyards" IS
  implemented (rooftop_percher_etb) -- targets chosen from either
  player's graveyard as the ability goes on the stack, exiling every
  still-present target at resolution, then gaining 3 life; if every
  chosen target has left the graveyard, the ability doesn't resolve at all
  (608.2b), so no life either.
- Boulderbranch Golem: Prototype ({3}{G} for a 3/3) is implemented as a
  second CardDef (BOULDERBRANCH_GOLEM_PROTOTYPE_CARD_DEF) offered via
  the Omen cast machinery; its ETB gains life equal to its power.
  Off the battlefield it is the normal card again (719.4).
- Maelstrom Colossus: Cascade is implemented for real (maelstrom_
  colossus_cascade), as a cast trigger: the cards it exiles wait in exile
  while the hit is cast for free through its own "cast" spec (begin_cast),
  or, for a prototype card, prototyped through its "prototype" spec if the
  caster chooses (719.3), on the stack above Colossus; the rest then go to
  the bottom. extra_legal is still checked first.
- Pinnacle Kill-Ship: Station and its ETB are both implemented for
  real. Station taps another creature you control and adds that many
  charge counters; at 7+ the permanent becomes a 7/7 flying creature
  (Permanent.type_override, read generically by every "is this a
  creature" check). The ETB is a harmless no-op with no legal target.

"mana" shapes: ("tron",) Tron's doubling rule; ("fixed", symbol) always
that symbol; ("flexible", {symbols}) caller chooses one. "filter_mana":
{"colors": {...}} marks a colored-pip filter ability -- spend one
floating pip, then choose a color -- as opposed to a plain fixed mana
source."""

from .. import registry, resolution
from ..cards import CardDef, CardType, EffectId, card_subtypes
from ..effects.casting import (
    _log_target_fizzle, capture_any_target, cast_permanent_from_hand, enters_battlefield, has_creature_target,
    target_still_legal,
)
from ..effects.stack import add_cast_cost, begin_cast, push_ability_to_stack, push_to_stack
from ..effects.shared import (
    affinity_reduction, discard_from_hand_to_graveyard, find_and_remove_by_name, find_to_hand,
 shuffle_library, tap_for_cost,
)
from ..effects.state_based import check_state_based_actions, leave_battlefield, sacrifice_to_graveyard
from ..effects.stats import can_be_targeted, permanent_power
from ..effects.tokens import activate_blood_sac, activate_clue_sac, activate_map_sac
from ..effects.win_check import deal_damage, gain_life
from ..mana import COLORS
from ..resolution import (
    begin_choose_any_target, begin_choose_graveyard_card,
    begin_choose_permanent, begin_choose_target_player, begin_choose_up_to_graveyard, begin_may_cast, begin_pay_unless,
    begin_scry_surveil, begin_search_fetch, scry, surveil,
)
from ..turn import Speed

COLORLESS_CARD_CATALOG = {
    "Urza's Mine": CardDef("Urza's Mine", CardType.LAND, None, EffectId.TRON_LAND, tron_type="Mine", subtypes=("Urza's", "Mine")),
    "Urza's Power Plant": CardDef("Urza's Power Plant", CardType.LAND, None, EffectId.TRON_LAND, tron_type="Power Plant", subtypes=("Urza's", "Power-Plant")),
    "Urza's Tower": CardDef("Urza's Tower", CardType.LAND, None, EffectId.TRON_LAND, tron_type="Tower", subtypes=("Urza's", "Tower")),
    "Tocasia's Dig Site": CardDef(
        "Tocasia's Dig Site", CardType.LAND, None, EffectId.TOCASIA_DIG_SITE,
        surveil_ability_cost={"generic": 3},
    ),
    "Conduit Pylons": CardDef("Conduit Pylons", CardType.LAND, None, EffectId.CONDUIT_PYLONS, subtypes=("Desert",)),
    "Expedition Map": CardDef(
        "Expedition Map", CardType.ARTIFACT, {"generic": 1}, EffectId.EXPEDITION_MAP, ability_cost={"generic": 2},
    ),
    "Bonder's Ornament": CardDef(
        "Bonder's Ornament", CardType.ARTIFACT, {"generic": 3}, EffectId.BONDERS_ORNAMENT,
        draw_ability_cost={"generic": 4},
    ),
    "Candy Trail": CardDef(
        "Candy Trail", CardType.ARTIFACT, {"generic": 1}, EffectId.CANDY_TRAIL, sac_ability_cost={"generic": 2},
        subtypes=("Food", "Clue"),
    ),
    "Barrels of Blasting Jelly": CardDef(
        "Barrels of Blasting Jelly", CardType.ARTIFACT, {"generic": 1}, EffectId.BARRELS_OF_BLASTING_JELLY,
        blast_ability_cost={"generic": 5},
    ),
    "Relic of Progenitus": CardDef(
        "Relic of Progenitus", CardType.ARTIFACT, {"generic": 1}, EffectId.RELIC_OF_PROGENITUS,
        draw_ability_cost={"generic": 1}, graveyard_exile_ability_cost={},
    ),
    "Lotus Petal": CardDef("Lotus Petal", CardType.ARTIFACT, {}, EffectId.LOTUS_PETAL),
    "Rooftop Percher": CardDef(
        "Rooftop Percher", CardType.CREATURE, {"generic": 5}, EffectId.ROOFTOP_PERCHER, power=3, toughness=3,
        subtypes=("Shapeshifter",), changeling=True,  # every creature type (cards.has_creature_type)
    ),
    "Boulderbranch Golem": CardDef(
        "Boulderbranch Golem", CardType.CREATURE, {"generic": 7}, EffectId.BOULDERBRANCH_GOLEM, power=6, toughness=5,
        subtypes=("Golem",),
        artifact=True,
    ),
    "Maelstrom Colossus": CardDef(
        "Maelstrom Colossus", CardType.CREATURE, {"generic": 8}, EffectId.MAELSTROM_COLOSSUS, power=7, toughness=7,
        subtypes=("Golem",),
        artifact=True,
    ),
    "Pinnacle Kill-Ship": CardDef("Pinnacle Kill-Ship", CardType.ARTIFACT, {"generic": 7}, EffectId.PINNACLE_KILL_SHIP, subtypes=("Spacecraft",)),

    # --- boggles deck ---
    "Ash Barrens": CardDef("Ash Barrens", CardType.LAND, None, EffectId.ASH_BARRENS, cycling_cost={"generic": 1}),

    # --- jund_wildfire ---
    # {T}: Add {C}. {T}, Sacrifice: fetch a basic Swamp/Mountain/Forest tapped.
    # Cycling {B}{R}{G}: discard, draw a card.
    "Twisted Landscape": CardDef(
        "Twisted Landscape", CardType.LAND, None, EffectId.TWISTED_LANDSCAPE,
        fetch_ability_cost={}, cycling_cost={"B": 1, "R": 1, "G": 1},
    ),

    # --- G7: grixis_affinity ---
    "Myr Enforcer": CardDef("Myr Enforcer", CardType.CREATURE, {"generic": 7}, EffectId.MYR_ENFORCER, power=4, toughness=4, artifact=True, subtypes=("Myr",)),

    # --- G8: artifact value engines (grixis_affinity / jund_wildfire) ---
    "Ichor Wellspring": CardDef("Ichor Wellspring", CardType.ARTIFACT, {"generic": 2}, EffectId.ICHOR_WELLSPRING),
    "Chromatic Star": CardDef("Chromatic Star", CardType.ARTIFACT, {"generic": 1}, EffectId.CHROMATIC_STAR),
    "Nihil Spellbomb": CardDef("Nihil Spellbomb", CardType.ARTIFACT, {"generic": 1}, EffectId.NIHIL_SPELLBOMB, sac_ability_cost={}),
    "Lembas": CardDef("Lembas", CardType.ARTIFACT, {"generic": 2}, EffectId.LEMBAS, sac_ability_cost={"generic": 2}, subtypes=("Food",)),
}


def ichor_wellspring_draw(state, *_a):
    """ETB and dies both "draw a card"."""
    state.draw(1)


def nihil_spellbomb_sac(state, permanent):
    """{T}, Sacrifice: Exile target player's graveyard."""
    add_cast_cost(state, lambda s, done: (sacrifice_to_graveyard(s, permanent), done(s)))  # queues the dies-trigger

    def _on_player(state, idx):
        def _effect(st):
            for card in st.players[idx].graveyard:
                st.players[idx].put_in_exile(card)
            st.record_event("move", cards=st.players[idx].graveyard, owner=idx, from_zone="graveyard",
                            to_zone="exile", reason="exile")
            st.players[idx].graveyard.clear()
            st.log_event("graveyard_exiled", player_idx=idx)
        push_ability_to_stack(state, permanent.card_def, _effect, targets=(("player", idx),), source=permanent)

    begin_choose_target_player(state, _on_player)


def nihil_spellbomb_dies(state, permanent):
    """When put into a graveyard from the battlefield, its owner may pay {B}
    to draw a card. Owner is read from flags, since the permanent is
    already off the battlefield by resolution."""
    payer = permanent.flags["owner_idx"]

    def _on_result(state, paid):
        if paid:
            state.draw(1)

    begin_pay_unless(state, payer, {"B": 1}, _on_result)


def lembas_etb(state):
    """When Lembas enters: scry 1, then draw a card."""
    begin_scry_surveil(state, "scry", 1, on_complete=lambda s: s.draw(1))


def lembas_sac(state, permanent):
    """{2}, {T}, Sacrifice: You gain 3 life. Sacrificing fires its dies-trigger
    (shuffle back into the library)."""
    add_cast_cost(state, lambda s, done: (sacrifice_to_graveyard(s, permanent), done(s)))  # queues the dies-trigger (shuffle into library)
    push_ability_to_stack(state, permanent.card_def, lambda st: gain_life(st, 3), source=permanent)


def lembas_dies(state, permanent):
    """When put into a graveyard from the battlefield, its owner shuffles it
    into their library. Tracks the exact card instance that died; a no-op
    if it's already left the graveyard (e.g. reanimated first)."""
    inst = permanent.flags.get("graveyard_instance")
    if inst is not None and inst in state.graveyard:
        state.graveyard.remove(inst)
        state.library.append(inst.card_def)  # library is DEFERRED (CardDefs)
        state.record_event("move", card=inst, owner=state.active_idx, from_zone="graveyard", to_zone="library",
                           reason="shuffle")
        shuffle_library(state)
        state.log_event("zone_move", card=inst.name, from_zone="graveyard", to_zone="library", reason="lembas_shuffle")


def _twisted_landscape_fetch_eligible(card_def):
    """"a basic Swamp, Mountain, or Forest card": a basic land with one of those subtypes."""
    return card_def.extra.get("basic", False) and bool({"Swamp", "Mountain", "Forest"} & set(card_subtypes(card_def)))


def activate_twisted_landscape_fetch(state, permanent):
    """{T}, Sacrifice: search library for a basic Swamp, Mountain, or Forest,
    put it onto the battlefield tapped, then shuffle."""
    add_cast_cost(state, lambda s, done: (sacrifice_to_graveyard(s, permanent), done(s)))  # queues the dies-trigger (Gixian Infiltrator)

    def _effect(st):
        def _on_fetch(st, land_name):
            found = find_and_remove_by_name(st, land_name)
            shuffle_library(st, record=False)
            if found:
                enters_battlefield(st, found, force_tapped=True, record_from_zone="library")
            st.record_event("shuffle", owner=st.active_idx)  # "put it onto the battlefield tapped, then shuffle"

        begin_search_fetch(st, _twisted_landscape_fetch_eligible, _on_fetch)  # fizzles to None if no basic left

    push_ability_to_stack(state, permanent.card_def, _effect, source=permanent)


def cycle_twisted_landscape(state, card_def):
    """Cycling {B}{R}{G}: discard this card (the cost, with the mana), draw a
    card -- the effect, an ability on the stack (702.29a)."""
    discard_from_hand_to_graveyard(state, card_def)
    push_ability_to_stack(state, card_def, lambda st: st.draw(1))


def activate_tocasia_dig_site_surveil(state, permanent):
    """{3}, T: Surveil 1."""
    add_cast_cost(state, lambda s, done: (tap_for_cost(s, permanent), done(s)))
    push_ability_to_stack(state, permanent.card_def, lambda st: surveil(st, 1), source=permanent)


def activate_expedition_map(state, permanent):
    """{2}, T, Sacrifice: search library for a land (the model's choice)."""
    add_cast_cost(state, lambda s, done: (sacrifice_to_graveyard(s, permanent), done(s)))  # queues the dies-trigger (Gixian Infiltrator)
    push_ability_to_stack(state, permanent.card_def, lambda st: begin_search_fetch(st, lambda c: c.card_type == CardType.LAND, find_to_hand), source=permanent)


def _boulderbranch_gain_life(state, permanent):
    """"You gain life equal to its power": its power as the trigger resolves,
    or its last-known power if it has left the battlefield (608.2h)."""
    on_battlefield = any(permanent is p for pl in state.players for p in pl.battlefield)
    power = permanent_power(state, permanent) if on_battlefield else permanent.flags["last_known_power"]
    gain_life(state, max(power, 0))


def activate_bonders_ornament_draw(state, permanent):
    """{4}, T: each player who controls a Bonder's Ornament draws a card,
    in APNAP order (101.4). On a deck-out active_idx stays on the player
    who decked, so the loss is attributed to them."""
    add_cast_cost(state, lambda s, done: (tap_for_cost(s, permanent), done(s)))

    def _effect(st):
        saved = st.active_idx
        n = len(st.players)
        for idx in ((st.turn_player_idx + k) % n for k in range(n)):
            if any(p.card_def.name == "Bonder's Ornament" for p in st.players[idx].battlefield):
                st.active_idx = idx
                st.draw(1)
        st.active_idx = saved

    push_ability_to_stack(state, permanent.card_def, _effect, source=permanent)


def activate_candy_trail_sac(state, permanent):
    """{2}, T, Sacrifice: gain 3 life and draw a card."""
    add_cast_cost(state, lambda s, done: (sacrifice_to_graveyard(s, permanent), done(s)))  # queues the dies-trigger (Gixian Infiltrator)

    def _effect(state):
        gain_life(state, 3)
        state.draw(1)

    push_ability_to_stack(state, permanent.card_def, _effect, source=permanent)


def activate_relic_of_progenitus_draw(state, permanent):
    """{1}, Exile this artifact: exile all graveyards, draw a card. Exiling itself is the cost, paid after the {1}."""
    def _exile_self(s, done):
        owner = s.players[s.active_idx]
        leave_battlefield(s, owner, permanent)  # exiled, not to the graveyard
        owner.put_in_exile(permanent)
        s.log_event(
            "zone_move", permanent=(permanent.card_def.name, permanent.slot), from_zone="battlefield",
            to_zone="exile", reason="activate_exile_self",
        )
        s.record_event("move", perm=permanent, from_zone="battlefield", to_zone="exile", reason="cost")
        done(s)

    add_cast_cost(state, _exile_self)

    def _effect(state):
        for player in state.players:
            for card in player.graveyard:
                player.put_in_exile(card)
            state.record_event("move", cards=player.graveyard, owner=player, from_zone="graveyard", to_zone="exile",
                               reason="exile")
            player.graveyard.clear()
        state.log_event("graveyards_exiled")
        state.draw(1)

    push_ability_to_stack(state, permanent.card_def, _effect, source=permanent)


def activate_relic_of_progenitus_exile(state, permanent):
    """{T}: Target player exiles a card from their graveyard, chosen by that
    player, not the activator. Target locked at activation; active_idx
    flips to the targeted player for their forced choice, then restores."""
    add_cast_cost(state, lambda s, done: (tap_for_cost(s, permanent), done(s)))  # {T}: a cost, paid after the target (602.2b)

    def _on_player_chosen(state, idx):
        def _effect(state):
            # flip to the targeted player so THEY pick the card; restored below
            activator = state.active_idx
            target_player = state.players[idx]

            def _on_card_chosen(state, chosen):
                state.active_idx = activator  # the targeted player's forced choice is done
                if chosen is None:
                    return
                target_player.graveyard.remove(chosen)  # the exact chosen instance
                target_player.put_in_exile(chosen)
                state.log_event(
                    "zone_move", card=chosen.name, from_zone="graveyard", to_zone="exile",
                    target_player_idx=idx,
                )
                state.record_event("move", card=chosen, owner=idx, from_zone="graveyard", to_zone="exile",
                                   reason="exile")

            state.active_idx = idx
            begin_choose_graveyard_card(state, lambda c: True, _on_card_chosen, graveyard=target_player.graveyard)

        push_ability_to_stack(state, permanent.card_def, _effect, targets=(("player", idx),), source=permanent)

    begin_choose_target_player(state, _on_player_chosen)


def _lotus_petal_on_tap(state, permanent):
    """{T}, Sacrifice: add one mana of any color -- consumed, not just tapped."""
    sacrifice_to_graveyard(state, permanent)  # queues the dies-trigger (Gixian Infiltrator)


def _treasure_on_tap(state, permanent):
    """{T}, Sacrifice: add one mana of any color. A token, so it ceases to
    exist rather than going to the graveyard."""
    sacrifice_to_graveyard(state, permanent)  # ceases to exist; queues the dies-trigger (Gixian Infiltrator)


def _basic_land(card_def):
    return card_def.extra.get("basic", False)


def cycle_ash_barrens(state, card_def):
    """Basic landcycling {1}: discard this card (the cost), then the effect
    on the stack (702.29a): search library for a basic land, put it into
    hand, shuffle. No draw-a-card rider."""
    discard_from_hand_to_graveyard(state, card_def)
    push_ability_to_stack(state, card_def, lambda st: begin_search_fetch(st, _basic_land, find_to_hand))


def _mana_value(cast_cost):
    """Total converted cost of a cast_cost dict, e.g. {"generic": 2, "G": 1} -> 3."""
    return sum(cast_cost.values())


def maelstrom_colossus_cascade(state):
    """Cascade (702.85a): "When you cast this spell, exile cards from the top
    of your library until you exile a nonland card whose mana value is less
    than this spell's. You may cast it without paying its mana cost. Then put
    all cards exiled this way that weren't cast on the bottom of your library
    in a random order." A cast trigger (registry "when_cast", queued by
    stack.on_cast_trigger): it resolves above Colossus, and the hit, if cast,
    goes on the stack above Colossus and resolves first. Colossus's mana
    value is 8. The exiled cards are in exile, face up, while the may-cast
    is asked and the hit is cast (D-90). The cards not cast go to the
    bottom once the hit's cast is complete (D-86; owner, 2026-12-25): the
    trigger's resolving entry holds the bottoming as its "then", which
    stack.finish_resolution runs as the resolution ends; declined or with
    nothing to cast, they go at once.

    The hit is cast through its own registry "cast" spec, at no mana cost,
    or, for a prototype card, through its "prototype" spec if the caster
    chooses to cast it prototyped (719.3; a prototyped cast is not an
    alternative cost, so cascade allows it, and 702.85a's "if the resulting
    spell's mana value is less than this spell's" is checked on the
    prototype's own mana cost; D-92): begin_cast, with targets and any
    precast choice first (601.2), then
    push_to_stack, where it becomes cast (its own cast triggers queue) and
    leaves exile for the stack: its cast's "leave" (cast_in_flight), which
    push_to_stack runs once the costs are paid. The spec's push is a hand
    cast's, so "leave" moves the card from exile into state.hand for that
    push to take out again: this card, and not a copy still in hand
    (CardDefs are interned per name). The plain cast is skipped if the hit
    has no "cast" spec, or its own extra_legal fails (Cascade only waives the
    mana cost, not other costs/preconditions); with neither cast possible
    there is no decision."""
    exiled = []
    hit = None
    while state.library:
        card = state.library.pop(0)
        exiled.append(card)
        if card.card_type != CardType.LAND and _mana_value(card.cast_cost) < 8:
            hit = card
            break
    state.exile.extend((card, None) for card in exiled)  # face up (406.3)
    state.record_event("move", cards=exiled, owner=state.active_idx, from_zone="library", from_pos="top",
                       to_zone="exile", reason="cascade")

    spec = registry.EFFECT_REGISTRY.get(hit.effect_id, {}) if hit is not None else {}
    cast_spec = spec.get("cast")
    extra_legal = cast_spec.get("extra_legal") if cast_spec is not None else None
    can_cast = cast_spec is not None and (extra_legal is None or extra_legal(state))
    # A prototype card may be cast prototyped (719.3), if that spell's mana value is under this one's too (702.85a).
    proto_spec = spec.get("prototype")
    can_cast_prototyped = proto_spec is not None and _mana_value(proto_spec["cost"]) < 8

    def _bottom(cards):
        for card in cards:
            state.exile.remove((card, None))
        state.rng.shuffle(cards)  # real text: "the exiled cards, on the bottom in a random order"
        state.library.extend(cards)
        state.record_event("move", cards=cards, owner=state.active_idx, from_zone="exile", to_zone="library",
                           to_pos="bottom", reason="cascade", random_order=True)

    if not can_cast and not can_cast_prototyped:
        # A whiff, or a hit that can't be cast either way: there is no
        # may-cast decision -- every exiled card just bottoms.
        _bottom(exiled)
        return

    def _resolve_hit(state, do_cast, prototyped=False):
        # Real Cascade is "you MAY cast it." Cast -> the hit is cast for free
        # via its own normal cast machinery (or prototyped, as its prototype
        # spell), then the OTHERS bottom. Decline -> the hit bottoms with the
        # others (it's still one of "the exiled cards").
        if not do_cast:
            _bottom(exiled)
            return
        state.resolving_entry["then"] = lambda s: _bottom([c for c in exiled if c is not hit])
        if prototyped:  # the spell has the prototype's characteristics; the card is still the hit (push's `card`)
            spell, resolve, cost_legal = proto_spec["card_def"], proto_spec["resolve"], None
        else:
            spell, resolve = hit, cast_spec["resolve"]
            cost_legal = cast_spec.get("cost_legal")  # inert while the cast is free, but the stamp is a cost precondition

        def _leave_exile(s):
            s.exile.remove((hit, None))
            s.hand.append(hit)  # for the spec's push, a hand cast's, to take out (the docstring)

        def _cast(s):
            s.cast_in_flight["leave"] = _leave_exile  # exile -> stack, as push_to_stack puts it there
            if not prototyped and cast_spec.get("precast_choice"):
                resolve(s, hit)
            else:
                push_to_stack(s, spell, resolve, card=hit if prototyped else None)

        begin_cast(state, spell, None, _cast, cost_legal, origin="exile")

    # The CASTER's own may-cast decision (Cascade is the caster's trigger -- no
    # active_idx flip). drl_env actions "Cast (may)" / "Decline (may)", and
    # "Cast (may, prototyped)" for a prototype card.
    begin_may_cast(state, on_complete=_resolve_hit, plain=can_cast, prototype=can_cast_prototyped)


def rooftop_percher_etb(state, permanent):
    """ETB: exile up to two target cards from graveyards. You gain 3 life.
    Up to two targets (from either player's graveyard) are chosen as the
    ability goes on the stack. At resolution it exiles the targets still in
    a graveyard, then gains 3 life, in the printed order (608.2c). If every
    chosen target has left, the ability doesn't resolve (608.2b), so no life
    is gained either; with no target chosen it resolves and gains 3. D-78,
    fixed in the deviation batch (owner, 2026-12-28)."""
    percher_def = registry.CARD_DEFS["Rooftop Percher"]
    combined = [c for pl in state.players for c in pl.graveyard]  # either player's graveyard

    def _on_targets(state, chosen):
        captured = list(chosen)  # exact graveyard instances, locked as the ability is put on the stack

        def _resolve(state, card_def):
            survivors = [inst for inst in captured if any(inst in pl.graveyard for pl in state.players)]
            if captured and not survivors:
                _log_target_fizzle(state, card_def, None)
                return
            for inst in survivors:
                owner = next(pl for pl in state.players if inst in pl.graveyard)
                owner.graveyard.remove(inst)
                owner.put_in_exile(inst)
                state.log_event(
                    "zone_move", card=inst.name, from_zone="graveyard", to_zone="exile", reason="rooftop_percher",
                )
                state.record_event("move", card=inst, owner=owner, from_zone="graveyard", to_zone="exile",
                                   reason="exile")
            gain_life(state, 3)

        push_to_stack(state, percher_def, _resolve, reserves_hand_card=False, is_spell=False,  # ETB effect -- not a spell
                      targets=tuple(("graveyard_card", inst) for inst in captured), triggered=True, source=permanent)

    begin_choose_up_to_graveyard(state, lambda c: True, 2, _on_targets, graveyard=combined)


def pinnacle_kill_ship_etb(state, permanent):
    """ETB: deals 10 damage to up to one target creature (either side).
    Target chosen as the ability goes on the stack; fizzles if the target
    has left the battlefield by resolution."""
    kill_ship_def = registry.CARD_DEFS["Pinnacle Kill-Ship"]

    def _on_target(state, target_descriptor):
        captured = capture_any_target(state, target_descriptor)  # ("creature", perm) or None

        def _resolve(state, card_def):
            if captured is None:
                return  # "up to one": no target chosen
            if not target_still_legal(state, captured):
                _log_target_fizzle(state, card_def, (captured[1].card_def.name, captured[1].slot))
                return
            deal_damage(state, permanent, 10, permanent=captured[1])
            check_state_based_actions(state)

        push_to_stack(state, kill_ship_def, _resolve, reserves_hand_card=False, is_spell=False,
                      targets=() if captured is None else (captured,), triggered=True, source=permanent)

    begin_choose_any_target(
        state,
        lambda p: p.card_type == CardType.CREATURE and can_be_targeted(state, p, state.active_idx),
        _on_target,
        allow_players=False,
        optional=True,  # "up to one target"
    )


def _pinnacle_kill_ship_station_legal(state, permanent):
    """Station: legal only with another untapped creature to tap."""
    return any(p is not permanent and not p.tapped and p.card_type == CardType.CREATURE for p in state.battlefield)


def _pinnacle_kill_ship_station_resolve(state, permanent):
    """Tap another creature you control; put charge counters equal to its
    power on this permanent: its power as the ability resolves, or as it
    last existed on the battlefield if it has left, and none for a negative
    power (Edge of Eternities release notes, station; D-52). At 7+ charge
    counters, this becomes a 7/7 flying creature (Permanent.type_override,
    flipped once, permanently)."""
    def _on_chosen(state, choice):
        name, slot = choice
        tapped_creature = next(p for p in state.battlefield if p.card_def.name == name and p.slot == slot)
        # a COST, paid now: the record stores the tap, reason "cost", inside the payment too (game.record)
        tap_for_cost(state, tapped_creature, reason="pinnacle_kill_ship_station", record_reason="cost")

        def _effect(state):
            on_battlefield = any(tapped_creature is p for pl in state.players for p in pl.battlefield)
            power = permanent_power(state, tapped_creature) if on_battlefield else tapped_creature.flags["last_known_power"]
            permanent.counters["charge"] = permanent.counters.get("charge", 0) + max(power, 0)
            animate = registry.EFFECT_REGISTRY[EffectId.PINNACLE_KILL_SHIP]["animate"]
            if permanent.counters["charge"] >= animate["threshold"]:
                permanent.type_override = CardType.CREATURE
                state.log_event("animated", permanent=(permanent.card_def.name, permanent.slot), new_type="CREATURE")

        push_ability_to_stack(state, permanent.card_def, _effect, source=permanent)

    begin_choose_permanent(
        state, lambda p: p is not permanent and not p.tapped and p.card_type == CardType.CREATURE, _on_chosen,
    )


# Boulderbranch Golem's Prototype {3}{G} 3/3 mode: a distinct CardDef (own
# stats + effect_id), reached only via the "prototype" registry spec, never
# registered in COLORLESS_CARD_CATALOG itself.
BOULDERBRANCH_GOLEM_PROTOTYPE_CARD_DEF = CardDef(
    "Boulderbranch Golem", CardType.CREATURE, {"generic": 3, "G": 1}, EffectId.BOULDERBRANCH_GOLEM_PROTOTYPE,
    power=3, toughness=3,
    subtypes=("Golem",),
    artifact=True,
)


def cast_boulderbranch_prototype(state, card_def):
    """Boulderbranch Golem cast for its Prototype cost resolves as the 3/3
    (`card_def`, the prototype characteristics). The hand card already left
    hand as the spell was cast (push_to_stack's `card`); the 3/3 remembers
    it, and is that normal card again in any zone it goes to (719.4,
    state_based.departing_card_def)."""
    permanent = enters_battlefield(state, card_def)
    permanent.flags["front_card_def"] = state.resolving_entry["card"]


def activate_barrels_of_blasting_jelly_burn(state, permanent):
    """{5}, {T}, Sacrifice: deals 5 damage to target creature. Target chosen
    first (602.2b), then the {5} and the sacrifice are paid; fizzles if the
    target is gone by resolution."""
    add_cast_cost(state, lambda s, done: (sacrifice_to_graveyard(s, permanent), done(s)))
    idx = state.active_idx

    def _on_target(state, target):
        captured = capture_any_target(state, target)

        def _resolve(state, card_def):
            if captured is None or not target_still_legal(state, captured):
                where = (captured[1].card_def.name, captured[1].slot) if captured is not None else None
                _log_target_fizzle(state, card_def, where)
                return
            deal_damage(state, permanent, 5, permanent=captured[1])
            check_state_based_actions(state)

        push_to_stack(
            state, permanent.card_def, _resolve, reserves_hand_card=False, is_spell=False,
            targets=() if captured is None else (captured,), source=permanent
        )

    begin_choose_any_target(
        state, lambda p: p.card_type == CardType.CREATURE and can_be_targeted(state, p, idx),
        _on_target, allow_players=False,
    )


COLORLESS_EFFECT_REGISTRY = {
    EffectId.TRON_LAND: {
        "mana": ("tron",),
    },
    EffectId.TOCASIA_DIG_SITE: {
        "mana": ("fixed", "C"),
        "activated_abilities": {
            "surveil": {
                "cost_key": "surveil_ability_cost",
                "taps": True, "resolve": lambda state, permanent: activate_tocasia_dig_site_surveil(state, permanent),
            },
        },
        "pending_kinds": {"surveil"},
    },
    EffectId.CONDUIT_PYLONS: {
        "mana": ("fixed", "C"),
        "etb_trigger": lambda state, permanent: surveil(state, 1),
        "filter_mana": {"colors": set(COLORS)},
        "pending_kinds": {"surveil"},
    },
    EffectId.EXPEDITION_MAP: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "activated_abilities": {
            "activate": {
                "cost_key": "ability_cost",
                "taps": True, "resolve": lambda state, permanent: activate_expedition_map(state, permanent),
            },
        },
        "pending_kinds": {"search_fetch"},
    },
    EffectId.BONDERS_ORNAMENT: {
        "mana": ("flexible", set(COLORS)),
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "activated_abilities": {
            "draw": {
                "cost_key": "draw_ability_cost",
                "taps": True, "resolve": lambda state, permanent: activate_bonders_ornament_draw(state, permanent),
            },
        },
    },
    EffectId.CANDY_TRAIL: {
        "etb_trigger": lambda state, permanent: scry(state, 2),
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "activated_abilities": {
            "sac": {
                "cost_key": "sac_ability_cost",
                "taps": True, "resolve": lambda state, permanent: activate_candy_trail_sac(state, permanent),
            },
        },
        "pending_kinds": {"scry"},
    },
    EffectId.BLOOD_TOKEN: {
        "activated_abilities": {
            "sac": {
                "cost_key": "sac_ability_cost",
                "extra_legal": lambda state: resolution.has_card_to_discard(state),  # "Discard a card" is a cost
                "taps": True, "resolve": lambda state, permanent: activate_blood_sac(state, permanent),
            },
        },
    },
    EffectId.CLUE_TOKEN: {
        # {2}, Sacrifice: Draw a card. Never a decklist card -- only created by Investigate.
        "activated_abilities": {
            "sac": {
                "cost_key": "sac_ability_cost",
                "taps": False, "resolve": lambda state, permanent: activate_clue_sac(state, permanent),
            },
        },
    },
    EffectId.TREASURE_TOKEN: {
        # {T}, Sacrifice: Add one mana of any color (ceases to exist; not graveyard-bound).
        "mana": ("flexible", set(COLORS)),
        "on_tap": lambda state, permanent: _treasure_on_tap(state, permanent),
        "mana_tap_removes_self": lambda state, permanent: True,  # the sacrifice is part of the ability's cost
    },
    EffectId.BARRELS_OF_BLASTING_JELLY: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "filter_mana": {"colors": set(COLORS), "once_each_turn": True},  # "{1}: Add one mana of any color. Activate only once each turn."
        "activated_abilities": {
            "blast": {
                "cost_key": "blast_ability_cost",
                "extra_legal": lambda state: has_creature_target(state),
                "taps": True, "resolve": lambda state, permanent: activate_barrels_of_blasting_jelly_burn(state, permanent),
            },
        },
        "pending_kinds": {"choose_any_target"},
    },
    EffectId.RELIC_OF_PROGENITUS: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "activated_abilities": {
            "draw": {
                "cost_key": "draw_ability_cost",
                "taps": False, "resolve": lambda state, permanent: activate_relic_of_progenitus_draw(state, permanent),
            },
            "exile": {
                "cost_key": "graveyard_exile_ability_cost",
                "taps": True, "resolve": lambda state, permanent: activate_relic_of_progenitus_exile(state, permanent),
            },
        },
        "pending_kinds": {"choose_target_player", "choose_graveyard_card"},
    },
    EffectId.LOTUS_PETAL: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "mana": ("flexible", set(COLORS)),
        "on_tap": lambda state, permanent: _lotus_petal_on_tap(state, permanent),
        "mana_tap_removes_self": lambda state, permanent: True,  # the sacrifice is part of the ability's cost
    },
    # Kept explicit (rather than omitted) because several self-checks reassign
    # registry.EFFECT_REGISTRY[EffectId.FILLER] via direct bracket indexing.
    EffectId.FILLER: {},
    EffectId.ROOFTOP_PERCHER: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "etb_trigger": lambda state, permanent: rooftop_percher_etb(state, permanent),
        "etb_targets": True,  # up-to-2 graveyard targets chosen at promotion
        "pending_kinds": {"choose_graveyard_card"},
        "keywords": {"flying"},
    },
    EffectId.BOULDERBRANCH_GOLEM: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "etb_trigger": lambda state, permanent: _boulderbranch_gain_life(state, permanent),
        # Prototype {3}{G} -- a second, cheaper cast option producing the 3/3 mode.
        "prototype": {
            "card_def": BOULDERBRANCH_GOLEM_PROTOTYPE_CARD_DEF,
            "cost": {"generic": 3, "G": 1},
            "resolve": lambda state, card_def: cast_boulderbranch_prototype(state, card_def),
        },
    },
    EffectId.BOULDERBRANCH_GOLEM_PROTOTYPE: {
        # Reached only via the Prototype cast action (a 3/3).
        "etb_trigger": lambda state, permanent: _boulderbranch_gain_life(state, permanent),
    },
    EffectId.MAELSTROM_COLOSSUS: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "when_cast": lambda state: maelstrom_colossus_cascade(state),  # Cascade, a cast trigger
        "pending_kinds": {"may_cast"},  # Cascade's may-cast of the hit; self-only decision
    },
    EffectId.PINNACLE_KILL_SHIP: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "etb_trigger": lambda state, permanent: pinnacle_kill_ship_etb(state, permanent),
        "etb_targets": True,  # "up to one target creature" chosen at promotion
        "activated_abilities": {
            "station": {
                "speed": Speed.SORCERY,  # "Station only as a sorcery"
                "legal": lambda state, permanent: _pinnacle_kill_ship_station_legal(state, permanent),
                "taps": False, "resolve": lambda state, permanent: _pinnacle_kill_ship_station_resolve(state, permanent),
            },
        },
        # choose_permanent = Station's tap-a-creature cost; choose_any_target = the ETB's target.
        "pending_kinds": {"choose_permanent", "choose_any_target"},
        "animate": {"counter": "charge", "threshold": 7, "power": 7, "toughness": 7, "keywords": {"flying"}},
    },

    # --- boggles deck ---
    EffectId.ASH_BARRENS: {
        "mana": ("fixed", "C"),
        "forestcycle": {
            "cost_key": "cycling_cost",
            "resolve": lambda state, card_def: cycle_ash_barrens(state, card_def),
        },
        "pending_kinds": {"search_fetch"},
    },

    # --- G7: grixis_affinity ---
    EffectId.MYR_ENFORCER: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "cost_reduction": affinity_reduction,  # affinity for artifacts
    },

    # --- G8: artifact value engines ---
    EffectId.ICHOR_WELLSPRING: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "etb_trigger": lambda state, permanent: ichor_wellspring_draw(state),  # ETB draw
        "ltb_trigger": lambda state, permanent: ichor_wellspring_draw(state),  # "put into a graveyard from the battlefield" draw
    },
    EffectId.CHROMATIC_STAR: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        # "{1}, {T}, Sacrifice: Add one mana of any color" -- a mana ability (605.1a), so a mana filter: usable
        # mid-payment and counted toward affordability (game.mana.Filter). The sacrifice is part of its cost.
        "filter_mana": {"colors": set(COLORS), "sacrifice": True},
        "mana_tap_removes_self": lambda state, permanent: True,  # never also fodder for a sacrifice cost it pays for
        "ltb_trigger": lambda state, permanent: ichor_wellspring_draw(state),  # dies -> draw
    },
    EffectId.NIHIL_SPELLBOMB: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "activated_abilities": {
            "sac": {"cost_key": "sac_ability_cost", "taps": True, "resolve": lambda state, permanent: nihil_spellbomb_sac(state, permanent)},
        },
        "ltb_trigger": lambda state, permanent: nihil_spellbomb_dies(state, permanent),  # dies -> may pay {B} draw
        "pending_kinds": {"choose_target_player", "pay_unless"},
    },
    EffectId.LEMBAS: {
        "cast": {"resolve": lambda state, card_def: cast_permanent_from_hand(state, card_def)},
        "etb_trigger": lambda state, permanent: lembas_etb(state),  # scry 1, then draw
        "activated_abilities": {
            "sac": {"cost_key": "sac_ability_cost", "taps": True, "resolve": lambda state, permanent: lembas_sac(state, permanent)},
        },
        "ltb_trigger": lambda state, permanent: lembas_dies(state, permanent),  # dies -> shuffle into library
        "pending_kinds": {"scry"},
    },
    EffectId.MAP_TOKEN: {
        "activated_abilities": {
            "explore": {
                "cost_key": "ability_cost",
                "speed": Speed.SORCERY,  # "Activate only as a sorcery"
                # 602.2b: needs a legal target, a creature you control
                "extra_legal": lambda state: any(
                    p.card_type == CardType.CREATURE and can_be_targeted(state, p, state.active_idx) for p in state.battlefield),
                "taps": True, "resolve": lambda state, permanent: activate_map_sac(state, permanent),
            },
        },
        "pending_kinds": {"choose_permanent", "surveil"},  # choose the exploring creature; surveil = explore's keep/bin
    },

    # --- jund_wildfire ---
    EffectId.TWISTED_LANDSCAPE: {
        "mana": ("fixed", "C"),
        "activated_abilities": {
            "fetch": {
                "cost_key": "fetch_ability_cost",  # {}: no mana; the resolve's add_cast_cost sacrifices it (its {T} changes nothing)
                "taps": True, "resolve": lambda state, permanent: activate_twisted_landscape_fetch(state, permanent),
            },
        },
        "cycle": {  # Cycling {B}{R}{G}: discard, draw a card -- the generic "Cycle {name}" action
            "cost_key": "cycling_cost",
            "resolve": lambda state, card_def: cycle_twisted_landscape(state, card_def),
        },
        "pending_kinds": {"search_fetch"},
    },
}
