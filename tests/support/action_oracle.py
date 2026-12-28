"""Independent legality oracle for the fixed action table.

`oracle_labels(state)` returns the set of table-row LABELS ("Cast Lotus Petal", "Tap Forest for G", "Pass", ...) that
are legal for the player who holds priority, derived from the rules and the card data (registry specs, costs, zones),
NOT from drl_env's legal() closures or game.plan_payment. The label vocabulary is the one convention shared with the
table; everything else is restated here.

What is deliberately independent
  * timing (sorcery / your-turn / instant), land drop, one-copy-per-hand-card cast guard;
  * affordability: a brute-force search over what each mana source can produce (`payable`), not Hall's theorem;
  * the per-card source model (`source_alternatives`), including either/or ability grants that the engine drops;
  * the strand rule while a payment is open (a tap is legal only if the payment can still finish).

What is shared with the engine (listed so nobody mistakes the oracle for more than it is)
  * per-card DATA read from the registry (costs, speeds, `extra_legal`/`legal` predicates, cost-reduction lambdas);
  * game.effects.stats.has_haste and the pending-kind option functions used for "Choose: X";
  * the label strings themselves.

Judged families (COVERED): pass, lands, casts, graveyard/exile casts, plots, activations, cycling, taps, pool spending, the
decision buttons and "Choose: X" names of every pending kind (`_pending_labels`), and the Mode/X/Delve cast buttons. Not
judged here: the combat buttons (A6) and the mana sub-decision rows Produce/Filter/extra taps (A5).

Rules where the engine differs from the real game are listed in AUTHORIZED / ASSUMPTIONS below. The oracle follows
both (so it does not report them) and reports everything else.
"""
import itertools
import re

import game
from game.cards import CardType, EffectId

REG = game.EFFECT_REGISTRY
COLORS = ("W", "U", "B", "R", "G")
POOL = COLORS + ("C",)

# Deviations the owner has authorized. The oracle follows these on purpose; each is a line the owner can strike.
AUTHORIZED = {
    "speculative-float-main-phase-only":
        "Floating mana with nothing to pay for is legal only in the active player's own main phase "
        "(D-75; owner-approved 2026-08-17, drl_env/_actions_mana.py::_mana_timing_legal).",
    "strand-rule":
        "While a payment is open, a mana ability is offered only if the remaining cost can still be paid afterwards "
        "(game/mana.py STRANDING INVARIANT) -- and, for a spell with a non-mana additional cost (sacrifice), only if that cost "
        "stays payable (a Lotus Petal / Treasure that is the only fodder is not offered). Real Magic lets you tap for the wrong "
        "color and rewinds (732) (D-77; owner-accepted 2026-11-12; the sacrifice extension is the sac-cost-fizzle fix).",
    "no-undo-blocking":
        "Declare-blockers is linearized, one blocker at a time, with no undo (D-76; owner 2026-07-31).",
}
# Engine behaviours the oracle mirrors but that are NOT authorized: an open question for the owner, or an unauthorized
# deviation the oracle cannot judge by the real rule yet. The oracle follows the engine here so it does not drown real
# findings in known noise.
ASSUMPTIONS = {
    "dying-source-gone-mid-payment":
        "A mana source whose own ability kills it (Wall of Roots taking its last -0/-1 counter) counts as gone at once "
        "when a mid-payment tap is judged (game/mana.py::units_after's own_ability_tap): another source counting it "
        "(Overgrown Battlement) makes one less, and Saruli Caretaker can't tap it. State-based actions wait until the "
        "payment is over (704.3, 601.2), so it is still there. D-100, open (found 2026-12-28 while fixing D-82).",
}

# Findings: engine behaviours that differ from the real rules and are not authorized. Each is a MODE the oracle can switch
# on to mimic the engine, so a disagreement can be attributed to a named, owner-visible question rather than hidden.
# None are open. Fixed 2026-11-12 by owner decision: F-01 cross-controller Auras, F-02 same-name copies, F-03 a granted
# ability on a multi-symbol source dropped from affordability (game.mana.EitherOr). The ledger lives in
# tests/component/action_space/test_a2_oracle.py.
MODES = frozenset()

COVERED = {"pass", "play_land", "cast", "gy_cast", "plot", "activate", "cycle", "impulse", "tap", "spend",
           "decision", "choose_name", "cast_button"}


def family(label, extra_tap_names=()):
    if label == "Pass":
        return "pass"
    if label.startswith("Play land:"):
        return "play_land"
    if label.startswith("Play from exile:"):
        return "impulse"
    if label.startswith(("Flashback ", "Escape ")):
        return "gy_cast"
    if label.startswith("Plot "):
        return "plot"
    if label.startswith("Cast ("):
        return "decision"  # "Cast (madness)", "Cast (may)", "Cast (may, prototyped)": answers to a pending question
    if label.startswith("Cast "):
        return "cast"
    if label.startswith("Activate "):
        return "activate"
    if label.startswith(("Forestcycle ", "Cycle ")):
        return "cycle"
    if label.startswith("Spend "):
        return "spend"
    if label.startswith("Tap "):
        name = re.sub(r" for [WUBRGC]$", "", label[4:])
        return "tap_extra" if name in extra_tap_names else "tap"
    if label.startswith("Filter "):
        return "filter"
    if label.startswith("Produce "):
        return "produce"
    if label.startswith(("Mode ", "X=", "Delve ")):
        return "cast_button"
    if label.startswith("Choose: "):
        return "choose_name"
    if label in ("Done attacking", "Done blocking", "Assign combat damage to opponent"):
        return "combat_button"  # judged by the combat suite (A6), not here
    return "decision"


# ---- affordability: brute force over what every source can produce ---------------------------------------------------

def _cost_needs(cost):
    need = {c: cost.get(c, 0) for c in POOL if cost.get(c, 0) > 0}
    return need, cost.get("generic", 0)


FILTER_INPUT = "+1"  # a mana filter's own {1}: one more mana owed, payable by any symbol


def payable(pool, sources, cost):
    """Can `cost` be paid from the floating `pool` (list of colour symbols) plus `sources` (a list; each entry is a list of
    ALTERNATIVES, each alternative a list of symbols produced together by that source)? Exact: it tries every
    alternative of every source, applying each produced symbol to its own coloured need first (never worse than
    spending it on generic), and asks whether some combination zeroes the cost. A FILTER_INPUT in an alternative is a
    mana filter's {1}: paid from a spare symbol already made, else owed like generic (so the order of sources is moot)."""
    need, generic = _cost_needs(cost)
    colors = tuple(need)

    def apply(state, symbols):
        left, gen, spare = list(state[0]), state[1], state[2]
        for s in symbols:
            if s == FILTER_INPUT:
                if spare > 0:
                    spare -= 1
                else:
                    gen += 1
            elif s in colors and left[colors.index(s)] > 0:
                left[colors.index(s)] -= 1
            elif gen > 0:
                gen -= 1
            else:
                spare += 1
        return (tuple(left), gen, spare)

    frontier = {apply((tuple(need[c] for c in colors), generic, 0), pool)}
    for alts in sources:
        frontier = {apply(st, alt) for st in frontier for alt in alts}
        if any(not any(st[0]) and st[1] == 0 for st in frontier):
            return True
    return any(not any(st[0]) and st[1] == 0 for st in frontier)


def _me(state):
    return state.players[state.active_idx]


def _enchanting_auras(state, p):
    return [a for pl in state.players for a in pl.battlefield if a.flags.get("enchanting") is p]


def _tron_online(me):
    present = {q.card_def.extra["tron_type"] for q in me.battlefield if q.card_def.effect_id == EffectId.TRON_LAND}
    return {"Mine", "Power Plant", "Tower"} <= present


def _paying_tap(state, p):
    """601.2h: `p` is paying {T} as part of the cost now being paid (an open payment's "reserved"), so it can't tap for
    mana toward that cost."""
    pend = state.pending_resolution
    return pend is not None and pend["kind"] == "pay_cost" and any(p is r for r in pend.get("reserved", ()))


def source_gate_open(state, p):
    """Untapped (unless its ability has no {T}), not summoning-sick (for a creature whose ability taps), and not paying {T}
    for the cost being paid (_paying_tap)."""
    if _paying_tap(state, p):
        return False
    entry = REG.get(p.card_def.effect_id, {})
    no_tap = entry.get("mana_no_tap", False)
    if p.tapped and not no_tap:
        return False
    if p.card_type == CardType.CREATURE and not no_tap and p.summoning_sick:
        from game.effects.stats import has_haste
        if not has_haste(state, p):
            return False
    return True


def _filter_alternatives(state, p):
    """A mana filter's ways to be used now ("{1}[, {T}][, Sacrifice]: Add one mana of <colors>", 605.1a), each
    [FILTER_INPUT, colour]; [] when it has none or can't be used (tapped, or Barrels' once-each-turn spent)."""
    spec = REG.get(p.card_def.effect_id, {}).get("filter_mana")
    if spec is None or _paying_tap(state, p):
        return []
    if spec.get("once_each_turn"):
        if p.flags.get("used_this_turn", False):
            return []
    elif p.tapped or (p.card_type == CardType.CREATURE and p.summoning_sick):
        return []
    return [[FILTER_INPUT, c] for c in sorted(spec["colors"])]


def source_alternatives(state, p, exclude=()):
    """What `p` could add if tapped for mana right now, as a list of alternatives (see `payable`), or None when it
    cannot be tapped. Follows the card data: native ability, plus either/or grants from Auras, plus bonus symbols that
    ride along with every tap, plus a mana filter's ways of being used (_filter_alternatives) -- a {T} filter instead of
    its own mana, a no-{T} one (Barrels) beside it, and either may go unused."""
    own = _source_alternatives(state, p, exclude)
    filters = _filter_alternatives(state, p)
    if not filters:
        return own
    if REG[p.card_def.effect_id]["filter_mana"].get("once_each_turn"):  # no {T}: beside its own mana
        return [alt + f for alt in (own or [[]]) for f in [[]] + filters]
    return (own or [[]]) + filters  # a {T} filter: its own mana, or the filter


def _source_alternatives(state, p, exclude=()):
    entry = REG.get(p.card_def.effect_id, {})
    if entry.get("mana_extra_choose") is not None:  # its cost taps another creature too: _saruli_plans, not plain supply
        return None
    if not source_gate_open(state, p):
        return None
    extra = entry.get("mana_extra_available")
    if extra is not None and not extra(state, p):
        return None
    auras = _enchanting_auras(state, p)
    bonus = [a.flags["bonus_mana_color"] for a in auras if "bonus_mana_color" in a.flags]
    granted = set()
    for a in auras:
        granted |= a.flags.get("bonus_mana_colors", set())
    spec = entry.get("mana")
    me = _me(state)
    alts = []
    if spec is not None:
        kind = spec[0]
        if kind == "fixed":
            alts.append([spec[1]])
        elif kind == "fixed_multi":
            alts.append(list(spec[1]))
        elif kind == "flexible":
            alts.extend([c] for c in spec[1])
        elif kind == "tron":
            alts.append(["C"] * (3 if p.card_def.extra["tron_type"] == "Tower" else 2) if _tron_online(me) else ["C"])
        elif kind == "count":
            alts.append([spec[1]] * sum(1 for q in me.battlefield if q not in exclude and spec[2](q)))
        elif kind == "count_all":
            alts.append([spec[1]] * sum(1 for pl in state.players for q in pl.battlefield if q not in exclude and spec[2](q)))
    alts.extend([c] for c in sorted(granted))
    if not alts:
        return None
    return [alt + bonus for alt in alts]


def _pool_symbols(me):
    return [c for c, n in me.mana_pool.items() for _ in range(n)]


def _all_sources(state, exclude=(), skip=(), as_tapped=()):
    """Every source's alternatives (source_alternatives), less `exclude` (gone) and `skip` (its own mana unused); one in
    `as_tapped` is judged as if tapped: only a mana ability with no {T} (Wall of Roots) still works."""
    me = _me(state)
    out = []
    for p in me.battlefield:
        if p in skip or p in exclude:
            continue
        lift = p in as_tapped and not p.tapped
        if lift:
            p.tapped = True
        try:
            alts = source_alternatives(state, p, exclude=exclude)
        finally:
            if lift:
                p.tapped = False
        if alts is not None:
            out.append(alts)
    return out


def _saruli_plans(state, exclude=(), skip=(), tapped=()):
    """Every way the active player's Saruli Caretakers ("{T}, Tap an untapped creature you control: Add one mana of any
    color", a mana ability, 605.1a) could be used toward a cost: a set of Sarulis used, each tapping itself and one other
    untapped creature of its controller's (a summoning-sick one too, 302.6) that no other Saruli taps and that is not a
    Saruli used. As (the creatures tapped, one alternatives list per Saruli used). A Saruli can be used when its own {T}
    is free (source_gate_open) and it is not gone (`exclude`), skipped or tapped by the action (`tapped`); a creature
    can be tapped when it is untapped, not gone, not tapped by the action, and not paying {T} for the cost (601.2h).
    Only which creatures are tapped matters, so each set is listed once.
    # ponytail: every subset of Sarulis and of creatures; a board holds one or two Sarulis and a handful of creatures."""
    me = _me(state)
    sarulis = [p for p in me.battlefield if REG.get(p.card_def.effect_id, {}).get("mana_extra_choose") is not None
               and p not in exclude and p not in skip and p not in tapped and source_gate_open(state, p)]
    plans = [((), [])]
    for k in range(1, len(sarulis) + 1):
        for used in itertools.combinations(sarulis, k):
            fodder = [q for q in me.battlefield
                      if q not in used and not q.tapped and q not in exclude and q not in tapped and not _paying_tap(state, q)
                      and all(REG[s.card_def.effect_id]["mana_extra_choose"](q) for s in used)]
            outputs = [[[c] for c in sorted(REG[s.card_def.effect_id]["mana"][1])] for s in used]
            for chosen in itertools.combinations(fodder, k):
                plans.append((used + chosen, outputs))
    return plans


def _payable_any(state, pool, cost, exclude=(), skip=(), tapped=()):
    """`payable` under some Saruli plan (_saruli_plans): the creatures a plan taps make only what they still could tapped,
    and each Saruli used adds one mana of any of its colours. `exclude`: permanents gone; `skip`: sources whose own mana
    stays unused (the source an action is using, a Lotus Petal kept as sacrifice fodder); `tapped`: permanents the
    action taps."""
    return any(payable(pool, _all_sources(state, exclude=exclude, skip=skip, as_tapped=plan_tapped) + outputs, cost)
               for plan_tapped, outputs in _saruli_plans(state, exclude=exclude, skip=skip, tapped=tapped))


def can_afford(state, cost, modes=()):
    """Can the active player pay `cost`? `modes`: engine deviations to mimic (see MODES); default is the real rule."""
    global MODES
    prev, MODES = MODES, frozenset(modes)
    try:
        return _payable_any(state, _pool_symbols(_me(state)), cost)
    finally:
        MODES = prev


# ---- timing -------------------------------------------------------------------------------------------------------

def _speed_name(speed):
    return speed.value if hasattr(speed, "value") else str(speed)


def timing_ok(state, speed):
    s = _speed_name(speed)
    mine = state.active_idx == state.turn_player_idx
    if s == "instant":
        return True
    if s == "your_turn":
        return mine
    return mine and state.phase is not None and state.phase.value in ("main1", "main2") and not state.stack


def default_speed(card_def, spec):
    if spec.get("speed") is not None:
        return spec["speed"]
    return game.turn.Speed.INSTANT if card_def.card_type == CardType.INSTANT else game.turn.Speed.SORCERY


def effective_cost(state, card_def):
    """Cast cost after the card's own generic-cost reduction (coloured pips are never reduced)."""
    cost = card_def.cast_cost
    red = REG.get(card_def.effect_id, {}).get("cost_reduction")
    if red is None or cost is None:
        return cost
    n = red(state)
    if n <= 0:
        return cost
    out = dict(cost)
    out["generic"] = max(0, out.get("generic", 0) - n)
    return out


# ---- the oracle ----------------------------------------------------------------------------------------------------

def oracle_labels(state, modes=()):
    """Legal labels, over the covered families, for the seat holding priority. `modes` (see MODES) makes the oracle mimic
    a known engine deviation; the default is the real rule."""
    global MODES
    prev, MODES = MODES, frozenset(modes)
    try:
        return _oracle_labels(state)
    finally:
        MODES = prev


def _oracle_labels(state):
    if state.active_mana_subdecision is not None:
        return set()  # exclusive priority: only the sub-decision's own buttons (family 'produce', not covered here)
    me = _me(state)
    pend = state.pending_resolution
    out = set()
    hand = list(me.hand)
    hand_names = [c.name for c in hand]

    # --- mana abilities and pool spending: usable under a payment, or speculatively in own main phase -------------
    paying = pend is not None and pend["kind"] in ("pay_cost", "pay_unless")
    # 601.2: a spell being cast (its targets, its non-mana costs) gives no window for mana abilities outside its payment.
    mid_cast = pend is not None and (pend["kind"] in ("choose_cast_mode", "choose_cast_x", "choose_delve_amount",
                                                      "choose_cast_copy") or bool(pend.get("mid_cast"))
                                     or (state.cast_in_flight is not None and not paying))
    own_main = (state.phase is not None and state.phase.value in ("main1", "main2")
                and state.active_idx == state.turn_player_idx)
    if not mid_cast and (paying or own_main):
        out |= _tap_labels(state, me, pend)
    if pend is not None and pend["kind"] == "pay_cost":
        rem = pend["remaining"]
        if any(v > 0 for v in rem.values()):
            gen = rem.get("generic", 0) > 0
            out |= {f"Spend {c} from pool" for c in POOL if me.mana_pool.get(c, 0) > 0 and (rem.get(c, 0) > 0 or gen)}

    if pend is not None:
        return out | _pending_labels(state, me, pend)  # everything below is a top-level action: legal only with nothing pending

    out.add("Pass")  # nothing pending: always (goad binds the declaration of attackers, a pending decision of its own)

    # --- lands ------------------------------------------------------------------------------------------------------
    if timing_ok(state, game.turn.Speed.SORCERY) and state.lands_played_this_turn == 0:
        out |= {f"Play land: {n}" for n in set(hand_names) if game.CARD_DEFS[n].card_type == CardType.LAND}

    # --- casting and other hand/graveyard/exile actions -------------------------------------------------------------
    for name in sorted(set(hand_names)):
        out |= _hand_card_labels(state, me, name)
    for name in sorted({c.name for c in me.graveyard}):
        out |= _graveyard_labels(state, me, name)
    out |= _exile_labels(state, me)
    out |= _battlefield_ability_labels(state, me)
    return out


# Kinds whose by-name "Choose: X" candidates the table offers, and the shared function that lists the candidates.
_CHOOSE_NAME = {
    "search_fetch": game.search_fetch_options, "throne_reveal": game.throne_reveal_options,
    "discard": game.discard_options, "discard_or_sacrifice": game.discard_or_sacrifice_discard_options,
    "order_triggers": game.order_triggers_options, "put_on_top": game.put_on_top_options,
    "ponder": game.ponder_options,
}
_CHOOSE_NAME_EXCL_DECLINE = {"ancient_stirrings": game.ancient_stirrings_options,
                             "malevolent_rumble": game.malevolent_rumble_options}


def _pending_labels(state, me, pend):
    """The decision buttons and "Choose: X" names legal while `pend` is open, from what each question asks (a "may" is
    always declinable, a button that pays needs the payment affordable, ...). The candidate NAMES come from the engine's
    per-kind option functions (shared, see the module doc); which kinds offer names, when, and which buttons exist is
    restated here."""
    kind, out = pend["kind"], set()
    ordering = pend.get("ordered") is not None
    if kind in _CHOOSE_NAME:
        out |= {f"Choose: {n}" for n in _CHOOSE_NAME[kind](state)}
    if kind in _CHOOSE_NAME_EXCL_DECLINE:
        out |= {f"Choose: {n}" for n in _CHOOSE_NAME_EXCL_DECLINE[kind](state) if n != "decline"}
    if kind in ("scry", "surveil"):
        if ordering:
            out |= {f"Choose: {n}" for n in game.scry_surveil_options(state)}
        if pend["remaining"]:
            out |= {"Keep (scry/surveil)", "Dispose (scry/surveil)"}
    if kind == "select_to_hand":
        if ordering:
            out |= {f"Choose: {n}" for n in game.select_to_hand_options(state)}
        if pend["remaining"]:
            out.add("Bottom (select to hand)")
            if pend["eligible"](pend["remaining"][0]):
                out.add("Keep (select to hand)")
    if kind == "ancient_stirrings" and not ordering:
        out.add("Decline (Ancient Stirrings)")
    if kind == "malevolent_rumble":
        out.add("Decline (Malevolent Rumble)")
    if kind == "ponder" and not pend["ordered"]:
        out.add("Shuffle (Ponder)")
    if kind == "pay_unless":
        out.add("Don't pay (unless)")
        if can_afford(state, pend["cost"]):
            out.add("Pay (unless)")
    if kind == "tuck_position":
        out |= {"Tuck: 2nd from top", "Tuck: bottom"}
    if kind == "may_reveal":
        out |= {"Reveal top card", "Don't reveal top card"}
    if kind == "may_tap_or_untap":
        out |= {"Toggle target (tap or untap)", "Leave target as it is"}
    if kind == "may_copy":
        out |= {"Copy spell", "Don't copy spell"}
    if kind == "may_cast":  # cascade: the hit is the last card it exiled; 702.85a and 719.3 restated from its specs
        out.add("Decline (may)")
        hit = state.exile[-1][0]
        spec = game.EFFECT_REGISTRY.get(hit.effect_id, {})
        plain = spec.get("cast")
        if plain is not None and (plain.get("extra_legal") is None or plain["extra_legal"](state)):
            out.add("Cast (may)")
        proto = spec.get("prototype")
        if proto is not None and sum(proto["cost"].values()) < 8:  # the prototyped spell's mana value, under Colossus's
            out.add("Cast (may, prototyped)")
    if kind == "search_fetch":
        out.add("Find nothing (search)")  # 701.23b: every search here is for a card of a stated quality
        if pend.get("optional"):
            out.add("Decline (search)")  # a "you may search" not taken: no shuffle
    if kind == "choose_graveyard_card" and pend.get("optional") and game.choose_graveyard_card_options(state):
        out.add("Decline (graveyard)")
    if kind == "discard" and pend.get("optional") and game.discard_options(state):
        out.add("Decline (discard)")
    if kind == "discard_or_sacrifice":
        out.add("Decline (discard or sacrifice)")
        if game.discard_or_sacrifice_can_sacrifice(state):
            out.add("Sacrifice a permanent (discard or sacrifice)")
    if kind == "madness_decision":
        out.add("Decline (madness)")
        if can_afford(state, REG[pend["card_def"].effect_id]["madness"]["cost"]):
            out.add("Cast (madness)")
    if kind == "choose_target_player":
        out.add("Target: yourself")
        if len(state.players) > 1:
            out.add("Target: opponent")
    if kind == "choose_any_target":
        if pend["allow_players"]:
            out.add("Target any: yourself")
            if len(state.players) > 1:
                out.add("Target any: opponent")
        if pend.get("optional", False):
            out.add("Choose no target")
    if kind == "choose_room":
        out |= {f"Enter room: {r}" for r in pend["options"]}
    if kind == "choose_card_type":
        out |= {"Choose type: creature", "Choose type: land"}
    if kind == "choose_a_color":
        out |= {f"Choose color: {c}" for c in COLORS}
    if kind == "choose_cast_x":
        for x in range(pend["max_x"] + 1):
            c = dict(pend["base_cost"])
            c["generic"] = c.get("generic", 0) + x
            if can_afford(state, c):
                out.add(f"X={x}")
    if kind == "choose_delve_amount":
        cd = pend["card_def"]
        for n in range(min(pend["max_n"], len(me.graveyard)) + 1):
            c = dict(cd.cast_cost)
            c["generic"] = max(0, c.get("generic", 0) - n)
            if can_afford(state, c):
                out.add(f"Delve {n}")
    if kind == "choose_cast_mode":
        cd = pend["card_def"]
        spec = REG.get(cd.effect_id, {})
        items = list((spec.get("cast_modes") or spec.get("x_cast_modes")).items())
        for i, (_n, m) in enumerate(items[:len(pend["modes"])]):
            if m.get("extra_legal") is not None and not m["extra_legal"](state):
                continue
            base = m.get("cost")
            if base is None:
                base = effective_cost(state, cd)
            if any(can_afford(state, {**base, "generic": base.get("generic", 0) + x})
                   for x in range(m.get("max_x", 0) + 1)):
                out.add(f"Mode {i + 1}")
    return out


def _cast_spec_labels(state, name, spec_owner_name=None):
    """Labels for casting `name` from HAND via its normal registry shapes."""
    card_def = game.CARD_DEFS[name]
    spec = REG.get(card_def.effect_id, {})
    out = set()
    cast = spec.get("cast")
    if cast is not None:
        speed = default_speed(card_def, cast)
        if (timing_ok(state, speed) and can_afford_keeping(state, effective_cost(state, card_def), cast.get("cost_legal"))
                and (cast.get("extra_legal") is None or cast["extra_legal"](state))):
            out.add(f"Cast {name}")
    modes = spec.get("cast_modes")
    if modes is not None:
        items = list(modes.items())
        speed = default_speed(card_def, items[0][1])
        if timing_ok(state, speed):
            for _n, m in items:
                if m.get("extra_legal") is not None and not m["extra_legal"](state):
                    continue
                cost = m.get("cost")
                if cost is None:
                    cost = effective_cost(state, card_def)
                if can_afford(state, cost):
                    out.add(f"Cast {name}")
                    break
    xmodes = spec.get("x_cast_modes")
    if xmodes is not None:
        items = list(xmodes.items())
        speed = default_speed(card_def, items[0][1])
        if timing_ok(state, speed):
            for _n, m in items:
                if m.get("extra_legal") is not None and not m["extra_legal"](state):
                    continue
                for x in range(m["max_x"] + 1):
                    c = dict(m["cost"])
                    c["generic"] = c.get("generic", 0) + x
                    if can_afford(state, c):
                        out.add(f"Cast {name}")
                        break
                else:
                    continue
                break
    delve = spec.get("delve")
    if delve is not None and timing_ok(state, default_speed(card_def, delve)):
        gy = len(_me(state).graveyard)
        for n in range(min(delve["max"], gy) + 1):
            c = dict(card_def.cast_cost)
            c["generic"] = max(0, c.get("generic", 0) - n)
            if can_afford(state, c):
                out.add(f"Cast {name}")
                break
    alt = spec.get("alt_cast")
    if alt is not None and timing_ok(state, default_speed(card_def, alt)) and alt["extra_legal"](state):
        out.add(f"Cast {name} (free)")
    plot = spec.get("plot")
    if plot is not None and timing_ok(state, default_speed(card_def, plot)) and can_afford(state, plot["cost"]):
        out.add(f"Plot {name}")
    omen = spec.get("omen")
    if omen is not None and timing_ok(state, default_speed(omen["card_def"], omen)) and can_afford(state, omen["cost"]):
        out.add(f"Cast {name} (omen)")
    proto = spec.get("prototype")
    if proto is not None and timing_ok(state, default_speed(proto["card_def"], proto)) and can_afford(state, proto["cost"]):
        out.add(f"Cast {proto['card_def'].name} (prototype)")
    return out


def _hand_card_labels(state, me, name):
    out = _cast_spec_labels(state, name)
    card_def = game.CARD_DEFS[name]
    spec = REG.get(card_def.effect_id, {})
    for key, label in (("forestcycle", "Forestcycle"), ("cycle", "Cycle")):
        cyc = spec.get(key)
        if cyc is not None and can_afford(state, card_def.extra[cyc["cost_key"]]):
            out.add(f"{label} {name}")
    return out


def _graveyard_labels(state, me, name):
    out = set()
    card_def = game.CARD_DEFS[name]
    spec = REG.get(card_def.effect_id, {})
    for key, label in (("flashback", "Flashback"), ("escape", "Escape")):
        gy = spec.get(key)
        if gy is None or not timing_ok(state, default_speed(card_def, gy)):
            continue
        cost = gy.get("cost")
        if cost is not None and not can_afford_keeping(state, cost, gy.get("cost_legal")):
            continue
        if gy["legal"](state):
            out.add(f"{label} {name}")
    ga = spec.get("graveyard_ability")
    if ga is not None and can_afford(state, card_def.extra[ga["cost_key"]]):
        out.add(f"Activate {name} (graveyard)")
    return out


def _exile_labels(state, me):
    out = set()
    # plotted copies: cast free on a later turn
    for c, stamp in me.exile:
        if stamp is None or not stamp < state.turn_number:
            continue
        spec = REG.get(c.effect_id, {})
        plot, cast = spec.get("plot"), spec.get("cast")
        if plot is None or cast is None:
            continue
        if timing_ok(state, default_speed(c, plot)) and (cast.get("extra_legal") is None or cast["extra_legal"](state)):
            out.add(f"Cast {c.name} (plotted)")
    # impulse: "you may play the exiled cards" until the deadline
    live = {cd.name: cd for cd, deadline in me.impulse if state.turn_number <= deadline}
    for name, cd in live.items():
        spec = REG.get(cd.effect_id, {})
        if cd.card_type == CardType.LAND:
            if timing_ok(state, game.turn.Speed.SORCERY) and state.lands_played_this_turn == 0:
                out.add(f"Play from exile: {name}")
            continue
        cast = spec.get("cast")
        if cast is not None and timing_ok(state, default_speed(cd, cast)) \
                and can_afford(state, cd.cast_cost) and (cast.get("extra_legal") is None or cast["extra_legal"](state)):
            out.add(f"Play from exile: {name}")
        for mode, m in (spec.get("cast_modes") or {}).items():
            if timing_ok(state, default_speed(cd, m)) and can_afford(state, m.get("cost", cd.cast_cost)) \
                    and (m.get("extra_legal") is None or m["extra_legal"](state)):
                out.add(f"Play from exile: {name} ({mode})")
    return out


def _can_pay_tap_cost(state, p):
    """{T} in an activation's cost: the permanent must be untapped and, if a creature, not summoning-sick (302.6)."""
    if p.tapped:
        return False
    if p.card_type == CardType.CREATURE and p.summoning_sick:
        from game.effects.stats import has_haste
        return has_haste(state, p)
    return True


def _battlefield_ability_labels(state, me):
    """Activated abilities. Whether an ability's cost includes {T} is the registry's per-ability "taps" key (card data); the
    player may activate with ANY eligible copy."""
    out = set()
    by_name = {}
    for p in me.battlefield:
        by_name.setdefault(p.card_def.name, []).append(p)
    for name, perms in by_name.items():
        for ability, spec in REG.get(perms[0].card_def.effect_id, {}).get("activated_abilities", {}).items():
            if not timing_ok(state, spec.get("speed", game.turn.Speed.INSTANT)):
                continue
            eligible = [p for p in perms if not spec["taps"] or _can_pay_tap_cost(state, p)]
            if "cost_key" in spec:
                # 601.2h: a permanent paying {T} can't also tap for mana toward the rest of the cost
                ok = any(_payable_any(state, _pool_symbols(me), p.card_def.extra[spec["cost_key"]],
                                      skip={p} if spec["taps"] else set(), tapped={p} if spec["taps"] else set())
                         for p in eligible)
                ok = ok and (spec.get("extra_legal") is None or spec["extra_legal"](state))
                cost_legal = spec.get("cost_legal")  # a sacrifice's fodder, kept through the mana (Makeshift Munitions)
                if cost_legal is not None and not spec["taps"]:
                    ok = ok and cost_legal(state) and can_afford_keeping(state, perms[0].card_def.extra[spec["cost_key"]], cost_legal)
            else:
                ok = any(spec["legal"](state, p) for p in eligible)
            if ok:
                out.add(f"Activate {name} ({ability})")
    return out


def _tap_labels(state, me, pend):
    """Every "Tap X [for c]" that is legal now. A tap is a mana ability: legal in any priority window, subject to the
    timing rule applied by the caller and, while a payment is open, to the strand rule. A label is legal if ANY
    permanent of that name can make that choice (the player picks which)."""
    remaining = pend["remaining"] if pend is not None and pend["kind"] == "pay_cost" else None
    pool = _pool_symbols(me)
    candidates = {}  # label -> [(permanent, produced symbols)] in battlefield order
    for p in me.battlefield:
        entry = REG.get(p.card_def.effect_id, {})
        if entry.get("mana_extra_choose") is not None:
            continue
        if source_alternatives(state, p) is None:
            continue
        spec = entry.get("mana")
        auras = _enchanting_auras(state, p)
        bonus = [a.flags["bonus_mana_color"] for a in auras if "bonus_mana_color" in a.flags]
        granted = set()
        for a in auras:
            granted |= a.flags.get("bonus_mana_colors", set())
        name = p.card_def.name
        if spec is not None:
            if spec[0] == "flexible":
                for c in spec[1]:
                    candidates.setdefault(f"Tap {name} for {c}", []).append((p, [c] + bonus))
            else:
                candidates.setdefault(f"Tap {name}", []).append((p, _native_output(state, me, p, spec) + bonus))
        for c in sorted(granted):
            candidates.setdefault(f"Tap {name} for {c}", []).append((p, [c] + bonus))
    out = set()
    for label, cands in candidates.items():
        for p, produced in cands:
            if remaining is None:
                out.add(label)
                break
            entry = REG.get(p.card_def.effect_id, {})
            dying = entry.get("mana_tap_removes_self") is not None and entry["mana_tap_removes_self"](state, p)
            extra = pend.get("extra_legal")
            gone = [p] if extra is not None and _tap_sacrifices(state, p) else []
            taps = set() if entry.get("mana_no_tap", False) else {p}  # Wall of Roots' ability doesn't tap it
            if any(_payable_any(state, pool + produced, remaining, exclude={p} if dying else set(), skip={p} | skip,
                                tapped=taps)
                   for skip in _skip_sets(state, extra, gone=gone)):
                out.add(label)
                break
    return out


def _tap_sacrifices(state, p):
    """Rules text: a mana ability whose cost is "Sacrifice this" (Lotus Petal, Treasure), or the registry's own
    declaration that tapping removes the permanent (Wall of Roots at lethal damage)."""
    entry = REG.get(p.card_def.effect_id, {})
    return p.card_def.name in ("Lotus Petal", "Treasure") or (
        entry.get("mana_tap_removes_self") is not None and bool(entry["mana_tap_removes_self"](state, p)))


def _skip_sets(state, extra, gone=()):
    """601.2h: a spell with a non-mana cost (`extra`, its registry predicate) needs that cost payable too. A source that is
    sacrificed by being tapped (Lotus Petal, Treasure) may be the only thing paying it. Returns every set of such sources
    that must be left untapped, one per set the player could consume while `extra` still holds with `gone` + that set off
    the battlefield ([set()] when there is no predicate or nothing to protect)."""
    if extra is None:
        return [set()]
    me = _me(state)
    removable = [p for p in me.battlefield if p not in gone and source_alternatives(state, p) is not None
                 and _tap_sacrifices(state, p)]
    out = []
    for r in range(len(removable), -1, -1):
        for consumed in itertools.combinations(removable, r):
            off = list(gone) + list(consumed)
            idx = [(me.battlefield.index(p), p) for p in off]
            for _i, p in idx:
                me.battlefield.remove(p)
            try:
                ok = bool(extra(state))
            finally:
                for i, p in sorted(idx, key=lambda t: t[0]):
                    me.battlefield.insert(i, p)
            if ok:
                out.append({p for p in removable if p not in consumed})
    return out


def can_afford_keeping(state, cost, extra):
    """can_afford, but leaving the spell's own non-mana cost (`extra`) payable (see _skip_sets)."""
    return any(_payable_any(state, _pool_symbols(_me(state)), cost, skip=skip) for skip in _skip_sets(state, extra))


def _native_output(state, me, p, spec):
    kind = spec[0]
    if kind == "fixed":
        return [spec[1]]
    if kind == "fixed_multi":
        return list(spec[1])
    if kind == "tron":
        return (["C"] * (3 if p.card_def.extra["tron_type"] == "Tower" else 2)) if _tron_online(me) else ["C"]
    if kind == "count":
        return [spec[1]] * sum(1 for q in me.battlefield if spec[2](q))
    if kind == "count_all":
        return [spec[1]] * sum(1 for pl in state.players for q in pl.battlefield if spec[2](q))
    raise ValueError(kind)
