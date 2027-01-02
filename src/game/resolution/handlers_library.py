"""Library/graveyard/hand manipulation: search/fetch, graveyard-card choices
(single and up-to-N), explore, exile-N-from-graveyard (Delve), tuck-to-
library, scry/surveil, put-N-on-top, ponder, discard (including Madness
routing), the combined discard-or-sacrifice cost, and sacrifice. Each "may"
decision made here as something resolves (an optional search, discard or
graveyard pick, Highway Robbery's discard-or-sacrifice, Ponder's shuffle) is a
choice event in the public game record (game.record.CHOICES), True when taken."""

from .. import registry
from ..cards import CardType
from ._core import begin_resolution, complete_resolution, run_decision_callback
from ..effects.shared import SEARCH_DECLINED, shuffle_library
from .handlers_targeting import begin_choose_permanent


def begin_search_fetch(state, predicate, on_complete, optional=False):
    """The model picks ONE library card by name, among distinct names
    matching `predicate`, to fetch -- one action per matching name, not a
    full reveal -- or finds nothing (execute_search_fetch_find_nothing):
    a search for a card of a stated quality may fail to find one even if
    one is there (701.23b). on_complete(state, chosen_name), None when
    nothing was found. A mandatory search with nothing to find completes
    at once with None.

    optional=True ("you may search": Gatecreeper Vine, Cleansing Wildfire)
    adds a decline (execute_search_fetch_decline), even with nothing to
    find: the player doesn't search, so doesn't shuffle, and on_complete
    gets SEARCH_DECLINED."""
    begin_resolution(state, "search_fetch", on_complete, predicate=predicate, optional=optional)
    if not optional and not search_fetch_options(state):
        complete_resolution(state, None)


def search_fetch_options(state):
    predicate = state.pending_resolution["predicate"]
    return sorted({c.name for c in state.library if predicate(c)})


def execute_search_fetch_option(state, name):
    if state.pending_resolution["optional"]:
        state.record_event("choice", player=state.active_idx, what="search", value=True)
    complete_resolution(state, name)


def execute_search_fetch_find_nothing(state):
    """Search and find nothing (701.23b): the search happened, so the effect still shuffles."""
    if state.pending_resolution["optional"]:
        state.record_event("choice", player=state.active_idx, what="search", value=True)
    complete_resolution(state, None)


def execute_search_fetch_decline(state):
    """Don't search at all (an optional search only): no shuffle either."""
    state.record_event("choice", player=state.active_idx, what="search", value=False)
    complete_resolution(state, SEARCH_DECLINED)


def begin_choose_graveyard_card(state, predicate, on_complete, graveyard=None, optional=False, may=None):
    """Pick ONE card from a graveyard, among those matching predicate --
    used by Dread Return's reanimation target and Relic of Progenitus'
    repeatable exile ability alike. The pick is BY OBJECT IDENTITY:
    on_complete receives the exact chosen object (a CardInstance for a real
    graveyard; a CardDef for the deferred Mesmeric-Fiend hand-reveal path).

    graveyard=None defaults to state.graveyard (active-idx proxied). Pass an
    explicit graveyard list to target a different player's (Relic of
    Progenitus): when the rules say the TARGET player chooses, the caller
    flips active_idx to that player first and restores it after.

    optional=True (Masked Vandal's ETB) lets the model decline outright
    even when legal cards exist; optional=False (Dread Return, Relic) is
    mandatory when any card matches.

    may: for a "you may" pick made as something resolves, the public game
    record's choice `what` (Masked Vandal: "exile"); the pick or decline is
    then that choice, True or False. None for a target pick (Rooftop
    Percher's up-to-two, optional too) or a mandatory one."""
    if graveyard is None:
        graveyard = state.graveyard
    begin_resolution(state, "choose_graveyard_card", on_complete, predicate=predicate, graveyard=graveyard, optional=optional,
                     may=may)
    if not choose_graveyard_card_options(state):
        complete_resolution(state, None)


def choose_graveyard_card_options(state):
    """The matching graveyard cards themselves (objects), not names -- so two
    same-named copies are distinct choices. No dedup, no sort:
    drl_env.action_bridge masks/executes by object identity."""
    pending = state.pending_resolution
    return [c for c in pending["graveyard"] if pending["predicate"](c)]


def execute_choose_graveyard_card_option(state, card):
    """`card` is the exact chosen object; the on_complete consumer acts on
    that exact object, so a specific copy among duplicates is reachable."""
    may = state.pending_resolution.get("may")
    if may is not None:
        state.record_event("choice", player=state.active_idx, what=may, value=True)
    complete_resolution(state, card)


def execute_choose_graveyard_card_decline(state):
    """Decline an OPTIONAL choose_graveyard_card (Masked Vandal's "you may
    exile a creature card from your graveyard") -- resolve with None, exiling
    nothing."""
    may = state.pending_resolution.get("may")
    if may is not None:
        state.record_event("choice", player=state.active_idx, what=may, value=False)
    complete_resolution(state, None)


def begin_choose_up_to_graveyard(state, predicate, max_targets, on_complete, graveyard=None):
    """Choose UP TO max_targets DISTINCT cards from a graveyard (default the
    active player's; pass a combined list for "from graveyardS"), one at a
    time. Each pick excludes those already chosen BY OBJECT IDENTITY, and is
    optional: declining ends selection early, as does running out of
    eligible cards. Runs on_complete(state, chosen_instances), a LIST of
    0..max_targets. The N-ary primitive behind "exile up to N target cards
    from graveyard(s)" (Rooftop Percher); fully fizzles only if all
    captured instances are gone by resolution (608.2c)."""
    gy = state.graveyard if graveyard is None else graveyard
    chosen = []

    def _step():
        if len(chosen) >= max_targets:
            on_complete(state, chosen)
            return

        def _picked(state, card):
            if card is None:  # declined, or no eligible card left -> stop early
                on_complete(state, chosen)
                return
            chosen.append(card)
            _step()

        begin_choose_graveyard_card(
            state, lambda c: predicate(c) and c not in chosen, _picked, graveyard=gy, optional=True,
        )

    _step()


def explore(state, creature):
    """A creature explores (Map token, Fanatical Offering): reveal the top
    card of the exploring player's library -- a land goes to hand; otherwise
    put a +1/+1 counter on the creature, then surveil 1 on that same
    still-on-top card. Empty library: no land was revealed, so the counter
    alone (701.44a)."""
    top = state.library[0] if state.library else None
    if top is not None:
        state.record_event("reveal", owner=state.active_idx, cards=[top], zone="library", reason="explore")
    if top is not None and top.card_type == CardType.LAND:
        state.library.pop(0)
        state.hand.append(top)
        state.log_event("explore", card=top.name, result="land_to_hand", creature=(creature.card_def.name, creature.slot))
        state.record_event("move", card=top, owner=state.active_idx, from_zone="library", from_pos="top",
                           to_zone="hand", reveal=True, reason="explore")
    else:
        creature.counters["+1/+1"] = creature.counters.get("+1/+1", 0) + 1
        state.log_event("explore", card=top and top.name, result="plus_counter", creature=(creature.card_def.name, creature.slot))
        if top is not None:
            surveil(state, 1)  # "you may put it into your graveyard" == surveil 1 (keep on top or graveyard)


def begin_exile_n_from_graveyard(state, n, on_complete, predicate=None, mid_cast=False):
    """Exile n cards from the active player's own graveyard as a COST, the
    model choosing which one at a time (chained begin_choose_graveyard_card).
    predicate (default any) narrows eligible cards. Used by Delve (Gurmag
    Angler) and reusable by any "exile N from your graveyard" cost. Runs
    on_complete(state) once n are exiled (or eligible cards run out).

    mid_cast marks each step's pending as part of an in-flight cast, making
    mana abilities illegal for its duration (CR 601.2g) -- Delve's exile
    happens between announcing the spell and the payment opening, so a tap
    taken here could narrow a color choice the payment depends on. Per-call,
    not per-KIND: choose_graveyard_card is also used at resolution time
    (Masked Vandal, Relic), where mana abilities are legal."""
    pred = predicate or (lambda c: True)

    def _step(remaining):
        if remaining <= 0 or not any(pred(c) for c in state.graveyard):
            on_complete(state)
            return

        def _chosen(state, chosen):
            state.graveyard.remove(chosen)  # the exact chosen instance
            state.players[state.active_idx].put_in_exile(chosen)
            state.log_event("zone_move", card=chosen.name, from_zone="graveyard", to_zone="exile", reason="exile_cost")
            state.record_event("move", card=chosen, owner=state.active_idx, from_zone="graveyard", to_zone="exile",
                               reason="cost")
            _step(remaining - 1)

        begin_choose_graveyard_card(state, pred, _chosen)
        if mid_cast:
            state.pending_resolution["mid_cast"] = True

    _step(n)


def begin_tuck_to_library(state, permanent, card_def, owner_idx, on_complete=None):
    """Deem Inferior: a permanent's OWNER (active_idx flipped to them) puts
    its card into their library second-from-the-top or on the bottom, their
    choice, backed by two drl_env actions ("Tuck: 2nd from top" / "Tuck:
    bottom"). The permanent must already be removed from the battlefield by
    the caller; card_def is the card it leaves as, and the permanent itself
    names it in the public game record's move (game.record)."""
    original = state.active_idx
    state.active_idx = owner_idx
    begin_resolution(
        state, "tuck_position", on_complete or (lambda s: None),
        tuck_card=card_def, tuck_permanent=permanent, owner_idx=owner_idx, original_idx=original,
    )


def execute_tuck_position(state, position):
    pending = state.pending_resolution
    card_def = pending["tuck_card"]
    owner = state.players[pending["owner_idx"]]
    original = pending["original_idx"]
    on_complete = pending["on_complete"]
    state.pending_resolution = None
    state.active_idx = original
    if position == "top2":
        to_pos = min(1, len(owner.library))
        owner.library.insert(to_pos, card_def)  # second from the top
    else:
        to_pos = "bottom"
        owner.library.append(card_def)  # bottom
    state.log_event("tuck", card=card_def.name, position=position, owner_idx=pending["owner_idx"])
    state.record_event("move", perm=pending["tuck_permanent"], from_zone="battlefield", to_zone="library",
                       to_pos=to_pos, reason="tuck")
    run_decision_callback(state, on_complete)


def begin_scry_surveil(state, kind, n, on_complete):
    """Reveal the top n library cards; the model decides keep-on-top or
    dispose for each in turn, then -- if 2+ were kept -- the order to put
    them back in. Kept cards return to the library top in that order;
    disposed cards go to the library bottom in random order (kind="scry",
    an authorized simplification, D-63: see _finish_scry_surveil) or the
    graveyard (kind="surveil")."""
    revealed = state.library[:n]
    del state.library[:n]
    if revealed:  # a look, in the public game record: the player sees them, the opponent how many
        state.record_event("look", owner=state.active_idx, looker=state.active_idx, cards=revealed)
    begin_resolution(state, kind, on_complete, remaining=revealed, kept=[], disposed=[], ordered=None)
    # Empty-reveal safety net: nothing to decide, so finish immediately
    # instead of leaving a zero-legal-actions resolution open.
    if not revealed:
        _finish_scry_surveil(state)


def scry_surveil_options(state):
    """While deciding (remaining non-empty): keep or dispose the current
    (front of remaining) card. While ordering (remaining empty, 2+ kept,
    not yet all placed): one option per distinct name still waiting to be
    placed on top."""
    pending = state.pending_resolution
    if pending["remaining"]:
        return ["keep", "dispose"]
    if pending["ordered"] is not None:
        return sorted({c.name for c in pending["kept"]})
    return []


def _finish_scry_surveil(state):
    pending = state.pending_resolution
    kept_final = pending["ordered"] if pending["ordered"] is not None else pending["kept"]
    disposed = pending["disposed"]
    state.library[0:0] = kept_final
    # Public game record: how many went back on top and how many to the bottom are public, which ones and their
    # order are not (owner, 2026-12-24) -- no from_pos.
    state.record_event("move", cards=kept_final, owner=state.active_idx, from_zone="library", to_zone="library",
                       to_pos="top", reason=pending["kind"])
    disposed_to = "library_bottom" if pending["kind"] == "scry" else "graveyard"
    if pending["kind"] == "scry":
        # AUTHORIZED SIMPLIFICATION (D-63): the cards scried to the bottom go there in a RANDOM order, not in an order
        # the scrying player chooses (701.22a: "on the bottom of your library in any order"). Only their order is
        # simplified: which cards go to the bottom, and how many, are still the player's choice. Approved by the
        # owner 2026-12-24. The rule's own test, tests/oracle/test_colorless.py::
        # test_scry_the_player_orders_the_cards_put_on_the_bottom, is marked deviation("D-63") and fails by design.
        state.rng.shuffle(disposed)
        state.library.extend(disposed)
        state.record_event("move", cards=disposed, owner=state.active_idx, from_zone="library", to_zone="library",
                           to_pos="bottom", reason="scry")
    else:  # surveil
        for c in disposed:
            state.move_card(c, state.graveyard)
        state.record_event("move", cards=disposed, owner=state.active_idx, from_zone="library", to_zone="graveyard",
                           reason="surveil")
    state.log_event(
        "zone_move", reason=pending["kind"], kept_to_library_top=[c.name for c in kept_final],
        disposed_to=disposed_to, disposed=[c.name for c in disposed],
    )
    complete_resolution(state)


def execute_scry_surveil_option(state, option):
    pending = state.pending_resolution
    if pending["remaining"]:
        card = pending["remaining"].pop(0)
        (pending["kept"] if option == "keep" else pending["disposed"]).append(card)
        if pending["remaining"]:
            return  # more cards still to decide
        if len(pending["kept"]) <= 1:
            _finish_scry_surveil(state)  # 0 or 1 kept -- no ordering choice to make
        else:
            pending["ordered"] = []  # 2+ kept -- enter the ordering phase
        return

    # Ordering phase: option is the name of the next card to place on top.
    idx = next(i for i, c in enumerate(pending["kept"]) if c.name == option)
    pending["ordered"].append(pending["kept"].pop(idx))
    if not pending["kept"]:
        _finish_scry_surveil(state)


def scry(state, n):
    """Scry n (Candy Trail's ETB): see begin_scry_surveil."""
    begin_scry_surveil(state, "scry", n, on_complete=lambda s: None)


def surveil(state, n):
    """Surveil n (Conduit Pylons' ETB, Tocasia's Dig Site's ability): see
    begin_scry_surveil."""
    begin_scry_surveil(state, "surveil", n, on_complete=lambda s: None)


def begin_put_on_top_from_hand(state, n, on_complete):
    """Brainstorm's "put N cards from your hand on top of your library in any
    order." The model picks N hand cards one at a time by name (the generic
    "Choose: X" dispatch); the FIRST picked ends up on top (drawn first), so
    the model fully controls the order. Fewer than N in hand just places
    whatever's there. on_complete(state) runs once placement is done."""
    begin_resolution(state, "put_on_top", on_complete, remaining=n, placed=[])
    if not put_on_top_options(state):
        _finish_put_on_top(state)


def put_on_top_options(state):
    pending = state.pending_resolution
    if pending["remaining"] <= 0:
        return []
    # Excludes the spell being cast from hand right now -- same exclusion discard_options uses.
    return _available_hand_names(state)


def _finish_put_on_top(state):
    pending = state.pending_resolution
    state.library[0:0] = pending["placed"]  # placed[0] on top
    state.log_event("put_on_top", cards=[c.name for c in pending["placed"]])
    state.record_event("move", cards=pending["placed"], owner=state.active_idx, from_zone="hand", to_zone="library",
                       to_pos="top", reason="put_on_top")
    complete_resolution(state)


def execute_put_on_top_option(state, name):
    pending = state.pending_resolution
    idx = next(i for i, c in enumerate(state.hand) if c.name == name)
    pending["placed"].append(state.hand.pop(idx))
    pending["remaining"] -= 1
    if pending["remaining"] <= 0 or not state.hand:
        _finish_put_on_top(state)


def begin_ponder(state, on_complete):
    """Ponder's "look at the top three cards, then put them back in any
    order. You may shuffle." The model either orders the revealed cards
    back on top one at a time (execute_ponder_option; FIRST placed ends on
    top) OR shuffles the whole library (execute_ponder_shuffle, legal only
    before any card has been placed). on_complete (Ponder's "Draw a card")
    runs either way."""
    revealed = state.library[:3]
    del state.library[:3]
    if revealed:
        state.record_event("look", owner=state.active_idx, looker=state.active_idx, cards=revealed)
    begin_resolution(state, "ponder", on_complete, remaining=revealed, ordered=[])
    if not revealed:
        complete_resolution(state)  # empty library: nothing to arrange -- on_complete (the draw) still runs


def ponder_options(state):
    return sorted({c.name for c in state.pending_resolution["remaining"]})


def execute_ponder_option(state, name):
    pending = state.pending_resolution
    idx = next(i for i, c in enumerate(pending["remaining"]) if c.name == name)
    pending["ordered"].append(pending["remaining"].pop(idx))
    if not pending["remaining"]:
        state.library[0:0] = pending["ordered"]  # ordered[0] on top
        state.log_event("ponder", ordered=[c.name for c in pending["ordered"]], shuffled=False)
        state.record_event("move", cards=pending["ordered"], owner=state.active_idx, from_zone="library",
                           to_zone="library", to_pos="top", reason="ponder")
        state.record_event("choice", player=state.active_idx, what="shuffle", value=False)  # "You may shuffle."
        complete_resolution(state)


def execute_ponder_shuffle(state):
    """"You may shuffle": put the looked-at cards back and shuffle the whole
    library. Only reachable before any card has been ordered (the action's
    own legality gate)."""
    pending = state.pending_resolution
    state.record_event("choice", player=state.active_idx, what="shuffle", value=True)
    state.library.extend(pending["remaining"])  # order irrelevant -- about to shuffle; the record's shuffle says it all
    shuffle_library(state)
    state.log_event("ponder", shuffled=True)
    complete_resolution(state)


def begin_discard(state, n, optional, on_complete):
    """Discard n cards from hand, one at a time -- the model picks which, by
    name. optional=True additionally allows declining outright, discarding
    nothing (Abandon Attachments' and Melded Moxite's "you may discard a
    card"; the public game record's "discard" choice); optional=False is
    mandatory, discarding as many as n allows, down to whatever's actually
    in hand if it runs out first.

    Does not decide what happens to a discarded card beyond moving it out
    of hand: Madness reroutes qualifying cards to exile instead of the
    plain graveyard trip this module implements alone. on_complete(state,
    discarded_cards) fires once n discards are made, the model declines, or
    hand runs out -- discarded_cards is the list[CardDef] actually
    discarded, in order (empty if declined or hand was empty)."""
    begin_resolution(state, "discard", on_complete, remaining=n, optional=optional, discarded_cards=[])
    if not discard_options(state):
        complete_resolution(state, [])


def has_card_to_discard(state):
    """Is there a card in hand that a "discard a card" cost could discard (602.2b / 601.2h: a cost that can't be paid
    can't be begun)?"""
    return bool(_available_hand_names(state))


def available_hand_counts(state):
    """Per name, how many cards in hand are still available to discard/pay
    as a cost: all of them but the spell being cast from hand right now
    (601.2a: it is already on the stack while its costs are paid, though it
    leaves state.hand only at push_to_stack; cast_in_flight["from_hand"], set
    by a spell with a discard cost, Grab the Prize). A spell already on the
    stack has left hand, so a copy still in hand is another card (D-55)."""
    reserved = {}
    cast = state.cast_in_flight
    if cast is not None and cast.get("from_hand"):
        reserved[cast["card"].name] = reserved.get(cast["card"].name, 0) + 1
    counts = {}
    for c in state.hand:
        counts[c.name] = counts.get(c.name, 0) + 1
    return {name: n - reserved.get(name, 0) for name, n in counts.items() if n > reserved.get(name, 0)}


def _available_hand_names(state):
    """Distinct names of available_hand_counts. Shared by discard_options
    and discard_or_sacrifice_discard_options below."""
    return sorted(available_hand_counts(state))


def discard_options(state):
    pending = state.pending_resolution
    if pending["remaining"] <= 0:
        return []
    return _available_hand_names(state)


def execute_discard_decline(state):
    """Only ever offered by the environment while
    state.pending_resolution['optional'] is True."""
    state.record_event("choice", player=state.active_idx, what="discard", value=False)
    complete_resolution(state, state.pending_resolution["discarded_cards"])


def _discard_one(state, card):
    """Move `card` out of hand into the graveyard, EXCEPT a Madness card,
    which goes to exile with a queued cast-or-graveyard decision instead --
    a real-rules replacement effect that applies to ANY discard, regardless
    of why the card was discarded. Queued rather than offered immediately:
    the model only sees the decision once the enclosing action's entire
    effect is fully resolved. Shared by execute_discard_option's per-card
    loop and execute_discard_or_sacrifice_option's single optional discard."""
    state.hand.remove(card)
    madness_spec = registry.EFFECT_REGISTRY.get(card.effect_id, {}).get("madness")
    if madness_spec is not None:
        state.exile.append((card, None))
        state.trigger_queue.append({"type": "decision", "kind": "madness", "card_def": card})
        state.log_event("zone_move", card=card.name, from_zone="hand", to_zone="exile", reason="discard_madness")
        state.record_event("move", card=card, owner=state.active_idx, from_zone="hand", to_zone="exile",
                           reason="discard")
    else:
        state.move_card(card, state.graveyard)
        state.log_event("zone_move", card=card.name, from_zone="hand", to_zone="graveyard", reason="discard")
        state.record_event("move", card=card, owner=state.active_idx, from_zone="hand", to_zone="graveyard",
                           reason="discard")


def execute_discard_option(state, name):
    pending = state.pending_resolution
    card = next(c for c in state.hand if c.name == name)
    if pending["optional"] and not pending["discarded_cards"]:
        state.record_event("choice", player=state.active_idx, what="discard", value=True)  # "you may discard"
    _discard_one(state, card)
    pending["discarded_cards"].append(card)
    pending["remaining"] -= 1
    if pending["remaining"] <= 0 or not discard_options(state):
        complete_resolution(state, pending["discarded_cards"])


def begin_discard_or_sacrifice(state, sac_predicate, on_complete):
    """"You may discard a card or sacrifice a [land]. If you do, ..."
    (Highway Robbery) -- ONE optional decision offering two different cost
    shapes at once (real text is "a card OR a [land]," never both).
    on_complete(state, paid) -- True iff either a discard or a sacrifice
    happened, False if declined or nothing was payable.

    The SACRIFICE half is a real per-instance player choice: picking
    "sacrifice" opens a nested choose_permanent sub-decision for WHICH
    exact permanent pays it, not an arbitrary first-same-name match."""
    begin_resolution(state, "discard_or_sacrifice", on_complete, sac_predicate=sac_predicate)
    if not discard_or_sacrifice_discard_options(state) and not discard_or_sacrifice_can_sacrifice(state):
        complete_resolution(state, False)


def discard_or_sacrifice_discard_options(state):
    return _available_hand_names(state)


def discard_or_sacrifice_can_sacrifice(state):
    """Whether the SACRIFICE half has any eligible permanent right now --
    gates both drl_env's own legal() check and this function's begin-time
    check above."""
    pending = state.pending_resolution
    return any(pending["sac_predicate"](p) for p in state.battlefield)


def execute_discard_or_sacrifice_discard(state, name):
    state.record_event("choice", player=state.active_idx, what="discard_or_sacrifice", value=True)
    card = next(c for c in state.hand if c.name == name)
    _discard_one(state, card)
    complete_resolution(state, True)


def execute_discard_or_sacrifice_trigger_sacrifice(state):
    """Opens the exact (name, slot) choose_permanent sub-decision for WHICH
    permanent pays this optional cost, never an arbitrary first-match.
    Captures the outer on_complete/sac_predicate before opening the nested
    resolution, since begin_choose_permanent replaces state.pending_
    resolution wholesale. Sacrificing the chosen permanent goes through
    state_based.sacrifice_to_graveyard, the one canonical "leave the
    battlefield by sacrifice" path."""
    from ..effects.state_based import sacrifice_to_graveyard
    state.record_event("choice", player=state.active_idx, what="discard_or_sacrifice", value=True)
    outer_on_complete = state.pending_resolution["on_complete"]
    sac_predicate = state.pending_resolution["sac_predicate"]

    def _after_choice(state, choice):
        name, slot = choice
        permanent = next(p for p in state.battlefield if p.card_def.name == name and p.slot == slot)
        sacrifice_to_graveyard(state, permanent)
        outer_on_complete(state, True)

    begin_choose_permanent(state, sac_predicate, _after_choice)


def execute_discard_or_sacrifice_decline(state):
    state.record_event("choice", player=state.active_idx, what="discard_or_sacrifice", value=False)
    complete_resolution(state, False)


def begin_sacrifice(state, predicate, n, on_complete):
    """Choose and sacrifice n of your own battlefield permanents matching
    predicate, one at a time. Real Magic (601.2h): naming WHICH
    permanent pays a "sacrifice a [type]" cost is the player's own choice
    among every eligible one, so this delegates to begin_choose_permanent
    once per permanent, chained via nested on_complete. Sacrificing each
    chosen permanent goes through state_based.sacrifice_to_graveyard.
    Covers both creature-sacrifice costs (Dread Return's Flashback) and
    land-sacrifice costs (Fireblast's alt-cost, Crop Rotation).

    Caller's legality check guarantees n eligible permanents exist before
    this is offered -- on_complete(state, True) once n are sacrificed
    (False only via the defensive n<=0 fallback).

    As a spell's additional cost, the spell's mana is paid first (601.2g
    before 601.2h; game.effects.stack.pay_cast_cost_then, a no-op outside a
    cast)."""
    if n <= 0:
        on_complete(state, False)
        return
    from ..effects.stack import pay_cast_cost_then
    pay_cast_cost_then(state, lambda s: _sacrifice_n_via_choice(s, predicate, n, on_complete))


def _sacrifice_n_via_choice(state, predicate, remaining, on_complete):
    from ..effects.state_based import sacrifice_to_graveyard

    def _after_choice(state, choice):
        if choice is None:  # belt-and-suspenders -- begin_choose_permanent's own empty-options fallback
            on_complete(state, False)
            return
        name, slot = choice
        permanent = next(p for p in state.battlefield if p.card_def.name == name and p.slot == slot)
        sacrifice_to_graveyard(state, permanent)
        if remaining - 1 <= 0:
            on_complete(state, True)
        else:
            _sacrifice_n_via_choice(state, predicate, remaining - 1, on_complete)

    begin_choose_permanent(state, predicate, _after_choice)
