"""Mana system (cast-then-pay, real rule 601.2): what a permanent produces,
activating a mana ability to float mana into the pool (activate_mana_source),
spending that pool to pay a cost (begin_pay_cost + execute_pool_spend), and the
affordability check every cast/activate legality gate runs (plan_payment, over
available_mana_units + can_pay).

ORDERING. Real Magic settles modes/targets/X and the total cost (601.2e)
before activating mana abilities (601.2f) and paying (601.2g): a cast is legal
when the pool PLUS still-untapped sources could cover the cost, and sources
are tapped during the payment itself.

THE STRANDING INVARIANT. There is no "Abandon payment" action, so a payment
that cannot finish leaves no legal action at all (an all-False mask, a hard
error). Two things uphold the invariant that a begun payment can always be
finished:
  1. plan_payment is EXACT -- see can_pay.
  2. every action taken while a payment is open is legal only if the payment
     is still completable afterwards (drl_env's own gates call back into
     can_pay for this).
# AUTHORIZED SIMPLIFICATION (D-77): (2) is a deviation from real Magic, which lets a
# player tap a source for the wrong color and rewinds the illegal payment (732)
# -- approved by the repo owner 2026-11-12 (recorded as accepted; it is what makes
# "no undo" safe). tests/component/action_space/ treats it as authorized.

References registry.EFFECT_REGISTRY only inside function bodies -- the
lazy-lookup convention every submodule here uses to stay import-order-safe."""

from itertools import combinations, product

from . import registry
from .cards import CardType, EffectId
from .resolution import begin_resolution, complete_resolution


def _has_haste(state, permanent):
    """Delegates to stats.has_haste (shared with combat.creature_attack_eligible).
    Lazy import to keep mana.py's load-order convention."""
    from .effects.stats import has_haste
    return has_haste(state, permanent)


def tap_summoning_locked(state, permanent):
    """A CREATURE ability with {T} in its cost can't be activated while
    summoning sick (302.6), unless it has haste. Non-creatures are never
    summoning sick.

    Exception: an ability with no {T} in its cost (mana_no_tap, e.g. Wall of
    Roots) is not gated -- 302.6 restricts only {T}/{Q} abilities."""
    if permanent.card_type != CardType.CREATURE:
        return False
    if registry.EFFECT_REGISTRY.get(permanent.card_def.effect_id, {}).get("mana_no_tap", False):
        return False  # no {T} in the cost -> summoning sickness doesn't apply
    return permanent.summoning_sick and not _has_haste(state, permanent)


TRON_TYPES = {"Mine", "Power Plant", "Tower"}
COLORS = ("W", "U", "B", "R", "G")
POOL_COLORS = COLORS + ("C",)  # every symbol a mana source can actually produce


def _cost_satisfied(remaining):
    return not any(v > 0 for v in remaining.values())


def controls_all_tron_types(state):
    present = {
        p.card_def.extra["tron_type"]
        for p in state.battlefield
        if p.card_def.effect_id == EffectId.TRON_LAND
    }
    return TRON_TYPES.issubset(present)


_enchanting_cache = None  # (state, {id(permanent): [auras enchanting it]}) -- see _enchanting/reset_mana_cache


def _enchanting(state, permanent):
    """Every Aura on EITHER player's battlefield currently enchanting `permanent`: an Aura can enchant the other
    player's land (Utopia Sprawl / Abundant Growth may target either side), and the land's controller still gets
    what it grants (Utopia Sprawl: "its controller adds an additional mana"). Cached per state object, like drl_env's own sweep caches: safe only
    because a legal_action_mask sweep never mutates state mid-sweep, and
    only because reset_mana_cache runs before AND after each sweep -- never
    trust this to outlive one sweep on its own."""
    global _enchanting_cache
    if _enchanting_cache is None or _enchanting_cache[0] is not state:
        by_target = {}
        for player in state.players:
            for aura in player.battlefield:
                target = aura.flags.get("enchanting")
                if target is not None:
                    by_target.setdefault(id(target), []).append(aura)
        _enchanting_cache = (state, by_target)
    return _enchanting_cache[1].get(id(permanent), ())


def reset_mana_cache():
    """Called by drl_env.legal_action_mask before and after each sweep --
    see _enchanting's own docstring for why this can't self-invalidate."""
    global _enchanting_cache
    _enchanting_cache = None


def _bonus_mana_symbols(state, permanent):
    """Utopia Sprawl's mechanic: an Aura with a "bonus_mana_color" flag adds
    that color's symbol on every tap of this permanent, automatic and on
    top of whatever ability was used (contrast _granted_mana_colors,
    Abundant Growth's competing ability)."""
    return [
        aura.flags["bonus_mana_color"]
        for aura in _enchanting(state, permanent)
        if "bonus_mana_color" in aura.flags
    ]


def _granted_mana_colors(state, permanent):
    """Colors a competing granted ability (Abundant Growth's "{T}: Add one
    mana of any color") lets this permanent tap for, IN ADDITION to its
    native ability -- the agent picks one or the other each tap, unlike
    _bonus_mana_symbols above."""
    granted = set()
    for aura in _enchanting(state, permanent):
        granted |= aura.flags.get("bonus_mana_colors", set())
    return granted


def mana_output(permanent, state, color_choice=None, exclude=()):
    """Mana symbols this permanent would produce if tapped for its plain
    mana ability right now. Raises if effect_id isn't a simple source or a
    required/forbidden color_choice is missing/invalid.

    A granted color (_granted_mana_colors) is checked first and, if
    matched, short-circuits the registry-driven dispatch below -- a
    separate ability, not a variant of the native one.

    exclude: permanents to treat as already gone from the battlefield when
    evaluating a "count"/"count_all" predicate (e.g. Overgrown Battlement's
    "per Wall you control") -- see units_after's own docstring for why this
    exists: a hypothetical tap can itself remove a DIFFERENT, still-untapped
    source's own predicate match, which a plain snapshot can't see."""
    effect = permanent.card_def.effect_id
    spec = registry.EFFECT_REGISTRY.get(effect, {}).get("mana")
    if spec is None:
        raise ValueError(f"{permanent.card_def.name} is not a simple mana source")
    if color_choice is not None and color_choice in _granted_mana_colors(state, permanent):
        return [color_choice] + _bonus_mana_symbols(state, permanent)
    kind = spec[0]
    if kind == "tron":
        if color_choice is not None:
            raise ValueError(f"{permanent.card_def.name} has no color choice")
        if not controls_all_tron_types(state):
            output = ["C"]
        else:
            # Tower doubles to {C}{C}{C} when online; Mine/Power Plant double to {C}{C}.
            output = ["C", "C", "C"] if permanent.card_def.extra["tron_type"] == "Tower" else ["C", "C"]
    elif kind == "fixed":
        if color_choice is not None:
            raise ValueError(f"{permanent.card_def.name} has no color choice")
        output = [spec[1]]
    elif kind == "fixed_multi":
        # ("fixed_multi", (symbol, ...)): all symbols from one tap (Rakdos Carnarium).
        if color_choice is not None:
            raise ValueError(f"{permanent.card_def.name} has no color choice")
        output = list(spec[1])
    elif kind == "flexible":
        choices = spec[1]
        if color_choice not in choices:
            raise ValueError(f"{permanent.card_def.name} cannot produce {color_choice}")
        output = [color_choice]
    elif kind == "count":
        # ("count", symbol, predicate): one symbol per matching permanent you control (Overgrown Battlement).
        if color_choice is not None:
            raise ValueError(f"{permanent.card_def.name} has no color choice")
        symbol, predicate = spec[1], spec[2]
        output = [symbol] * sum(1 for p in state.battlefield if p not in exclude and predicate(p))
    elif kind == "count_all":
        # ("count_all", symbol, predicate): like "count" but over BOTH
        # players' battlefields (Priest of Titania).
        if color_choice is not None:
            raise ValueError(f"{permanent.card_def.name} has no color choice")
        symbol, predicate = spec[1], spec[2]
        output = [symbol] * sum(1 for pl in state.players for p in pl.battlefield if p not in exclude and predicate(p))
    else:
        raise ValueError(f"{permanent.card_def.name} is not a simple mana source")
    return output + _bonus_mana_symbols(state, permanent)


def _reserved(state, permanent):
    """Is `permanent` paying {T} as part of the cost now being paid (begin_pay_cost's `reserved`)? Then it can't also
    tap for mana toward that cost (601.2h: a tapped permanent can't pay {T})."""
    pending = state.pending_resolution
    return pending is not None and pending["kind"] == "pay_cost" and any(permanent is r for r in pending.get("reserved", ()))


def begin_pay_cost(state, cost, on_complete, counts_as_cast=True, reserved=()):
    """CR 601.2f/601.2g: the payment window, entered once `cost` is known
    payable (callers gate on plan_payment first) -- the agent activates
    mana abilities and spends the pool, one action at a time, until `cost`
    is covered.

    `announced` records the cost as it stood when the payment opened,
    alongside `remaining` which shrinks as it's paid -- lets a strand bug
    report distinguish a bad plan_payment from supply consumed afterwards.

    A cost already fully covered before any spend (e.g. Lotus Petal's
    empty {} cast cost) completes immediately.

    counts_as_cast=True (default) increments state.casting_depth for the
    duration, so game.turn._run_priority_round_gen won't run a
    state-based-action check while this spell/ability is still being cast
    (see casting_depth's own docstring on game.state.GameState). The
    caller's matching game.effects.stack.push_to_stack decrements it back.
    Pass False for a cost that is not a cast and never reaches push_to_stack,
    which would leak the counter otherwise: paying for an outcome of
    something ALREADY on the stack (handlers_casting.pay_unless_pay --
    Ward/Spell Pierce) and Plot (drl_env._actions_cast_altzone), and the
    payment inside a cast or activation already counted by
    game.effects.stack.begin_cast / begin_activation (pay_cast_cost_then).

    reserved: permanents whose {T} is also part of this cost (Tocasia's Dig
    Site's "{3}, {T}"), so none of them taps for mana while it is paid; the
    caller taps them afterwards."""
    # The STRANDING INVARIANT (see module docstring), checked here so a
    # caller that skipped plan_payment fails with the guilty call site in
    # the traceback, not several actions later as an opaque all-False mask.
    # An explicit raise, not `assert`, since assert no-ops under -O.
    if not can_pay(units_after(state, tapped=reserved), cost):
        raise AssertionError(
            f"begin_pay_cost opened an unpayable cost {dict(cost)} -- available units "
            f"{sorted(''.join(sorted(u)) for u in available_mana_units(state))}, pool "
            f"{dict(state.mana_pool)}. This caller did not gate on plan_payment, or gated on a "
            f"DIFFERENT cost than it went on to charge."
        )
    if counts_as_cast:
        state.casting_depth += 1
    begin_resolution(state, "pay_cost", on_complete, remaining=dict(cost), announced=dict(cost), reserved=tuple(reserved))
    if _cost_satisfied(state.pending_resolution["remaining"]):
        complete_resolution(state)


def mana_tap_gate_open(state, permanent):
    """Is `permanent` free of the tap/summoning-sickness half of mana-source
    availability RIGHT NOW? Untapped -- UNLESS mana_no_tap (e.g. Wall of
    Roots: no {T} in the ability's own cost, so its OWN tapped state never
    gates it, same exception tap_summoning_locked already carries for the
    identical reason) -- and not summoning-locked (302.6) -- and not paying
    {T} as part of the cost now being paid (begin_pay_cost's `reserved`).

    THE ONE PLACE this specific condition lives, full stop -- not "the one
    place for plain mana sources, duplicated elsewhere for Saruli-shaped
    ones." Until 2026-08-23 this exact check was copy-pasted here AND in
    drl_env._actions_mana._find_mana_extra_source (Saruli Caretaker's own
    source lookup, which can't call tappable_for_mana below because that
    function deliberately excludes mana_extra_choose sources for an
    unrelated reason -- see its docstring). The copies drifted: this one
    gained the mana_no_tap exception, the other didn't, and mid-payment
    that mismatch stranded a real cast of Lotleth Giant when Saruli tapped
    Wall of Roots as its cost (an all-False mask, a hard crash in
    production league training) -- fixing tappable_for_mana ALONE had
    already made the promise, but nothing enforced the duplicate honoring
    it. A shared function makes that class of drift impossible rather than
    merely fixed once: there is now nowhere else this condition could be
    re-typed out of sync. Do not inline this check anywhere else -- import
    and call this."""
    entry = registry.EFFECT_REGISTRY.get(permanent.card_def.effect_id, {})
    no_tap = entry.get("mana_no_tap", False)
    if _reserved(state, permanent):
        return False  # its {T} is part of the cost being paid
    return not ((permanent.tapped and not no_tap) or tap_summoning_locked(state, permanent))


def extra_choose_usable(state, permanent):
    """Can `permanent`'s mana_extra_choose ability (Saruli Caretaker: "{T},
    Tap an untapped creature you control: Add one mana of any color") be
    activated right now, fodder aside? mana_tap_gate_open (untapped, not
    summoning-locked: its own {T}), plus any mana_extra_available condition.
    Shared by the supply model (convert_unit) and drl_env's activation gate
    (_find_mana_extra_source), so the two can't disagree."""
    entry = registry.EFFECT_REGISTRY.get(permanent.card_def.effect_id, {})
    if entry.get("mana_extra_choose") is None or not mana_tap_gate_open(state, permanent):
        return False
    extra = entry.get("mana_extra_available")
    return extra is None or extra(state, permanent)


def extra_choose_fodder(state, source, tapped=()):
    """The creatures `source`'s mana_extra_choose cost may tap right now
    ("Tap an untapped creature you control"): untapped, not `source`
    itself, passing its predicate, and not paying {T} for the cost being
    paid (_reserved). Summoning sickness doesn't matter: the cost taps the
    creature, not through its own {T} ability (302.6). `tapped`: permanents
    to treat as tapped already (units_after's hypothetical). The one place
    this condition lives: the supply model (convert_unit), drl_env's
    activation gate and the pointer mask over the target all call it."""
    pred = registry.EFFECT_REGISTRY.get(source.card_def.effect_id, {}).get("mana_extra_choose")
    if pred is None:
        return []
    return [q for q in state.battlefield
            if q is not source and not q.tapped and q not in tapped and pred(q) and not _reserved(state, q)]


def tappable_for_mana(state, permanent):
    """Can `permanent` be tapped for mana RIGHT NOW? mana_tap_gate_open,
    plus its extra availability condition (Wall of Roots' once-per-turn,
    tracked independently via permanent.flags, not permanent.tapped)
    satisfied.

    Both mana_ability_options and source_mana_units call this, so they
    can't disagree about what's usable. Excludes mana_extra_choose (Saruli
    Caretaker), whose activation needs a choice enumerated atomically
    alongside it: its availability is extra_choose_usable, and its supply a
    Convert unit (convert_unit), not plain units."""
    entry = registry.EFFECT_REGISTRY.get(permanent.card_def.effect_id, {})
    if not mana_tap_gate_open(state, permanent):
        return False
    if entry.get("mana_extra_choose") is not None:
        return False
    extra = entry.get("mana_extra_available")
    return extra is None or extra(state, permanent)


def mana_ability_options(state):
    """Every (name, color_choice) mana ability the active player can
    activate RIGHT NOW, one per distinct source name -- legal in any
    priority window, even mid-resolution (605.1a/605.3b). Lists only what
    CAN produce mana now (tappable_for_mana); spending happens separately.
    Mana filters are a separate pool->pool conversion, not listed here."""
    options, seen = [], set()

    def _add(key):
        if key not in seen:
            seen.add(key)
            options.append(key)

    for p in state.battlefield:
        if not tappable_for_mana(state, p):
            continue
        spec = registry.EFFECT_REGISTRY.get(p.card_def.effect_id, {}).get("mana")
        kind = spec[0] if spec is not None else None
        if kind in ("fixed", "fixed_multi", "tron", "count", "count_all"):
            _add((p.card_def.name, None))
        elif kind == "flexible":
            for color in spec[1]:
                _add((p.card_def.name, color))
        # Abundant Growth's granted colors are a per-instance runtime fact
        # (every Forest shares one effect_id), so they're offered here
        # rather than via the spec branch above.
        for color in _granted_mana_colors(state, p):
            _add((p.card_def.name, color))
    return options


def activate_mana_source(state, permanent, color_choice=None):
    """Activate `permanent`'s mana ability immediately: tap it (unless
    mana_no_tap), add its produced symbols to the pool (float_mana), and
    run any on_tap side effect (Lotus Petal/Treasure self-sac, Wall of
    Roots counter). No pending resolution -- a mana ability resolves at
    once, never using the stack. The public game record (game.record) gets
    a "mana" event, folded into the payment when one is open."""
    no_tap = registry.EFFECT_REGISTRY.get(permanent.card_def.effect_id, {}).get("mana_no_tap", False)
    if not no_tap:
        permanent.tapped = True
    produced = mana_output(permanent, state, color_choice)
    float_mana(state, produced)
    state.log_event("mana_tap", permanent=(permanent.card_def.name, permanent.slot),
                    mode="no_tap" if no_tap else "normal", produced=produced)
    state.record_event("mana", source=permanent, produced=produced, tapped=not no_tap)
    on_tap = registry.EFFECT_REGISTRY.get(permanent.card_def.effect_id, {}).get("on_tap")
    if on_tap is not None:
        on_tap(state, permanent)


def float_mana(state, symbols, taggable=True):
    """Adds `symbols` (a mana-producing EVENT's output, e.g. ["G"] or
    ["G", "G", "G"]) to state.mana_pool, one add per symbol.

    Also tags the floated pip in state.mana_pool_single_pip when the event
    added EXACTLY 1 symbol (len(symbols) == 1) -- dynamic per-event, not a
    static per-source-kind rule. See PlayerState.mana_pool_single_pip for
    the full tag rationale.

    taggable=False forces no tag even for a 1-symbol event -- used only by
    a mana filter's output pip, a deliberate pool->pool conversion that
    must never be punished as reflexive tapping."""
    pool = state.mana_pool
    for symbol in symbols:
        pool[symbol] = pool.get(symbol, 0) + 1
    if taggable and len(symbols) == 1:
        single = state.mana_pool_single_pip
        color = symbols[0]
        single[color] = single.get(color, 0) + 1


def discount_departing_source(state, permanent, owner_idx):
    """`permanent` just became available for a fresh tap this phase without
    being tapped for it -- sacrificed, or untapped by an effect after
    already being tapped. Tapping it right then would have been free
    value, so any single-pip-tagged mana of a color it can produce is
    retroactively excused from burn.

    mana_pool_single_pip has no per-source identity, so this discounts
    whichever candidate color currently has the most tagged mana floating
    (state.rng breaks ties over sorted colors).

    Only "fixed" and "flexible" mana-spec kinds qualify -- the kinds that
    always produce exactly one symbol per tap."""
    spec = registry.EFFECT_REGISTRY.get(permanent.card_def.effect_id, {}).get("mana")
    if spec is None or spec[0] not in ("fixed", "flexible"):
        return
    candidates = [spec[1]] if spec[0] == "fixed" else sorted(spec[1])
    single = state.players[owner_idx].mana_pool_single_pip
    positive = [c for c in candidates if single.get(c, 0) > 0]
    if not positive:
        return
    best = max(single[c] for c in positive)
    tied = [c for c in positive if single[c] == best]
    color = tied[0] if len(tied) == 1 else state.rng.choice(tied)
    single[color] -= 1
    if single[color] <= 0:
        del single[color]


def pool_spend_options(state):
    """While a pay_cost resolution is pending: every floating-pool color
    with a nonzero balance that would still make progress on the remaining
    cost right now -- matching a live colored need, or (any color) an
    outstanding generic need."""
    pending = state.pending_resolution
    remaining = pending["remaining"]
    if _cost_satisfied(remaining):
        return []
    generic_needed = remaining.get("generic", 0) > 0
    return sorted(
        color for color in POOL_COLORS
        if state.mana_pool.get(color, 0) > 0 and (remaining.get(color, 0) > 0 or generic_needed)
    )


def spend_one_pip(state, color):
    """Decrements one floating pip of `color`, applying the spend-order
    convention: an UNTAGGED (multi-pip-burst-sourced) pip is always spent
    BEFORE a TAGGED (single-pip-sourced) one, so a burst source's own
    unavoidable excess absorbs blame ahead of a genuinely avoidable
    single-pip tap.

    Precondition: `color` must already have a positive balance in
    state.mana_pool -- callers gate on pool_spend_options first."""
    pool = state.mana_pool
    single = state.mana_pool_single_pip
    total = pool[color]
    tagged = single.get(color, 0)
    if tagged >= total:  # no untagged pip of this color remains
        single[color] = tagged - 1
        if single[color] <= 0:
            del single[color]
    pool[color] = total - 1
    if pool[color] <= 0:
        del pool[color]


def execute_pool_spend(state, color):
    """Spend one floating pip of `color` toward the pending cost: its own
    matching colored need first, else outstanding generic -- which color to
    preserve for a possible same-phase second spell is the agent's decision,
    made explicitly here."""
    pending = state.pending_resolution
    spend_one_pip(state, color)
    state.record_spend(color)  # the public game record: which mana paid (game.record.spend)
    # One of three exemptions game.turn._empty_mana_pools checks before tallying a burn as a mistake.
    state.cost_paid_this_phase = True

    remaining = pending["remaining"]
    need = remaining.get(color, 0)
    if need > 0:
        remaining[color] = need - 1
        toward = "colored"
    else:
        remaining["generic"] = max(0, remaining.get("generic", 0) - 1)
        toward = "generic"
    state.log_event("mana_spend", color=color, toward=toward)

    if _cost_satisfied(remaining):
        complete_resolution(state)


def _pool_units(pool):
    """A floating pool as can_pay units: one singleton entry per pip."""
    return [frozenset({color}) for color, n in pool.items() for _ in range(n)]


def pool_can_pay(pool, cost):
    """True iff the floating `pool` ALONE already covers `cost` -- specific
    pips by their own symbol, generic by any leftover. Narrower than
    plan_payment (which also counts what's still tappable).

    Answered by can_pay over pool-only units, not a separate reduction
    walk -- one algorithm, not two that can drift. Pure (no mutation)."""
    return can_pay(_pool_units(pool), cost)


class EitherOr(tuple):
    """A supply unit with two ways to be used: `alternatives` is a tuple of alternatives, each a tuple of ordinary units.
    Equal by value (it is a tuple), so units_after can remove it from a unit list like any other unit."""

    @property
    def alternatives(self):
        return tuple(self)


class Filter(tuple):
    """A mana filter's supply (registry "filter_mana": Conduit Pylons, Barrels
    of Blasting Jelly, Chromatic Star): "{1}[, {T}][, Sacrifice]: Add one
    mana of <colors>", a mana ability usable mid-payment (605.1a) -- it turns
    one unit (the {1}) into one unit of `output`, and a {T} filter also gives
    up its own mana (`self_units`). Equal by value, like EitherOr; can_pay
    tries using it or not, on each distinct input."""

    @property
    def self_units(self):
        return self[0]

    @property
    def output(self):
        return self[1]


class Convert(tuple):
    """A Saruli Caretaker's supply (registry "mana_extra_choose"): "{T}, Tap
    an untapped creature you control: Add one mana of any color", a mana
    ability usable mid-payment like any other (605.1a). Using it taps one of
    its `fodder` creatures -- each (key, units): that creature's id and the
    units it would stop making -- and adds one unit of `output`. `key` is
    this Saruli's id, so another Saruli tapping it as fodder takes this
    supply away. Equal by value, like Filter; can_pay tries it unused or
    with each fodder."""

    @property
    def key(self):
        return self[0]

    @property
    def fodder(self):
        return self[1]

    @property
    def output(self):
        return self[2]


def filter_usable(state, permanent):
    """Can `permanent`'s mana filter be activated now? Unused this turn for a
    once-each-turn filter (Barrels), else untapped and not summoning-locked."""
    spec = registry.EFFECT_REGISTRY.get(permanent.card_def.effect_id, {}).get("filter_mana")
    if spec is None or _reserved(state, permanent):
        return False
    if spec.get("once_each_turn"):
        return not permanent.flags.get("used_this_turn", False)
    return not permanent.tapped and not tap_summoning_locked(state, permanent)


def filter_unit(state, permanent, exclude=()):
    """`permanent`'s Filter unit, or None if it has no usable filter."""
    if not filter_usable(state, permanent):
        return None
    spec = registry.EFFECT_REGISTRY[permanent.card_def.effect_id]["filter_mana"]
    taps = not spec.get("once_each_turn")
    own = tuple(source_mana_units(state, permanent, exclude=exclude)) if taps else ()
    return Filter((own, frozenset(spec["colors"])))


def source_mana_units(state, permanent, exclude=()):
    """The mana units `permanent` could still contribute, or () if it can't
    be tapped for mana right now. A "unit" is one mana symbol, as the
    frozenset of colors it could be -- singleton for a determined output,
    wider for a color CHOICE. The one exception is an EitherOr: a source that
    makes SEVERAL symbols and also carries an Aura-granted ability (Rakdos
    Carnarium + Abundant Growth) can be tapped for its own symbols OR for the
    granted one mana, which no flat list of single-symbol units can say; can_pay
    resolves it exactly, trying each way.

    exclude: forwarded to mana_output -- see its own docstring.

    Shares tappable_for_mana with mana_ability_options, so the two can't
    disagree about what's usable.

    That shared gate excludes mana_extra_choose (Saruli Caretaker): its
    supply is no plain unit, since its cost taps ANOTHER creature, often
    itself a mana source (Overgrown Battlement, Llanowar Elves) -- a swap,
    not a gain. convert_unit expresses it, and can_pay resolves it."""
    if not tappable_for_mana(state, permanent):
        return ()
    spec = registry.EFFECT_REGISTRY.get(permanent.card_def.effect_id, {}).get("mana")
    granted = _granted_mana_colors(state, permanent)
    if spec is None and not granted:
        return ()

    # Utopia Sprawl's bonus rides along with any tap, added to the native output.
    bonus = [frozenset({c}) for c in _bonus_mana_symbols(state, permanent)]

    if spec is None:  # a grant with no native mana ability of its own
        native = [granted]
    elif spec[0] == "flexible":
        # One symbol either way -- native choices and granted color collapse into one unit.
        native = [set(spec[1]) | granted]
    else:
        # Every other kind produces a DETERMINED multiset (fixed/fixed_multi/
        # tron/count/count_all) -- ask mana_output rather than approximating.
        # It already appends the bonus, so strip it off and re-add once below.
        full = mana_output(permanent, state, exclude=exclude)
        symbols = full[:len(full) - len(bonus)] if bonus else full
        if granted and len(symbols) == 1:
            native = [set(symbols) | granted]  # one symbol either way -- still exact
        elif granted:
            # A grant on a source that makes 0 or 2+ symbols: either its own symbols or the one granted mana (the bonus
            # rides along with either). Expressed as an EitherOr so supply is neither overstated nor understated.
            return [EitherOr((tuple(frozenset({s}) for s in symbols), (frozenset(granted),)))] + bonus
        else:
            native = [{s} for s in symbols]
    return [frozenset(colors) for colors in native] + bonus


def convert_unit(state, permanent, exclude=(), tapped=(), withheld=()):
    """`permanent`'s Convert unit (a usable mana_extra_choose ability: Saruli
    Caretaker), or None. Each fodder creature (extra_choose_fodder, less
    `exclude`) comes with the units tapping it takes away: its own mana
    (source_mana_units) and its Filter, as units_after takes them -- none of
    its mana for a mana_no_tap source (Wall of Roots), whose mana ability
    doesn't need it untapped, and nothing for one in `withheld`, whose units
    the caller has already taken out. `tapped` (units_after's hypothetical):
    such a Saruli has no unit, and such a creature is no fodder."""
    if permanent in tapped or not extra_choose_usable(state, permanent):
        return None
    fodder = []
    for q in extra_choose_fodder(state, permanent, tapped=tapped):
        if q in exclude:
            continue
        lost = []
        if q not in withheld:
            if not registry.EFFECT_REGISTRY.get(q.card_def.effect_id, {}).get("mana_no_tap", False):
                lost.extend(source_mana_units(state, q, exclude=exclude))
            f = filter_unit(state, q, exclude=exclude)
            if f is not None:
                lost.append(f)
        fodder.append((id(q), tuple(lost)))
    if not fodder:
        return None
    output = frozenset(registry.EFFECT_REGISTRY[permanent.card_def.effect_id]["mana"][1])
    return Convert((id(permanent), tuple(fodder), output))


def available_mana_units(state, exclude=(), tapped=(), withheld=()):
    """Every mana unit the ACTIVE player could still put toward a cost right
    now: one per floating pool pip, plus whatever each untapped, available
    source would produce (source_mana_units), plus a Filter per usable mana
    filter (filter_unit), plus a Convert per usable Saruli Caretaker
    (convert_unit; `tapped` and `withheld`, units_after's, are forwarded to
    it).

    exclude: permanents to treat as already gone from the battlefield --
    both their own contribution AND any OTHER source's "count"/"count_all"
    predicate match (see units_after's own docstring for why this exists).
    Forwarded into source_mana_units for every remaining permanent, not
    just used to skip iterating the excluded ones, since a count-based
    source's own predicate scan reads state.battlefield directly and has
    no other way to learn about the exclusion.

    Deliberately NOT cached, unlike _enchanting: plan_payment is called
    directly by cards and tests, not just sweep legal_fns, so a state-keyed
    cache goes stale the moment anything taps between calls. Pure (no
    mutation)."""
    units = _pool_units(state.mana_pool)
    for p in state.battlefield:
        if p in exclude:
            continue
        units.extend(source_mana_units(state, p, exclude=exclude))
        f = filter_unit(state, p, exclude=exclude)
        if f is not None:
            units.append(f)
        c = convert_unit(state, p, exclude=exclude, tapped=tapped, withheld=withheld)
        if c is not None:
            units.append(c)
    return units


def can_pay(units, cost):
    """EXACT: could `cost` be paid using `units` (available_mana_units' shape)?

    Two conditions, both necessary and sufficient:
      1. total unit count >= total pips demanded (generic accepts any
         color, so only the count matters for it);
      2. Hall's condition on the colored half: for every non-empty subset S
         of demanded colors, units able to produce some color in S are at
         least the pips demanded across S.
    Neither implies the other: {G:2} against [{G,R}, {R}] fails (2) while
    passing (1); {G:1, generic:1} against [{G}] fails (1) while passing (2).

    Exactness matters in both directions: a false positive lets a payment
    begin that cannot finish (all-False mask, hard error); a false negative
    hides a legal cast. At most six colors can be demanded, so the subset
    sweep is at most 63 iterations, far fewer in practice.

    Over-production is free: every unit counts as available with no "should
    I tap it" decision folded in -- that stays the agent's own choice.

    An EitherOr unit (a multi-symbol source with a granted ability) is resolved by trying each of its alternatives and
    asking the two conditions above of the resulting flat list: exact, and exponential only in the number of such
    sources (one or two at most). A Filter unit is resolved before them, the same way: unused, or used on each distinct
    input unit (that unit and the filter's own mana out, one unit of its output in). A Convert unit (Saruli Caretaker)
    is resolved first of all: unused, or tapping each of its fodder creatures (_can_pay_converted).
    Pure (no mutation)."""
    converts = [u for u in units if isinstance(u, Convert)]
    if converts:
        return _can_pay_converted([u for u in units if not isinstance(u, Convert)], converts, cost, frozenset())
    filters = [u for u in units if isinstance(u, Filter)]
    if filters:
        return _can_pay_filtered([u for u in units if not isinstance(u, Filter)], filters, cost)
    choices = [u for u in units if isinstance(u, EitherOr)]
    if choices:
        plain = [u for u in units if not isinstance(u, EitherOr)]
        return any(
            _can_pay_flat(plain + [unit for alt in combo for unit in alt], cost)
            for combo in product(*(c.alternatives for c in choices)))
    return _can_pay_flat(units, cost)


def _can_pay_converted(units, converts, cost, tapped):
    """can_pay with each Saruli (Convert) unused or tapping one of its fodder
    creatures: that creature's units leave, one unit of the Saruli's output
    joins. `tapped` holds the keys of the creatures tapped so far (a Saruli
    used, or one tapped as fodder): no other Saruli's fodder, and, a Saruli
    itself, no supply. Two fodder creatures that are no Saruli still to be
    decided and lose the same units are interchangeable (each is every other
    Saruli's fodder too), so one of them is tried.
    # ponytail: tries each kind of fodder per Saruli; a game holds one or two Sarulis."""
    if not converts:
        return can_pay(units, cost)
    c, rest = converts[0], converts[1:]
    if _can_pay_converted(units, rest, cost, tapped):
        return True
    if c.key in tapped:
        return False
    undecided = {other.key for other in rest}
    tried = set()
    for key, lost in c.fodder:
        if key in tapped:
            continue
        if key not in undecided:
            if lost in tried:
                continue
            tried.add(lost)
        after = list(units)
        for unit in lost:
            after.remove(unit)  # its own units are in the list: a missing one is a bug, not a no
        if _can_pay_converted(after + [c.output], rest, cost, tapped | {c.key, key}):
            return True
    return False


def _can_pay_filtered(units, filters, cost):
    """can_pay with the mana filters `filters` each used at most once, in any order of inputs.
    # ponytail: tries every input per filter; a game holds two or three filters at most."""
    if not filters:
        return can_pay(units, cost)
    f, rest = filters[0], filters[1:]
    if _can_pay_filtered(units, rest, cost):
        return True
    base = list(units)
    for unit in f.self_units:
        if unit not in base:
            return False  # an earlier filter's input was this one's own mana: it can't also tap to filter
        base.remove(unit)
    for unit in set(base):
        if isinstance(unit, EitherOr):  # one symbol of one way of tapping it pays the {1}; the rest stay
            leftovers = [list(alt[:i] + alt[i + 1:]) for alt in unit.alternatives for i in range(len(alt))]
        else:
            leftovers = [[]]
        for left in leftovers:
            after = list(base)
            after.remove(unit)
            if _can_pay_filtered(after + left + [f.output], rest, cost):
                return True
    return False


def _can_pay_flat(units, cost):
    need = {color: cost.get(color, 0) for color in POOL_COLORS if cost.get(color, 0) > 0}
    if len(units) < sum(need.values()) + cost.get("generic", 0):
        return False
    demanded = list(need)
    for size in range(1, len(demanded) + 1):
        for subset in combinations(demanded, size):
            wanted = frozenset(subset)
            if sum(need[c] for c in subset) > sum(1 for u in units if u & wanted):
                return False
    return True


PAYMENT_PENDING_KINDS = frozenset({"pay_cost", "pay_unless"})

# The steps of an in-flight cast that come BEFORE 601.2f (mana abilities
# activate at 601.2f, after modes/X/targets/cost are settled, immediately
# before paying at 601.2g). A mana ability is illegal while one of these is
# open, since real Magic gives no priority mid-cast (601.2) -- and it closes
# a stranding hole: a tap taken between announcing and paying could leave
# every remaining option unpayable and the mask empty.
_CASTING_STEP_PENDING_KINDS = frozenset({
    "choose_cast_mode", "choose_cast_x", "choose_delve_amount", "choose_cast_copy",
})


def mid_cast(state):
    """Is a cast in flight and not yet at 601.2f? No mana ability may be
    activated while this holds.

    Three sources: the kinds above only ever occur mid-cast; choose_graveyard_card
    doesn't (it's also a resolution-time choice, e.g. Relic of Progenitus, where
    mana abilities are legal), so delve's exile stamps `mid_cast` on its own
    pending instead (resolution.begin_exile_n_from_graveyard); and a spell begun
    with game.effects.stack.begin_cast, or an ability begun with begin_activation, is
    mid-cast through its target pick and its non-mana costs, everywhere but its own
    mana payment."""
    pending = state.pending_resolution
    if pending is None:
        return False
    if state.cast_in_flight is not None and pending["kind"] not in PAYMENT_PENDING_KINDS:
        return True
    return pending["kind"] in _CASTING_STEP_PENDING_KINDS or bool(pending.get("mid_cast"))


def payment_in_progress(state):
    """Is the active player being asked for mana right now (605.3a's last
    two cases)? Payment-time tapping is legal in EVERY phase, unlike
    speculative floating (restricted to the active player's own main
    phase -- see drl_env._actions_mana._mana_timing_legal).

    "pay_unless" (Ward, Spell Pierce) is a real payment window, not just a
    yes/no prompt -- the payer may tap for it. It carries no stranding risk
    (declining stays legal), so outstanding_cost deliberately does not
    report it."""
    pending = state.pending_resolution
    return pending is not None and pending["kind"] in PAYMENT_PENDING_KINDS


def outstanding_cost(state):
    """The cost an open payment still owes, or None if none is open. What
    every mid-payment legality gate checks against (the STRANDING
    INVARIANT).

    Only "pay_cost" -- mid_cast makes mana abilities illegal during the
    earlier casting-step choices (601.2f), so nothing can consume supply
    in that gap for this to defend."""
    pending = state.pending_resolution
    if pending is not None and pending["kind"] == "pay_cost":
        return pending["remaining"]
    return None


def _mana_tap_removes_self(state, permanent):
    """Would activating `permanent`'s own mana ability right now cause it to
    leave the battlefield -- for ANY reason (toughness reaching 0, an
    unconditional sacrifice cost, etc.), not just "is this tap lethal"?
    Reads a per-card registry predicate (registry.EFFECT_REGISTRY[effect_id]
    ["mana_tap_removes_self"]), the same declarative-per-card pattern
    mana_no_tap/mana_extra_available/on_tap already use, so a future card
    with a similarly self-removing mana ability declares its own version
    rather than this needing to special-case a card by name. False (no
    removal) for every card without the key -- today, every card except
    Wall of Roots (whose own -0/-1 counter can bring it to lethal toughness;
    see its registry entry). See units_after's own docstring for why this
    matters: a hypothetical tap that removes the source can ALSO devalue a
    different, still-untapped "count"-based source (Overgrown Battlement,
    Priest of Titania) whose own output depends on this permanent's
    continued presence -- a real production strand, 2026-08-25 (Lotleth
    Giant, Wall of Roots' 5th activation killing it mid-payment while
    Overgrown Battlement's still-uncounted 2nd Wall was still needed)."""
    spec = registry.EFFECT_REGISTRY.get(permanent.card_def.effect_id, {}).get("mana_tap_removes_self")
    return spec is not None and spec(state, permanent)


def units_after(state, tapped=(), spent=(), produced=(), own_ability_tap=None, withheld=()):
    """available_mana_units as it WOULD be after a hypothetical mana action:
    every permanent in `tapped` loses its still-available units (its Filter
    included), every color
    in `spent` loses one pool pip, and each entry in `produced` adds one
    unit that could be any of those colors.

    One helper for all three mid-payment actions (tap a source, a mana
    filter, Saruli's cost) -- only the bookkeeping differs:
      tap a source   tapped=[source], produced=[{s} for s in mana_output(...)],
                     own_ability_tap=source
      mana filter    tapped=[source], spent=[input], produced=[output_colors]
      Saruli's cost  tapped=[Saruli, the creature it taps], produced=[COLORS]

    A permanent the action taps is no Saruli's fodder afterward, and a Saruli
    it taps has no Convert unit (available_mana_units' `tapped`); a
    mana_no_tap source's own ability (Wall of Roots) doesn't tap it, so it
    stays fodder. Tapped other than by its own ability -- as Saruli's
    fodder -- such a source keeps its units: its mana ability doesn't need
    it untapped.

    withheld: permanents whose own mana must stay unused (a Lotus Petal
    kept as the sacrifice an open payment's non-mana cost needs,
    drl_env._actions_common.unusable_for_extra_cost). They lose their units
    like `tapped` ones, but stay untapped: still Saruli's fodder, losing
    nothing more.

    A tap can strand a payment: a source with a color CHOICE counts while
    untapped as one unit that could be ANY of its colors, and tapping
    collapses it to one concrete color (Jagged Barrens counted toward {R},
    then tapped for {B}, leaving {R} owed with no red source left).

    own_ability_tap: pass the permanent ONLY when this hypothetical action
    is that permanent's OWN mana ability actually being activated (i.e. the
    caller will go on to call activate_mana_source, which is what actually
    runs a card's on_tap side effect) -- never for the other two shapes
    above (a mana filter's execute sets p.tapped directly and a Saruli-cost
    tap calls tap_for_cost, neither ever runs on_tap, so a permanent merely
    APPEARING in `tapped` there must never be treated as possibly dying: a
    nearly-dead Wall of Roots being tapped as Saruli's unrelated cost does
    NOT accumulate a -0/-1 counter and must not be excluded here). When
    _mana_tap_removes_self(state, own_ability_tap) is true, the baseline
    snapshot is computed with that permanent already excluded from the
    battlefield (via available_mana_units' own exclude param) instead of
    merely patched out afterward -- so any OTHER still-untapped "count"-
    based source's own value is correctly recomputed as if it were already
    gone, not left at its stale pre-tap value.

    Removal is by VALUE, so an entry from the pool and one from a same-color
    source are interchangeable. Pure (no mutation)."""
    # D-100 (open, tests/oracle/REPORT.md): a source its own ability kills is judged gone at once, though state-based
    # actions wait until the payment is over (704.3) and the engine leaves it on the battlefield until then.
    dying = own_ability_tap is not None and _mana_tap_removes_self(state, own_ability_tap)
    excl = {own_ability_tap} if dying else ()

    def no_tap(p):
        return registry.EFFECT_REGISTRY.get(p.card_def.effect_id, {}).get("mana_no_tap", False)

    now_tapped = [p for p in tapped if not (p is own_ability_tap and no_tap(p))]
    units = list(available_mana_units(state, exclude=excl, tapped=now_tapped, withheld=withheld))
    for permanent in [*tapped, *withheld]:
        f = filter_unit(state, permanent, exclude=excl)
        if f is not None and f in units:
            units.remove(f)  # tapped (or used): its filter is gone too
        if dying and permanent is own_ability_tap:
            continue  # already excluded from the baseline above -- don't double-subtract
        if permanent is not own_ability_tap and permanent not in withheld and no_tap(permanent):
            continue  # tapped as a cost (Saruli's fodder): its no-{T} mana ability is still there
        for unit in source_mana_units(state, permanent, exclude=excl):
            units.remove(unit)
    for color in spent:
        units.remove(frozenset({color}))
    units.extend(frozenset(colors) for colors in produced)
    return units


def payment_survives(state, units):
    """Could an in-flight payment still be finished from `units`? True when
    no payment is in flight, so callers can ask unconditionally.

    Second half of the STRANDING INVARIANT: every action while a payment is
    open is gated on this. Pure (no mutation)."""
    owed = outstanding_cost(state)
    return owed is None or can_pay(units, owed)


def plan_payment(state, cost):
    """The one affordability gate every cast/activate legality check calls:
    could `cost` be paid right now from the pool plus whatever is still
    tappable (available_mana_units + can_pay)? Returns a truthy sentinel
    when payable, else None.

    Legality only -- decides WHETHER a cost can be paid, never HOW. Which
    sources to tap, in what order, and which color each flexible one makes
    stay entirely the agent's own actions during the payment. Pure (no
    mutation)."""
    return True if can_pay(available_mana_units(state), cost) else None
