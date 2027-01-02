"""Shared infrastructure for the drl_env action-table modules: the
no-pending-resolution gate sentinel (used by _actions_cast,
_actions_cast_altzone, _actions_combat, _actions_resolution) and
_hand_count_available, shared by _actions_cast and _actions_cast_altzone.
Lives here rather than in either of them to avoid a cast <-> cast_altzone
import cycle. Also the checks a spell's or ability's non-mana COST precondition (its registry `cost_legal`) puts on its
mana payment; game.effects.stack.begin_cast / begin_activation stamp it on the open payment as pending["extra_legal"]."""
import itertools

import game

_GATE_NO_PENDING = object()  # marks a legal() closure gated on state.pending_resolution is None


def _hand_count_available(state, name):
    """Count of `name` currently in state.hand. A cast spell leaves hand
    immediately (push_to_stack removes it), so this doubles as the
    re-cast guard."""
    return sum(1 for c in state.hand if c.name == name)


# Permanent flags that log what was last recorded, not game state (copy_signature): the replay log's stats
# (state_based._log_stat_changes) and the game record's board snapshot (game.record.remember_entry).
_BOOKKEEPING_FLAGS = ("_logged_pt", "_record_snapshot")


def _flag_signature(value):
    if isinstance(value, (str, int, float, bool, type(None))):
        return value
    if isinstance(value, (set, frozenset)):
        return ("set", tuple(sorted(repr(v) for v in value)))
    return ("obj", id(value))


def copy_signature(state, permanent):
    """Everything that can make two same-named permanents NOT interchangeable for an action: their own runtime state
    (tapped, summoning sickness, counters, damage, type override, flags), the Auras attached to them -- on EITHER
    battlefield, since an Aura may enchant the other player's permanent -- what targets them (on the stack, or being
    paid for) and their part in combat. Two copies with equal signatures are the same
    choice (rules 602.2/605.3: the player chooses which permanent to tap or activate, so when the choice cannot matter
    it is not asked). Logging bookkeeping is not runtime state and is left out (_BOOKKEEPING_FLAGS): the replay log's
    last-logged stats and the game record's last snapshot, so turning the record on never changes a choice."""
    auras = tuple(sorted(
        (a.card_def.name, tuple(sorted((k, _flag_signature(v)) for k, v in a.flags.items()
                                       if k != "enchanting" and k not in _BOOKKEEPING_FLAGS)))
        for pl in state.players for a in pl.battlefield if a.flags.get("enchanting") is permanent))
    declared = [e["targets"] for e in state.stack] + [(state.cast_in_flight or {}).get("targets", ())]
    targeted_by = tuple(i for i, targets in enumerate(declared) if any(t[1] is permanent for t in targets))
    combat = tuple((permanent in pl.attackers, tuple(id(b) for b in pl.blocked_by.get(permanent, ())),
                    tuple(id(a) for a, blockers in pl.blocked_by.items() if permanent in blockers))
                   for pl in state.players)
    return (
        permanent.card_def.name, permanent.tapped, permanent.summoning_sick, permanent.damage_marked,
        tuple(sorted(permanent.counters.items())), permanent.type_override,
        tuple(sorted((k, _flag_signature(v)) for k, v in permanent.flags.items() if k not in _BOOKKEEPING_FLAGS)),
        permanent.temp_power, permanent.temp_toughness, tuple(sorted(permanent.temp_keywords)), auras,
        targeted_by, combat,
    )


def distinct_copies(state, permanents):
    """One representative per class of interchangeable permanents (see copy_signature), in the given order."""
    seen, out = set(), []
    for p in permanents:
        sig = copy_signature(state, p)
        if sig not in seen:
            seen.add(sig)
            out.append(p)
    return out


def taps_away(state, permanent):
    """Does activating `permanent`'s own mana ability remove it from the battlefield? (game.mana's registry predicate:
    Lotus Petal / Treasure / an Eldrazi Spawn sacrifice themselves; a Wall of Roots its own counter kills stays until the
    payment is over, D-100.)"""
    return game.mana._mana_tap_removes_self(state, permanent)


def cast_cost_legal(name, key="cast"):
    """The precondition of the non-mana COST of casting `name` (its registry spec's `cost_legal`; key="flashback" for the
    flashback form), or None: the part of castability a mana source may not break while being tapped (a Lotus Petal that
    is the only sacrifice fodder). Never a target gate (D-48): the target is locked before the payment and may be
    paid with, the spell then failing on resolution (601.2g-h, 608.2b). Looked up at cast time, not captured by the
    row's closures, so the action table's row structure is unchanged."""
    spec = game.EFFECT_REGISTRY.get(game.CARD_DEFS[name].effect_id, {}).get(key) or {}
    return spec.get("cost_legal")


def extra_cost_holds_without(state, extra_legal, gone):
    """Would `extra_legal(state)` still hold with the permanents `gone` off the battlefield? Pure (they are put back)."""
    battlefield = state.battlefield
    lifted = [(battlefield.index(p), p) for p in gone]
    for _at, p in lifted:
        battlefield.remove(p)
    try:
        return bool(extra_legal(state))
    finally:
        for at, p in sorted(lifted, key=lambda t: t[0]):
            battlefield.insert(at, p)


def unusable_for_extra_cost(state, extra_legal, gone=()):
    """The mana sources that cannot ALL be tapped for mana without breaking `extra_legal`: a source that is sacrificed by
    being tapped (Lotus Petal, Treasure: taps_away) may be the only fodder for Reckoner's Bargain.
    Returns every way to choose which of the other such sources to leave alone, as lists of permanents that must NOT be
    tapped -- one list per set `T` of them that may be consumed while `extra_legal` still holds with `gone` + T off the
    battlefield. [[]] (no restriction) when there is no precondition or no such source. `gone`: sources the caller is
    consuming right now.
    # ponytail: subsets of removable sources, capped at 8 sources; a game never holds more than a few Petals/Treasures."""
    if extra_legal is None:
        return [[]]
    removable = [p for p in state.battlefield
                 if p not in gone and game.tappable_for_mana(state, p) and taps_away(state, p)]
    if not removable and not gone:
        return [[]]
    removable = removable[:8]
    out = []
    for k in range(len(removable), -1, -1):
        for consumed in itertools.combinations(removable, k):
            if extra_cost_holds_without(state, extra_legal, list(gone) + list(consumed)):
                out.append([p for p in removable if p not in consumed])
    return out


def payable_keeping_extra_cost(state, cost, extra_legal):
    """Announcement-time affordability of `cost` that also leaves a spell's non-mana cost payable: plan_payment, but the
    sources that cannot all be tapped (unusable_for_extra_cost) are held back. Same answer as plan_payment when there is
    no precondition or no self-removing source. Returns True / False."""
    for held_back in unusable_for_extra_cost(state, extra_legal):
        if not held_back:
            if game.plan_payment(state, cost) is not None:
                return True
        elif game.can_pay(game.units_after(state, withheld=held_back), cost):
            return True
    return False


__all__ = [
    '_GATE_NO_PENDING',
    'cast_cost_legal',
    'taps_away',
    'extra_cost_holds_without',
    'payable_keeping_extra_cost',
    'unusable_for_extra_cost',
    '_hand_count_available',
    'copy_signature',
    'distinct_copies',
]
