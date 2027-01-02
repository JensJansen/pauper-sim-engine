"""The public game record: every event a player could know of, in order (pauper_sim docs/PLAN.md section 4, the
memory record). Its consumer is pauper_sim's tokenizer, src/rl/model/record_tokens.py, which reads its vocabularies
from KINDS, REASONS and CHOICES below, so those list every value the engine emits.

GameState.record_event is the only writer: it appends nothing while state.record_log is None (the default) and
otherwise hands each event to `append` below, which stores it as plain data with everything it involved, omniscient.
`seat_view(event, seat)` is the one rule of what a player sees of it. Who sees what is game behaviour; the owner
settled it on 2026-12-24:

- A card's name shows to a player when the card moves to or from a public zone (the battlefield, a graveyard, exile,
  the stack, or nowhere: a token made, or one that ceases to exist), when it is revealed, and always to its owner.
  Every hidden move in this card pool -- a draw, a mulligan, cards put back into a library -- is one its owner sees.
- A look shows its cards to the looker only.
- Everything else is public: counts, zones, library positions, owners, reasons, and every other kind of event.

A search shows only the card found, never the library looked through (owner, 2026-12-24). Every target is recorded
as it is chosen, in its cast or ability event, a forced "target opponent" included (owner, 2026-12-25). Cards put
into a library in a random order (cascade) are recorded in name order, so the record never shows an order no player
knows.

Payments fold into what they pay for (owner, 2026-12-25). A cast or ability event's paid_with lists exactly what paid
for it, from the moment its casting or activation began (begin_cast, begin_activation, or the payment drl_env opens
without them) to its push_to_stack: every permanent whose mana ability made mana the payment spent, whether that
tapped it, sacrificed it or neither (Wall of Roots' counter, Barrels of Blasting Jelly's filter), with what that
ability's own cost tapped or sacrificed (Saruli Caretaker's creature, a Chromatic Star) and what made the mana a
filter turned into the mana spent; and every permanent that paid a cost of its own: a {T}, a sacrifice, a return or an
exile (Quirion Ranger's Forest, Relic of Progenitus), a tap another's cost made (Pinnacle Kill-Ship's Station). Each
is (name, slot, owner) as it was then; the list is sorted (a set). Mana is fungible, so the mana spent is taken to be
the earliest of its color that the payment's mana abilities made and had not spent (game.record.spend); mana floated
before the payment began may pay too, but is never in a paid_with. A mana ability the payment spent none of (its mana
floats, D-75) is a mana event, as outside a payment. What a paid_with lists gets no mana or tap event of its own, but
a permanent that left keeps its move and one another's cost tapped its tap, reason cost; Wall of Roots' counter shows
in its next stats event. A paid_with doesn't say which mana a source made. Everything recorded while a payment is open
is stored as it closes, in order, just before the event it paid for. A payment asked for while something resolves
(pay_unless: Spell Pierce, Ward, Nihil Spellbomb, Chain Lightning) is a "pay" choice: value True with paid_with
likewise, or False with paid_with empty, after the mana abilities activated while it was asked, which are recorded in
order as they would be outside a payment. A Plot's payment folds into its move. Outside a payment a mana ability is a
mana event (D-75: floating mana), an effect's tap or untap a tap event; an attack's tap is its attack event's, the
untap step's is the turn's (all that player's permanents but one whose last stats event has skip_untap), and a
permanent that enters tapped says so in its move.

Event fields, by kind (every event also has kind, turn, phase and tp, the turn player's index):
  move      card (name), owner, slot (a battlefield permanent's copy number, else None), from_zone, to_zone (library,
            hand, battlefield, graveyard, exile, stack, or None), from_pos, to_pos (a library index from the top,
            before the move and after it; "bottom"; or None), reveal, reason, tapped (a battlefield entry: whether it
            entered tapped); a Plot's (reason plot) also paid_with.
  cast      card, spell (the spell's name when it is not the card's: an Omen, a Prototype; else None), controller,
            from_zone (where it was cast from; None for a copy), targets, copy, paid_with ([] for a copy).
  ability   card (its source's name), slot (its source's, when that is a permanent; else None: an Undercity room, a
            "when you cast" or madness trigger, an initiative or venture trigger, a graveyard ability or cycling),
            controller, targets, triggered, paid_with ([] for a triggered one).
  resolve   card, controller, spell.          countered  card, controller, slot
            (which of its like: as a stack target's).
  fizzle    card, controller: what began resolving did nothing, every one of its targets gone (608.2b); a spell's
            card then goes to its graveyard, reason fizzle.
  look      owner, looker, cards (the top of owner's library, top first).
  reveal    owner, cards, zone (hand or library; a library reveal is its top, top first), reason.
  shuffle   owner.
  choice    player, what (CHOICES), value: mulligan (the count taken), color, card_type, mode (a modal spell's mode,
            kicker and bestow included), x, pay (True or False; with paid_with), and each "may" decision made as
            something resolves (True when the player did it). A target is never a choice event: a recorded target
            is in its cast or ability event's targets.
  life      player, amount (signed), total (after), reason (damage, loss, gain, or a cost's: REASONS).
  damage    source (a permanent, or the name of the spell or ability source dealing it), target (a permanent),
            amount: non-combat damage to a permanent; damage to a player is its life event.
  attack    attacker, tapped (False for vigilance).
  block     blocker, attacker; blocker None: the engine dropped a lone block on a menace attacker (D-76).
  combat_damage  source, target (a permanent, or ("player", idx)), amount. Never 0 damage: a 0-power source deals none.
  mana      source, produced, tapped (whether the source tapped).          tap  perm, tapped, reason.
  stats     perm, face, creature, power, toughness, keywords, counters, attached, goaded, skip_untap: a permanent's
            board state after it changed (one diff over both battlefields at each state-based check). Printed
            defender, indestructible, changeling and devoid are card properties, not listed in its keywords: no pool
            card grants one during play, so the card's name and static features carry them.
  initiative player.   room  player, room.   dungeon  player.   turn  player.   pass  player.   phase  (phase only).
A permanent anywhere in a field is (name, slot, owner), its name the one it entered with (a transformed DFC keeps its
front face's; a stats event's face is the one it shows); a target is ("player", idx), ("perm", name, slot, owner),
("card", name, owner, zone) or ("stack", name, controller, slot), slot counting that player's spells and abilities
of that name on the stack from the bottom (1 but for a second one alike).

KINDS is every kind, in a fixed order; REASONS every reason a move, reveal, tap or life event can carry, None
included; CHOICES every choice event's what."""

from . import registry
from .cards import CardType
from .effects import stats
from .mana import PAYMENT_PENDING_KINDS
from .state import CardInstance, Permanent, PlayerState

PUBLIC_ZONES = frozenset({"battlefield", "graveyard", "exile", "stack", None})

KINDS = (
    "move", "cast", "ability", "resolve", "countered", "fizzle", "look", "reveal", "shuffle", "choice", "life",
    "damage", "attack", "block", "combat_damage", "mana", "tap", "stats", "initiative", "room", "dungeon", "turn",
    "pass", "phase",
)

# Every reason a move, reveal, tap or life event can carry. None is a battlefield entry's, the only move without a
# reason: its from_zone says how it entered (hand: a land played; stack: a permanent spell resolving; None: a token
# made; a library, graveyard or exile: put there by an effect, or a land played from exile). A tap's and a life
# event's reasons are the engine's own (the event_log's), so some name a card, but for a tap another permanent's
# cost makes (Saruli Caretaker's creature, Pinnacle Kill-Ship's Station): the record's "cost", stored inside a
# payment too. A {T} cost's own tap (tap_for_cost's "activate") folds into its paid_with: every activation here is
# inside a payment (begin_activation), so "activate" would show only for a tap_for_cost made outside one.
REASONS = frozenset({
    None,
    # move
    "bounce", "cascade", "cost", "countered", "destroy", "discard", "draw", "effect", "exile", "explore", "fizzle",
    "flashback", "impulse", "madness", "mill", "mulligan", "omen", "plot", "ponder", "put_on_top", "resolve",
    "return", "reveal", "sacrifice", "sba", "scry", "search", "shuffle", "surveil", "tuck",
    # reveal: cost, effect, explore (above). tap: cost (above),
    "activate", "quirion_ranger", "sewer_cam", "sleep_of_the_dead",
    # life: damage, a loss (Vampire's Kiss, Alms of the Vein: "loses N life"; the event_log says "damage"), a gain,
    # or a cost:
    "damage", "deep_analysis_flashback", "gain", "loss", "snuff_out_alt", "undercity_trap",
})

# Every choice event's `what`. mulligan, color, card_type, mode, x and pay are described at the module docstring;
# the rest are the public "may" decisions made as something resolves (owner, 2026-12-25), value True when the player
# did it: copy (Chain Lightning's copy), cast (cascade's hit, a madness card), tap_or_untap (Sewer-veillance Cam),
# reveal (Delver of Secrets, Ancient Stirrings, Lead the Stampede: whether any card was revealed), discard (Abandon
# Attachments, Melded Moxite), discard_or_sacrifice (Highway Robbery), search (Gatecreeper Vine, Cleansing
# Wildfire), exile (Masked Vandal), put_in_hand (Malevolent Rumble) and shuffle (Ponder). A "may" the engine does
# not ask, having nothing it could act on (an empty hand to discard from, no creature card to exile), records none;
# one it asks with only the decline legal (Ancient Stirrings with no colorless card) records False.
CHOICES = frozenset({
    "mulligan", "color", "card_type", "mode", "x", "pay",
    "copy", "cast", "tap_or_untap", "reveal", "discard", "discard_or_sacrifice", "search", "exile", "put_in_hand",
    "shuffle",
})


def append(state, kind, fields):
    """Store one event (GameState.record_event's body). "stats" diffs the board instead of taking fields. A "move"
    with `cards` stores one move per card, all moved at once: a library position given (from_pos before the move,
    to_pos after it) is the first card's, the next card's one below it. "top" spells position 0 (card code passes
    no int literals: rl/model/card_behavior.py). random_order=True (cascade's bottom) stores the cards in name
    order: their real order is random, known to no player.

    Inside a payment (_paying) a "mana" event, a "tap" that taps, and a permanent's move as a cost (_cost_move) fold
    into it (_fold, state.record_payment), and from its first fold until it closes every event is held (_store); the
    event it pays for takes what paid as its paid_with (_take), the held events stored first, in order, but for a
    spent mana event and a {T} cost's tap (both in the paid_with). A declined pay_unless stores every one (_decline).
    The module docstring's Payments.

    An "ability" given `source`, the permanent whose ability it is, records that permanent's name and slot. A
    "reveal" given `without` leaves one copy of that card out of its cards: Land Grant reveals its hand as it is
    cast, the card itself already on the stack (601.2a), though its cast event comes after the reveal (601.2h-i)."""
    if kind == "stats":
        _append_stat_changes(state)
        return
    if kind in ("damage", "combat_damage") and fields["amount"] <= 0:
        return  # a source dealing 0 damage deals none (a 0-power blocker)
    if _paying(state) and (kind == "mana" or (kind == "tap" and fields["tapped"])
                           or (kind == "move" and _cost_move(fields))):
        _fold(state, kind, fields)
        return
    if kind == "ability":
        source = fields.pop("source", None)
        fields["slot"] = None
        if source is not None:
            fields["card"], fields["slot"], _owner = _perm_ref(state, source)
    if kind in ("cast", "ability"):
        fields["paid_with"] = [] if fields.get("copy") or fields.get("triggered") else _take(state)
    elif kind == "choice" and fields.get("what") == "pay":
        fields["paid_with"] = _take(state) if fields["value"] else _decline(state)
    elif kind == "move" and fields.get("reason") == "plot":
        fields["paid_with"] = _take(state)
    if kind == "move":
        for key in ("from_pos", "to_pos"):
            if fields.get(key) == "top":
                fields[key] = 0
    if kind == "move" and "cards" in fields:
        cards = fields.pop("cards")
        if fields.pop("random_order", False):
            cards = sorted(cards, key=lambda c: c if isinstance(c, str) else c.name)
        start = {key: fields.pop(key, None) for key in ("from_pos", "to_pos")}
        for i, card in enumerate(cards):
            pos = {key: p + i if isinstance(p, int) and not isinstance(p, bool) else p for key, p in start.items()}
            _store(state, kind, {**fields, **pos, "card": card})
        return
    if kind == "reveal" and "without" in fields:
        cards = list(fields["cards"])
        cards.remove(fields.pop("without"))
        fields["cards"] = cards
    entering = fields.get("perm") if kind == "move" and fields.get("to_zone") == "battlefield" else None
    _store(state, kind, fields)
    if entering is not None:
        remember_entry(state, entering)


def _paying(state):
    """Is a payment open? A cast or activation is, from begin_cast or begin_activation to the push_to_stack that
    completes it (state.cast_in_flight), and so is every pay_cost or pay_unless pending: a cast or ability paid
    without begin_cast (drl_env's X, modal, delve, impulse, cycling and graveyard-ability paths), a Plot, and a
    payment asked for while something resolves. Inside one only a cost taps or sacrifices a permanent: no effect runs
    while a spell or ability is being cast or activated (601.2), nor while a player is asked for mana."""
    pending = state.pending_resolution
    return state.cast_in_flight is not None or (pending is not None and pending["kind"] in PAYMENT_PENDING_KINDS)


def _cost_move(fields):
    """A permanent leaving the battlefield as a cost: sacrificed (by a cost, or by its own mana ability), or returned or
    exiled by one (Quirion Ranger's Forest, Relic of Progenitus). A card moved from a graveyard as a cost (escape,
    delve, Bramble Wurm) is no permanent: a plain move."""
    reason = fields.get("reason")
    return reason == "sacrifice" or (reason == "cost" and fields.get("from_zone") == "battlefield")


def _fold(state, kind, fields):
    """Fold one event into the open payment, opening it (state.record_payment) on its first, and hold it (_store).

    A mana event's units are the mana it made, each spent toward the cost, into a filter or not at all (spend). Its
    permanents are its source and a cost permanent folded just before it, which its own ability's cost tapped or
    sacrificed (the creature Saruli Caretaker taps, a Chromatic Star), or just after it with its source's ref (a
    Treasure, a Lotus Petal, an Eldrazi Spawn sacrificing itself). Every other permanent folded paid a cost of what
    the payment is for, made after its mana (601.2h; game.effects.stack.begin_cast): an ability's own {T}, a
    sacrifice, a return or exile, another permanent's tap."""
    payment = state.record_payment
    if payment is None:
        payment = state.record_payment = {"held": [], "mana": [], "paid": set(), "loose": [], "last": None,
                                          "fed": None}
    event = _event(state, kind, fields)
    if kind == "mana":
        entry = {"refs": {event["source"], *payment["loose"]}, "units": [[s, None] for s in event["produced"]],
                 "fed": payment["fed"]}
        payment["mana"].append(entry)
        payment["held"].append((event, entry))
        payment["loose"], payment["last"], payment["fed"] = [], entry, None
        return
    ref = event["perm"] if kind == "tap" else (event["card"], event["slot"], event["owner"])
    last, payment["last"] = payment["last"], None
    if kind == "tap" and event["reason"] != "cost":  # an ability's own {T}: only in the paid_with
        payment["paid"].add(ref)
        payment["held"].append((event, "paid"))
        return
    payment["held"].append((event, None))
    if kind == "move" and last is not None and ref in last["refs"]:
        return  # a mana ability sacrificing its own source, once its mana is made
    payment["paid"].update(payment["loose"])
    payment["loose"] = []
    if kind == "tap" or event["reason"] == "sacrifice":
        payment["loose"] = [ref]  # a mana ability's cost, if its mana event comes next; else paid
    else:
        payment["paid"].add(ref)


def spend(state, color, filtered=False):
    """GameState.record_spend's body: one floating pip of `color` was spent while a payment is open, toward its cost,
    or (filtered) into a mana filter, whose mana event comes next. Mana is fungible, so by convention the one spent is
    the earliest unspent unit of that color the payment's own mana abilities made; mana floated before the payment
    opened may pay too, but is never in a paid_with."""
    payment = state.record_payment
    if payment is None:
        return
    payment["paid"].update(payment["loose"])
    payment["loose"], payment["last"] = [], None
    unit = next((u for entry in payment["mana"] for u in entry["units"] if u[0] == color and u[1] is None), None)
    if unit is not None:
        unit[1] = "filtered" if filtered else "spent"
    if filtered:
        payment["fed"] = unit


def _take(state):
    """Close the open payment: the permanents that paid, sorted. A mana event paid when the cost spent a unit it made,
    or spent the mana of a filter it fed (a filter's mana event comes after its input's, so one pass from the last
    settles both). Every held event is stored now, in order, but for what the paid_with holds: a mana event that paid,
    an ability's own {T}."""
    payment, state.record_payment = state.record_payment, None
    if payment is None:
        return []
    paid = payment["paid"] | set(payment["loose"])
    for entry in reversed(payment["mana"]):
        entry["paid"] = any(unit[1] == "spent" for unit in entry["units"])
        if entry["paid"]:
            paid |= entry["refs"]
            if entry["fed"] is not None:
                entry["fed"][1] = "spent"
    state.record_log.extend(event for event, role in payment["held"]
                            if role is None or (role != "paid" and not role["paid"]))
    return sorted(paid)


def _decline(state):
    """Close a declined pay_unless: nothing paid, so an empty paid_with, and every held event is stored, in order (the
    mana its window's abilities made floats, D-75)."""
    payment, state.record_payment = state.record_payment, None
    if payment is not None:
        state.record_log.extend(event for event, _role in payment["held"])
    return []


def close_unpaid(state):
    """game.turn's backstop, as a priority round begins: a payment still open (never observed: a cast or activation
    that never reached its push_to_stack) closes as a declined one does, so no event it held is lost and none folds
    into a later payment."""
    _decline(state)


def _event(state, kind, fields):
    """One event as stored: the envelope, then every field as plain data."""
    event = {
        "kind": kind,
        "turn": state.turn_number,
        "phase": state.phase.value if state.phase is not None else None,
        "tp": state.turn_player_idx,
    }
    if kind == "move":
        fields = _move_fields(state, fields)
    for key, value in fields.items():
        event[key] = _plain(state, key, value)
    return event


def _store(state, kind, fields):
    """Append one event, or hold it while a payment is open: _take or _decline stores it, in order, as that closes."""
    event = _event(state, kind, fields)
    if state.record_payment is not None:
        state.record_payment["held"].append((event, None))
    else:
        state.record_log.append(event)


def _move_fields(state, fields):
    """A move given `perm` (a battlefield permanent, entering or leaving) becomes its card name, slot and owner: the
    face it leaves as (a transformed DFC leaves as its front face, 712.6a), its owner by battlefield membership, or,
    once it has left, the owner leave_battlefield recorded. A token moved anywhere but the battlefield ceases to exist
    (111.7), so its move goes nowhere (to_zone None), whatever zone the caller named."""
    perm = fields.pop("perm", None)
    out = {"card": None, "owner": None, "slot": None, "from_zone": None, "to_zone": None, "from_pos": None,
           "to_pos": None, "reveal": False, "reason": None, "tapped": None}
    if perm is not None:
        out["card"], out["slot"], out["owner"] = _perm_ref(state, perm)
    out.update(fields)
    if out["owner"] is None:
        raise ValueError(f"record: a move with no owner: {fields!r}")
    name = _plain(state, "card", out["card"])
    if out["to_zone"] not in (None, "battlefield") and name is not None and name not in registry.CARD_DEFS:
        out["to_zone"] = None  # a token (never in the card registry)
    return out


def _perm_owner(state, perm):
    for idx, player in enumerate(state.players):
        if any(p is perm for p in player.battlefield):
            return idx
    return perm.flags.get("owner_idx")


def _perm_ref(state, perm):
    return (perm.flags.get("front_card_def", perm.card_def).name, perm.slot, _perm_owner(state, perm))


def _plain(state, key, value):
    """Plain data for one field: a permanent becomes (name, slot, owner), a card its name, a player its index, a stack
    entry (name, controller), a targets tuple the target shapes above."""
    if key == "targets":
        return [_target(state, t) for t in value]
    if key == "paid_with":
        return value  # already (name, slot, owner) refs (_take)
    if key == "slot" and isinstance(value, dict):
        return _stack_slot(state, value)
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if key == "target" and isinstance(value, PlayerState):
        return ("player", state.players.index(value))  # a combat_damage event's defending player
    if isinstance(value, Permanent):
        return _perm_ref(state, value)
    if isinstance(value, CardInstance):
        return value.card_def.name
    if isinstance(value, PlayerState):
        return state.players.index(value)
    if isinstance(value, dict) and "card_def" in value and "controller" in value:
        return (value["card_def"].name, value["controller"])
    if isinstance(value, dict):
        return {k: _plain(state, key, v) for k, v in value.items()}  # a stats event's counters
    if isinstance(value, (list, tuple)):
        return [_plain(state, key, v) for v in value]
    name = getattr(value, "name", None)
    if isinstance(name, str):
        return name  # a CardDef
    raise TypeError(f"record: field {key!r} holds {value!r}, which has no plain form")


def _target(state, target):
    kind, obj = target[0], target[1]
    if kind == "player":
        return ("player", obj)
    if kind == "creature":  # any captured permanent (capture_any_target's shape, whatever its type)
        return ("perm",) + _perm_ref(state, obj)
    if kind == "graveyard_card":
        owner = next((i for i, pl in enumerate(state.players) if any(c is obj for c in pl.graveyard)), None)
        return ("card", obj.card_def.name, owner, "graveyard")
    if kind == "stack_entry":
        return ("stack", obj["card_def"].name, obj["controller"], _stack_slot(state, obj))
    raise ValueError(f"record: unknown target shape {target!r}")


def _stack_slot(state, entry):
    """Which of its controller's spells and abilities of its name on the stack `entry` is, 1 the lowest."""
    alike = [e for e in state.stack
             if e["card_def"].name == entry["card_def"].name and e["controller"] == entry["controller"]]
    return next(i for i, e in enumerate(alike, 1) if e is entry)


def _snapshot(state, perm, by_target):
    """What the board shows of `perm`, past its name and tapped state (both recorded where they change). An Aura's
    registry keywords are the ones it grants what it enchants (Rancor's trample, a bestowed Nyxborn Hydra's reach and
    trample), not its own, so its keywords leave them out."""
    auras = by_target.get(id(perm), ())
    creature = perm.card_type == CardType.CREATURE
    host = perm.flags.get("enchanting")
    keywords = stats.creature_keywords(state, perm, enchanting_auras=auras)
    if host is not None:
        keywords -= set(registry.EFFECT_REGISTRY.get(perm.card_def.effect_id, {}).get("keywords", ()))
    return (
        perm.card_def.name,
        creature,
        stats.permanent_power(state, perm, enchanting_auras=auras) if creature else None,
        stats.permanent_toughness(state, perm, enchanting_auras=auras) if creature else None,
        tuple(sorted(keywords)),
        tuple(sorted(perm.counters.items())),
        _perm_ref(state, host) if host is not None else None,
        perm.flags.get("goaded_by"),
        bool(perm.flags.get("skip_next_untap")),
    )


def remember_entry(state, perm):
    """A permanent just entered: its board state is its card's, so the next diff reports only what changed after."""
    perm.flags["_record_snapshot"] = _snapshot(state, perm, stats.enchanting_by_target(state))


def _append_stat_changes(state):
    by_target = stats.enchanting_by_target(state)
    for player in state.players:
        for perm in player.battlefield:
            snap = _snapshot(state, perm, by_target)
            if perm.flags.get("_record_snapshot") == snap:
                continue
            perm.flags["_record_snapshot"] = snap
            face, creature, power, toughness, keywords, counters, _attached, goaded, skip_untap = snap
            _store(state, "stats", {
                "perm": perm, "face": face, "creature": creature, "power": power,
                "toughness": toughness, "keywords": list(keywords), "counters": dict(counters),
                "attached": perm.flags.get("enchanting"), "goaded": goaded, "skip_untap": skip_untap,
            })


def seat_view(event, seat):
    """What player `seat` sees of `event` (see the module docstring): the event itself, or a copy with the names it
    may not see replaced by None."""
    kind = event["kind"]
    if kind == "move":
        if (event["from_zone"] in PUBLIC_ZONES or event["to_zone"] in PUBLIC_ZONES or event["reveal"]
                or event["owner"] == seat):
            return event
        return {**event, "card": None}
    if kind == "look" and event["looker"] != seat:
        return {**event, "cards": [None] * len(event["cards"])}
    return event
