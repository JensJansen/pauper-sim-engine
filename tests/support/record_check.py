"""Checks of the public game record (game.record) over real games, for tests/component/record.

The games are support.action_corpus's (seeded random legal actions for both seats), played with the record on. While
they play:

- rebuild (Rebuild, truth): at every decision with nothing in flight -- no cast, activation, mana ability or payment
  under way (in_flight), no resolution under way (skip_reason) -- each seat rebuilds, from its own view of the record
  alone (game.record.seat_view), both battlefields ((name, slot) per player) and which of their permanents are
  tapped, both graveyards and exiles, the stack ((name, controller), in order), its own hand, the opponent's hand
  count, both library counts and both life totals, and the rebuild must equal the true state. The only knowledge from
  outside the record is what both players know before the game begins: the size of each library (the decklists) and
  the starting life total. A component that differs is reported once and then set to the truth, so a later, separate
  problem still shows.
- leak (leak_problems): as each event is stored, no seat's view of it names a card that seat could not have seen, nor
  a card of its own library it never looked at.
- triggered (TriggerTruth): an ability event is `triggered` unless it puts on the stack an ability a player began to
  activate with an action-table activation row (ACTIVATION_PREFIXES).
- reasons, choices: every (kind, reason) and every choice's what emitted, for the vocabulary tests.

`build` returns plain data (counters and short samples), so the result pickles (support.cache)."""
from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field

import game
from game import record as R
from drl_env import action_bridge as AB
from support import action_corpus as AC

PUBLIC = frozenset({"battlefield", "graveyard", "exile", "stack", None})  # this module's own copy: the leak check is
# written against the owner's ruling, not against game.record's constant
MAX_SAMPLES = 6
COMPONENTS = ("battlefield", "tapped", "graveyard", "exile", "stack", "hand", "opponent_hand_count", "library_count",
              "life")

# An action-table row whose execute begins an activated ability (drl_env._actions_table: _activation_rows,
# _cycling_rows, _graveyard_ability_rows). Mana abilities ("Tap ...") never use the stack.
ACTIVATION_PREFIXES = ("Activate ", "Forestcycle ", "Cycle ")

# Names that are always public: the command zone's Undercity and The Initiative (game.effects.undercity).
COMMAND_ZONE = frozenset({"Undercity", "The Initiative"})
# Fields whose strings are never card names: labels, zones, dungeon rooms.
NOT_CARD_FIELDS = frozenset({"kind", "reason", "what", "phase", "room", "zone", "from_zone", "to_zone"})


def card_names():
    return set(game.CARD_DEFS) | {cd.name for cd in AB.TOKEN_DEFS}


# Names whose mana ability doesn't tap them, by game.mana's own rule: the registry's mana_no_tap (Wall of Roots' counter,
# an Eldrazi Spawn's sacrifice) or a once-each-turn filter_mana (Barrels of Blasting Jelly's). In a paid_with, untapped.
PAYS_UNTAPPED = frozenset(
    cd.name for cd in (*game.CARD_DEFS.values(), *AB.TOKEN_DEFS)
    if (spec := game.EFFECT_REGISTRY.get(cd.effect_id, {})).get("mana_no_tap")
    or (spec.get("filter_mana") or {}).get("once_each_turn"))


@dataclass
class RecordCorpus:
    games: int = 0
    decisions: int = 0
    compared: int = 0
    events: Counter = field(default_factory=Counter)                 # kind -> events stored
    errors: list = field(default_factory=list)                      # an exception out of a game
    skipped: Counter = field(default_factory=Counter)               # why a decision was not compared -> decisions
    pending_skipped: Counter = field(default_factory=Counter)       # pending kind at a skipped decision -> decisions
    pending_compared: Counter = field(default_factory=Counter)      # pending kind at a compared decision -> decisions
    mismatches: Counter = field(default_factory=Counter)            # component -> first divergences
    mismatch_samples: dict = field(default_factory=lambda: defaultdict(list))
    impossible: Counter = field(default_factory=Counter)            # an event removing what the rebuild doesn't hold
    impossible_samples: list = field(default_factory=list)
    leaks: Counter = field(default_factory=Counter)                 # kind -> leaks
    leak_samples: list = field(default_factory=list)
    reasons: Counter = field(default_factory=Counter)               # (kind, reason) -> events
    choices: Counter = field(default_factory=Counter)               # a choice's what -> events
    triggered_wrong: Counter = field(default_factory=Counter)       # (source, expected) -> events
    triggered_samples: list = field(default_factory=list)
    abilities: Counter = field(default_factory=Counter)             # (expected triggered, flag) -> events
    unfinished_activations: Counter = field(default_factory=Counter)  # row label -> activations that pushed nothing


# --- rebuild -------------------------------------------------------------------------------------------------------

def _nonzero(counter):
    return {k: v for k, v in counter.items() if v}


class Rebuild:
    """What `seat` knows of the game from its own view of the record, starting from what both players know before it
    begins (each library's size, the starting life total)."""

    def __init__(self, seat, library_sizes, life=game.state.STARTING_LIFE):
        self.seat = seat
        self.battlefield = [Counter(), Counter()]   # (name, slot)
        self.tapped = {}                            # (name, slot, owner) of each permanent -> whether it is tapped
        self.skips_untap = set()                    # those that don't untap in their next untap step (stats' skip_untap)
        self.graveyard = [Counter(), Counter()]
        self.exile = [Counter(), Counter()]
        self.stack = []                             # [stack name, physical name, controller], bottom first
        self.hand = Counter()                       # this seat's own hand
        self.opponent_hand_count = 0
        self.library_count = list(library_sizes)
        self.life = [life, life]
        self.problems = []                          # (kind, message): events that remove what the rebuild lacks

    def _take(self, zone, owner, name, slot, ev):
        if zone == "battlefield":
            self._dec(self.battlefield[owner], (name, slot), ev)
        elif zone == "graveyard":
            self._dec(self.graveyard[owner], name, ev)
        elif zone == "exile":
            self._dec(self.exile[owner], name, ev)
        elif zone == "hand":
            if owner == self.seat:
                self._dec(self.hand, name, ev)
            else:
                self.opponent_hand_count -= 1
        elif zone == "library":
            self.library_count[owner] -= 1
        # "stack": the entry left at its resolve/countered event; None: a token is made from nowhere

    def _put(self, zone, owner, name, slot):
        if zone == "battlefield":
            self.battlefield[owner][(name, slot)] += 1
        elif zone == "graveyard":
            self.graveyard[owner][name] += 1
        elif zone == "exile":
            self.exile[owner][name] += 1
        elif zone == "hand":
            if owner == self.seat:
                self.hand[name] += 1
            else:
                self.opponent_hand_count += 1
        elif zone == "library":
            self.library_count[owner] += 1
        # None: a token ceases to exist; no event moves a card onto the stack (a cast does)

    def _set_tapped(self, ref, tapped):
        """Only a permanent this seat knows to be on the battlefield (a missing one shows as a battlefield difference)."""
        if tuple(ref) in self.tapped:
            self.tapped[tuple(ref)] = tapped

    def _dec(self, counter, key, ev):
        if counter[key] <= 0:
            self.problems.append((ev["kind"], f"seat {self.seat}: {ev!r} removes {key!r}, which it doesn't hold"))
        counter[key] -= 1

    def apply(self, ev):
        """One event as this seat sees it. Tapped state: a permanent enters tapped or not (move's tapped); it taps or
        untaps by a tap event, by making mana with no payment open or none of which a payment spent (mana's tapped),
        by attacking (attack's tapped: not with vigilance) and by paying for something (each permanent in a paid_with
        still on the battlefield was tapped, unless its mana ability doesn't tap it, PAYS_UNTAPPED: one that left did
        so by its own move); a turn's untap step untaps all the turn player's permanents but one whose last stats
        event says it doesn't untap (Sleep of the Dead's skip_untap)."""
        kind = ev["kind"]
        for ref in ev.get("paid_with") or ():
            if ref[0] not in PAYS_UNTAPPED:
                self._set_tapped(ref, True)
        if kind == "move":
            name = ev["card"]
            self._take(ev["from_zone"], ev["owner"], name, ev["slot"], ev)
            self._put(ev["to_zone"], ev["owner"], name, ev["slot"])
            if ev["from_zone"] == "battlefield":
                self.tapped.pop((name, ev["slot"], ev["owner"]), None)
                self.skips_untap.discard((name, ev["slot"], ev["owner"]))
            if ev["to_zone"] == "battlefield":
                self.tapped[(name, ev["slot"], ev["owner"])] = bool(ev["tapped"])
        elif kind == "tap":
            self._set_tapped(ev["perm"], ev["tapped"])
        elif kind == "mana" and ev["tapped"]:
            self._set_tapped(ev["source"], True)   # a source sacrificed for its mana (Chromatic Star) has left
        elif kind == "attack" and ev["tapped"]:
            self._set_tapped(ev["attacker"], True)
        elif kind == "stats":
            (self.skips_untap.add if ev["skip_untap"] else self.skips_untap.discard)(tuple(ev["perm"]))
        elif kind == "turn":
            for ref in self.tapped:
                if ref[2] == ev["player"] and ref not in self.skips_untap:
                    self.tapped[ref] = False
        elif kind == "cast":
            if not ev["copy"]:
                self._take(ev["from_zone"], ev["controller"], ev["card"], None, ev)
            self.stack.append([ev.get("spell") or ev["card"], ev["card"], ev["controller"]])
        elif kind == "ability":
            self.stack.append([ev["card"], ev["card"], ev["controller"]])
        elif kind == "resolve":
            if not self.stack:
                self.problems.append((kind, f"seat {self.seat}: {ev!r} with an empty stack"))
                return
            top = self.stack.pop()
            if (top[1], top[2]) != (ev["card"], ev["controller"]):
                self.problems.append((kind, f"seat {self.seat}: {ev!r} resolves, but the top is {top!r}"))
        elif kind == "countered":
            twins = [i for i, e in enumerate(self.stack) if (e[1], e[2]) == (ev["card"], ev["controller"])]
            if ev["slot"] <= len(twins):
                del self.stack[twins[ev["slot"] - 1]]
                return
            self.problems.append((kind, f"seat {self.seat}: {ev!r} counters what is not on the stack"))
        elif kind == "life":
            self.life[ev["player"]] = ev["total"]

    def view(self):
        """component -> this seat's rebuild of it."""
        return {
            "battlefield": [_nonzero(c) for c in self.battlefield],
            "tapped": sorted(ref for ref, tapped in self.tapped.items() if tapped),
            "graveyard": [_nonzero(c) for c in self.graveyard],
            "exile": [_nonzero(c) for c in self.exile],
            "stack": [(name, controller) for name, _card, controller in self.stack],
            "hand": _nonzero(self.hand),
            "opponent_hand_count": self.opponent_hand_count,
            "library_count": list(self.library_count),
            "life": list(self.life),
        }

    def reset(self, component, truth):
        """Set one component to the truth after a reported divergence."""
        if component in ("battlefield", "graveyard", "exile"):
            setattr(self, component, [Counter(t) for t in truth])
        elif component == "tapped":
            self.tapped = {ref: ref in truth for ref in self.tapped} | dict.fromkeys(truth, True)
        elif component == "stack":
            self.stack = [[name, name, controller] for name, controller in truth]
        elif component == "hand":
            self.hand = Counter(truth)
        else:
            setattr(self, component, list(truth) if isinstance(truth, list) else truth)


def _front_name(perm):
    return perm.flags.get("front_card_def", perm.card_def).name


def truth(state, seat):
    """The true state, in Rebuild.view's shape, for `seat`. Exile holds impulse's cards too (exiled face up)."""
    players = state.players
    return {
        "battlefield": [dict(Counter((_front_name(p), p.slot) for p in pl.battlefield)) for pl in players],
        "tapped": sorted((_front_name(p), p.slot, i) for i, pl in enumerate(players) for p in pl.battlefield if p.tapped),
        "graveyard": [dict(Counter(c.name for c in pl.graveyard)) for pl in players],
        "exile": [dict(Counter([cd.name for cd, _ in pl.exile] + [cd.name for cd, _ in pl.impulse])) for pl in players],
        "stack": [(e["card_def"].name, e["controller"]) for e in state.stack],
        "hand": dict(Counter(c.name for c in players[seat].hand)),
        "opponent_hand_count": len(players[1 - seat].hand),
        "library_count": [len(pl.library) for pl in players],
        "life": [pl.life_total for pl in players],
    }


PAYMENT_KINDS = frozenset({"pay_cost", "pay_unless"})


def in_flight(state):
    """What is under way at this decision and not yet in the record, or None: a cast or an activation (601.2, 602.2;
    begin_cast, begin_activation, and the choice of which graveyard copy it is of, made before them: choose_cast_copy,
    601.2a), a mana ability waiting on a choice (its color: the mana is recorded once made), or a payment (a pay_cost
    or pay_unless decision, some of them opened without begin_cast: what it taps or sacrifices is recorded as the
    paid_with of the event it pays for)."""
    pend = state.pending_resolution
    if state.cast_in_flight is not None or state.casting_depth > 0 or (pend is not None
                                                                       and pend["kind"] == "choose_cast_copy"):
        return "cast or activation in flight"
    if state.mana_subdecision is not None:
        return "mana ability under way"
    if pend is not None and pend["kind"] in PAYMENT_KINDS:
        return "payment under way"
    return None


def skip_reason(state):
    """Why the zones can't be compared at this decision, or None: something in flight, or a resolution under way.
    Every pending kind that holds cards outside the zones (a look, a scry, cards picked to put back) waits inside a
    resolution or a cast, so no pending kind needs skipping by name: the corpus counts the pending kinds of both
    skipped and compared decisions."""
    if in_flight(state) is not None:
        return in_flight(state)
    if state.resolving_entry is not None:
        return "resolution under way"
    return None


# --- leaks ---------------------------------------------------------------------------------------------------------

def public_names(state):
    """Every name a card or permanent shows in a public zone right now: both battlefields (the face shown and the
    name it entered with), graveyards, exiles (impulse included: exiled face up), the stack (the spell and the card),
    and the command zone."""
    names = set(COMMAND_ZONE)
    for pl in state.players:
        for p in pl.battlefield:
            names.add(p.card_def.name)
            names.add(_front_name(p))
        names.update(c.name for c in pl.graveyard)
        names.update(cd.name for cd, _ in pl.exile)
        names.update(cd.name for cd, _ in pl.impulse)
    for e in state.stack:
        names.add(e["card_def"].name)
        names.add(e.get("card", e["card_def"]).name)
    return names


def named(value, all_names, key=None):
    """Every card name anywhere inside one event field (strings that name a card, in any nesting)."""
    if key in NOT_CARD_FIELDS:
        return []
    if isinstance(value, str):
        return [value] if value in all_names else []
    if isinstance(value, dict):
        return [n for k, v in value.items() for n in named(v, all_names, k)]
    if isinstance(value, (list, tuple)):
        return [n for v in value for n in named(v, all_names)]
    return []


def leak_problems(view, seat, seen, all_names, looked=frozenset()):
    """The card names in `seat`'s view of one event that the seat could not have seen, by the owner's rulings
    (2026-12-24): a card shows as it moves to or from a public zone (battlefield, graveyard, exile, stack, or nowhere:
    a token made or gone), when it is revealed, and always to its owner; a look shows its cards to the looker only.
    So, in `seat`'s view:

    - move: its card, if named, moved to or from a public zone, or was revealed, or is the seat's own and moved to or
      from its hand (a draw, a card put back), or is the seat's own and moved within its library only after the seat
      looked at it or saw it revealed this action (`looked`: a scry, Ponder, cards put on the bottom): no player knows
      a library's order unless an effect shows it, its owner included. (The event's zones, owner and reveal flag are
      taken as given here; the rebuild test checks the zones and owners.)
    - look: its cards are named only for the looker.
    - reveal: every card is shown to all.
    - every other kind: each card name anywhere in it was shown in a public zone during the current action, `seen`:
      at some moment (just before or just after any event stored) since the last decision with nothing in flight (no
      cast, activation, mana ability, payment or resolution under way: skip_reason is None). A spell's or ability's
      source and targets were public as they were chosen, though a target may have left since (an Eldrazi Spawn
      sacrificed for mana to pay for the spell targeting it).
    Returns a list of messages."""
    kind = view["kind"]
    if kind == "move":
        name, frm, to = view["card"], view["from_zone"], view["to_zone"]
        if name is None or frm in PUBLIC or to in PUBLIC or view["reveal"]:
            return []
        if view["owner"] != seat:
            return [f"seat {seat} sees {name!r} move {frm}->{to} of seat {view['owner']}"]
        if "hand" in (frm, to) or name in looked:
            return []
        return [f"seat {seat} sees its own {name!r} move {frm}->{to}, never looked at: a library's order is hidden"]
    if kind == "look":
        shown = [c for c in view["cards"] if c is not None]
        return [] if not shown or view["looker"] == seat else [f"seat {seat} sees seat {view['looker']}'s look {shown}"]
    if kind == "reveal":
        return []
    return [f"seat {seat} sees {name!r} in {kind}.{key}, in no public zone this action"
            for key, value in view.items() for name in named(value, all_names, key) if name not in seen]


# --- triggered or activated ----------------------------------------------------------------------------------------

class TriggerTruth:
    """Ground truth for the record's `triggered` flag, from the action layer: an activation begins when a player picks
    an activation row, and the first ability event after it is that ability (no trigger can reach the stack while
    an activation is under way: triggers wait for the next time a player would receive priority, 117.5). Every other
    ability is a trigger."""

    def __init__(self):
        self.open = None   # the activation row's label, while that activation hasn't reached the stack

    def chose(self, label):
        if label.startswith(ACTIVATION_PREFIXES):
            self.open = label

    def expected(self):
        """For one ability event: True if it is a trigger. Closes the activation it completes."""
        if self.open is not None:
            self.open = None
            return False
        return True

    def at_decision(self, state, corpus):
        """An activation no longer in flight that put nothing on the stack is over (and counted: every one should)."""
        if self.open is not None and in_flight(state) is None:
            corpus.unfinished_activations[self.open] += 1
            self.open = None


# --- the corpus ----------------------------------------------------------------------------------------------------

def _sample(bucket, item):
    if len(bucket) < MAX_SAMPLES:
        bucket.append(item)


class Checker:
    """The checks, wired to the games: `installed()` puts `append` in front of game.record.append for its duration;
    `on_decision` and `policy` are support.action_corpus's hooks. Results go to `corpus`."""

    def __init__(self):
        self.corpus = RecordCorpus()
        self.all_names = card_names()
        # the current game's checking state: seen (public names this action), looked (per seat, the names it looked at
        # or saw revealed this action)
        self.run = {"seen": set(), "looked": (set(), set())}
        self.real_append = None

    @contextmanager
    def installed(self):
        self.real_append = R.append
        R.append = self.append
        try:
            yield self
        finally:
            R.append = self.real_append

    def append(self, state, kind, fields):
        corpus, run = self.corpus, self.run
        if not state.record_log:   # a new game's first event
            run["seen"], run["looked"] = set(), (set(), set())
        start = len(state.record_log)
        run["seen"] |= public_names(state)
        self.real_append(state, kind, fields)
        run["seen"] |= public_names(state)
        trigger = run.get("trigger")
        for ev in state.record_log[start:]:
            corpus.events[ev["kind"]] += 1
            if "reason" in ev:
                corpus.reasons[(ev["kind"], ev["reason"])] += 1
            if ev["kind"] == "choice":
                corpus.choices[ev["what"]] += 1
            # from the omniscient event, not seat_view: who looked is the event's, a reveal is everyone's
            if ev["kind"] == "look":
                run["looked"][ev["looker"]].update(ev["cards"])
            elif ev["kind"] == "reveal":
                for s in (0, 1):
                    run["looked"][s].update(ev["cards"])
            for seat in (0, 1):
                for msg in leak_problems(R.seat_view(ev, seat), seat, run["seen"], self.all_names, run["looked"][seat]):
                    corpus.leaks[ev["kind"]] += 1
                    _sample(corpus.leak_samples, (run.get("game"), msg))
            if ev["kind"] == "ability" and trigger is not None:
                want = trigger.expected()
                corpus.abilities[(want, ev["triggered"])] += 1
                if ev["triggered"] != want:
                    corpus.triggered_wrong[(ev["card"], want)] += 1
                    _sample(corpus.triggered_samples, (run.get("game"), ev))

    def on_decision(self, state, seat, deck, dec, legal, ctxs, tables):
        corpus, run = self.corpus, self.run
        g = AC.CURRENT
        if run.get("current") is not g:   # a new game: what both players know before it begins
            sizes = [sum(q for _name, q, *_rest in g.pool[0][d]) for d in (g.a, g.b)]
            run.update(current=g, game=f"{g.a} vs {g.b} g{g.gi}", cursor=0,
                       rebuilds=[Rebuild(0, sizes), Rebuild(1, sizes)], trigger=TriggerTruth())
        corpus.decisions += 1
        run["trigger"].at_decision(state, corpus)
        log = state.record_log
        for ev in log[run["cursor"]:]:
            for s in (0, 1):
                run["rebuilds"][s].apply(R.seat_view(ev, s))
        run["cursor"] = len(log)
        for s in (0, 1):
            rb = run["rebuilds"][s]
            for kind, msg in rb.problems:
                corpus.impossible[kind] += 1
                _sample(corpus.impossible_samples, (run["game"], g.count, msg))
            rb.problems.clear()
        why = skip_reason(state)
        pend = state.pending_resolution
        if why is not None:
            corpus.skipped[why] += 1
            corpus.pending_skipped[pend["kind"] if pend else None] += 1
            return
        run["seen"] = public_names(state)   # nothing in flight: a new action begins here
        run["looked"] = (set(), set())
        corpus.compared += 1
        corpus.pending_compared[pend["kind"] if pend else None] += 1
        for s in (0, 1):
            rb = run["rebuilds"][s]
            want, got = truth(state, s), rb.view()
            for comp in COMPONENTS:
                if got[comp] != want[comp]:
                    corpus.mismatches[comp] += 1
                    _sample(corpus.mismatch_samples[comp], {
                        "game": run["game"], "decision": g.count, "seat": s, "rebuilt": got[comp], "true": want[comp],
                        "pending": pend["kind"] if pend else None, "recent": log[-6:]})
                    rb.reset(comp, want[comp])

    def policy(self, legal, dec, state, rng):
        i = AC.uniform_policy(legal, dec, state, rng)
        if i < dec.n_fixed:
            self.run["trigger"].chose(dec.fixed_table[i][0])
        return i

    def play(self, pool, pairs):
        """One game of each (deck_a, deck_b) of `pool`, seeded as play_games' game 0 of pair index i: for the
        checks' own tests, which need a few games, not a corpus."""
        with self.installed():
            for pi, (a, b) in enumerate(pairs):
                prev, AC.CURRENT = AC.CURRENT, AC.Game(a, b, 0, pi, 0, pool)
                try:
                    AC.play_one(AC.CURRENT, self.on_decision, policy=self.policy, record=True)
                except Exception as e:  # noqa: BLE001 -- recorded like play_games does
                    self.corpus.errors.append((a, b, 0, repr(e)[:400]))
                finally:
                    AC.CURRENT = prev
                self.corpus.games += 1
        return self.corpus


def build(runs):
    """runs: [(pool, games_per_pair)], a support.pool.build_pool result and play_games' games_per_pair. Plays every
    ordered deck pair of each pool, mirrors included, with the record on, and runs the checks. Returns a RecordCorpus."""
    checker = Checker()
    with checker.installed():
        for pool, games_per_pair in runs:
            played, errors = AC.play_games(checker.on_decision, games_per_pair=games_per_pair, pool=pool,
                                           policy=checker.policy, record=True)
            checker.corpus.games += played
            checker.corpus.errors += errors
    return checker.corpus
