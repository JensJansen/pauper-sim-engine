"""Driving a hand-built position through the engine's real decision surface, for the oracle suite.

Every test here asks the engine the same question the agent asks: which rows of the action table are legal right
now (`drl_env.legal_action_mask` over a full table built for the cards in play, with the opponent rows included), and
which pointer targets (`action_bridge.pointer_legal_mask`). Actions go through `game.turn._run_priority_round_gen`, the
real priority loop (blocks and damage splits through `game.turn`'s own combat steps), so the stack,
priority passing, state-based actions and trigger promotion are all the engine's own. Nothing here re-implements a
rule.

    g = Game(me=seat(bf=["Mountain"], hand=["Lightning Bolt"]), opp=seat(bf=["Kitchen Imp"]))
    assert g.can("Cast Lightning Bolt")
    g.cast("Cast Lightning Bolt", g.opp_perm("Kitchen Imp"))   # answers the target pick, then pays (601.2c before 601.2g)
    g.resolve()
    assert g.opp_perm("Kitchen Imp") is None

`oracle(name)` is the frozen Scryfall record (tests/oracle/data/scryfall_oracle.json), which each card's tests cite.
"""
import json
import random
from pathlib import Path

import drl_env
import game
from drl_env import action_bridge as AB
from game import scenario as S
from game.state import CardInstance
from game.turn import Phase, _run_priority_round_gen

DATA = Path(__file__).parent / "data" / "scryfall_oracle.json"
_SNAPSHOT = json.loads(DATA.read_text(encoding="utf-8"))
ORACLE = _SNAPSHOT["cards"]


def oracle(name):
    """The Scryfall record for an engine card name (front face for a DFC / adventure / omen card)."""
    return ORACLE[name]


def oracle_text(name):
    rec = ORACLE[name]
    if rec.get("oracle_text"):
        return rec["oracle_text"]
    return "\n//\n".join(f.get("oracle_text", "") for f in rec["card_faces"])


def seat(bf=(), gy=(), ex=(), hand=(), library=()):
    """game.scenario.seat plus a library (list of names, index 0 = top)."""
    s = S.seat(bf=bf, gy=gy, ex=ex, hand=hand)
    s["library"] = list(library)
    return s


FILLER = "Plains"  # default library card: a basic land no test in this suite searches for unless it says so


class Game:
    """A position with seat 0 ("me") holding priority in its own main phase unless told otherwise."""

    def __init__(self, me=None, opp=None, *, phase=Phase.MAIN1, active=0, turn=3, life=(20, 20),
                 extra_names=(), seed=0, library_default=8):
        me = me or seat()
        opp = opp or seat()
        self.state = st = S.build(me, opp)
        st.rng = random.Random(seed)
        for i, spec in enumerate((me, opp)):
            lib = spec.get("library") or [FILLER] * library_default
            st.players[i].library = [game.CARD_DEFS[n] for n in lib]
            st.players[i].life_total = life[i]
            st.players[i].turns_taken = 2
        st.turn_number = turn
        st.phase = phase
        st.active_idx = st.turn_player_idx = active
        names = set(extra_names)
        for spec in (me, opp):
            for item in spec["bf"]:
                names.add(item if isinstance(item, str) else item[0])
            names.update(spec["gy"], spec["ex"], spec["hand"], spec.get("library") or [FILLER])
        self.decklist = [(n, 1) for n in sorted(names)]
        self.table = drl_env.build_action_table(
            self.decklist, game.EFFECT_REGISTRY, token_card_defs=AB.TOKEN_DEFS, opponent_decklist=self.decklist)
        self._labels = {}
        for i, row in enumerate(self.table):
            self._labels.setdefault(row[0], i)
        self._gen = None
        self.round_over = False
        self._start_round()

    # ---------- the priority loop ----------
    def _start_round(self):
        self._gen = _run_priority_round_gen(self.state)
        self.round_over = False
        try:
            next(self._gen)
        except StopIteration:
            self.round_over = True

    def _send(self, action):
        if self.round_over:
            self._start_round()
        try:
            self._gen.send(action)
        except StopIteration:
            self.round_over = True

    # ---------- what is legal ----------
    @property
    def me(self):
        return self.state.players[0]

    @property
    def opp(self):
        return self.state.players[1]

    @property
    def pending(self):
        p = self.state.pending_resolution
        return p["kind"] if p else None

    def labels(self):
        mask = drl_env.legal_action_mask(self.state, self.table)
        return [self.table[i][0] for i in range(len(self.table)) if mask[i]]

    def targets(self):
        ids = AB.pointer_identities(self.state, self.state.active_idx)
        if not AB.any_pointer_legal(self.state):
            return []
        mask = AB.pointer_legal_mask(self.state, ids)
        return [ids[i] for i, b in enumerate(mask) if b]

    def can(self, label):
        assert label in self._labels, f"no row {label!r} in this table (rows: {[r[0] for r in self.table if label.split()[0] in r[0]][:30]})"
        return label in self.labels()

    def can_target(self, obj):
        return any(t is obj for t in self.targets())

    # ---------- acting ----------
    def do(self, label):
        legal = self.labels()
        assert label in legal, f"{label!r} is not legal now (pending={self.pending}); legal: {legal}; targets: {self.targets()}"
        fn = self.table[self._labels[label]][2]
        st = self.state
        self._send(lambda: fn(st))

    def pick(self, obj):
        assert self.can_target(obj), f"{obj!r} is not a legal pointer target now (pending={self.pending}); targets: {self.targets()}; legal: {self.labels()}"
        st = self.state
        self._send(lambda: AB.execute_pointer_choice(st, obj))

    def choose(self, choice):
        """A label (fixed row) or an object (pointer pick)."""
        if isinstance(choice, str):
            self.do(choice)
        else:
            self.pick(choice)

    def paying(self):
        return self.pending == "pay_cost" or self.state.active_mana_subdecision is not None

    def pay(self, taps=None):
        """Finish an open cost payment. With `taps`, tap exactly those sources (labels) first. Then: spend from the pool
        while a spend is legal, else tap the first legal plain mana source. Raises if the payment cannot progress."""
        for t in taps or ():
            self.do(t)
        guard = 0
        while self.paying():
            guard += 1
            assert guard < 60, f"payment did not finish: legal={self.labels()}"
            legal = self.labels()
            spend = [x for x in legal if x.startswith("Spend ")]
            tap = [x for x in legal if x.startswith("Tap ")]
            if spend:
                self.do(spend[0])
            elif tap:
                self.do(tap[0])
            elif self.targets():
                self.pick(self.targets()[0])
            else:
                raise AssertionError(f"payment stuck: legal={legal}")

    def cast(self, label, *choices, taps=None):
        """Take `label`, then answer each pending decision with `choices` in order, paying whenever a payment opens
        (targets come before the payment, 601.2c / 601.2g). Stops when the choices run out (a still-open decision is left for the test to inspect)."""
        self.do(label)
        queue = list(choices)
        guard = 0
        while True:
            guard += 1
            assert guard < 80
            if self.paying():
                self.pay(taps)
                taps = None
                continue
            if not queue:
                return
            if self.pending is None and self.state.active_mana_subdecision is None:
                raise AssertionError(f"choices left over but nothing pending: {queue}")
            self.choose(queue.pop(0))

    activate = cast

    def pass_(self):
        assert self.pending is None, f"cannot pass with {self.pending} open: legal={self.labels()}"
        self._send(None)

    def resolve(self, *choices, max_steps=40):
        """Both players pass until the stack is empty (or a decision opens mid-resolution, answered from `choices` in
        order; if choices run out with a decision open, return so the test can inspect it)."""
        queue = list(choices)
        for _ in range(max_steps):
            if self.state.turn_won is not None:
                return
            if self.pending is not None or self.state.active_mana_subdecision is not None:
                if self.paying():
                    self.pay()
                    continue
                if not queue:
                    return
                self.choose(queue.pop(0))
                continue
            if not self.state.stack and not self.state.trigger_queue and not self.state.players[0].trigger_queue \
                    and not self.state.players[1].trigger_queue:
                if queue:
                    raise AssertionError(f"stack empty but choices left over: {queue}")
                return
            self._send(None)
        raise AssertionError("resolve() did not converge")

    # ---------- reading the board ----------
    def perm(self, name, seat_idx=0, n=0):
        hits = [p for p in self.state.players[seat_idx].battlefield if p.card_def.name == name]
        return hits[n] if len(hits) > n else None

    def opp_perm(self, name, n=0):
        return self.perm(name, 1, n)

    def perms(self, name, seat_idx=0):
        return [p for p in self.state.players[seat_idx].battlefield if p.card_def.name == name]

    def gy_names(self, seat_idx=0):
        return [c.name for c in self.state.players[seat_idx].graveyard]

    def gy_card(self, name, seat_idx=0):
        return next(c for c in self.state.players[seat_idx].graveyard if c.name == name)

    def hand_names(self, seat_idx=0):
        return [c.name for c in self.state.players[seat_idx].hand]

    def exile_names(self, seat_idx=0):
        return [(e[0].name if isinstance(e, tuple) else e.name) for e in self.state.players[seat_idx].exile]

    def lib_names(self, seat_idx=0):
        return [c.name for c in self.state.players[seat_idx].library]

    def stack_names(self):
        return [e["card_def"].name for e in self.state.stack]

    def spy_shuffles(self):
        """From here on, record the size of each list the game shuffles (its library, in the tests that use this);
        returns that record."""
        record, real = [], self.state.rng.shuffle

        def spy(cards):
            record.append(len(cards))
            real(cards)
        self.state.rng.shuffle = spy
        return record

    def power(self, p):
        return game.permanent_power(self.state, p)

    def toughness(self, p):
        return game.permanent_toughness(self.state, p)

    def has_kw(self, p, kw):
        return game.has_keyword(self.state, p, kw)

    def give_turn_to(self, idx, phase=Phase.MAIN1):
        """Hand the turn to `idx` (no untap/draw): for checking 'only on your turn' and opponent-turn timing."""
        assert not self.state.stack and self.pending is None
        self.state.active_idx = self.state.turn_player_idx = idx
        self.state.phase = phase
        self._start_round()

    def start_turn(self, idx):
        """Begin `idx`'s next turn the way the turn loop does (turn_start bookkeeping), then enter its untap step."""
        from game.turn import start_turn
        assert not self.state.stack and self.pending is None
        self.state.active_idx = idx
        start_turn(self.state)
        self.enter_phase(Phase.UNTAP)

    def enter_phase(self, phase):
        """Move to `phase` the way the turn loop does: run its turn-based action (untap, upkeep triggers, draw, ...),
        then open its priority round. A combat damage step's action may stop at the attacking player's division of
        damage (game.turn._combat_damage_step_gen); answer it with pick/do."""
        from game.turn import _PHASE_AUTO_EFFECTS
        assert not self.state.stack and self.pending is None
        self.state.phase = phase
        if phase in (Phase.FIRST_STRIKE_DAMAGE, Phase.COMBAT_DAMAGE):
            self.combat_damage(first_strike=phase is Phase.FIRST_STRIKE_DAMAGE, then_priority=True)
            return
        auto = _PHASE_AUTO_EFFECTS.get(phase)
        if auto is not None:
            auto(self.state)
        self._start_round()

    def set_phase(self, phase):
        assert not self.state.stack and self.pending is None
        self.state.phase = phase
        self._start_round()

    def play_turn(self):
        """Begin the active seat's next turn in the engine's own turn loop (game.turn._run_turn_gen, combat on), from
        its untap step; returns at its first decision. do/pick/pass_ then answer the turn's decisions in order, and
        round_over is True once the turn has ended."""
        from game.turn import _run_turn_gen
        self._start_step(lambda s: _run_turn_gen(s, combat_enabled=True))

    def declare_attackers(self):
        """The turn player declares attackers through the engine's own step (game.turn._declare_attackers_gen);
        returns at its first decision, or once it's over."""
        from game.turn import _declare_attackers_gen
        self._start_step(_declare_attackers_gen)

    def declare_blockers(self):
        """With the turn player's `attackers` set, the other player declares blockers through the engine's own step
        (game.turn._declare_blockers_gen); returns at its first decision, or once the step is over."""
        from game.turn import _declare_blockers_gen
        self._start_step(_declare_blockers_gen)

    def combat_damage(self, first_strike=False, then_priority=False):
        """With `attackers` and `blocked_by` set, a combat damage step's turn-based action through the engine's own step
        (game.turn._combat_damage_step_gen): the turn player divides each blocked attacker's damage that is theirs to
        divide, then the damage is dealt; with then_priority, the step's priority round follows. Returns at the first
        decision, or once it's over."""
        from game.turn import _combat_damage_step_gen

        def step(state):
            yield from _combat_damage_step_gen(state, first_strike)
            if then_priority:
                yield from _run_priority_round_gen(state)
        self._start_step(step)

    def _start_step(self, step_gen):
        assert not self.state.stack and self.pending is None
        self._gen = step_gen(self.state)
        self.round_over = False
        try:
            next(self._gen)
        except StopIteration:
            self.round_over = True

    def as_opponent_priority(self):
        """With something on the stack, pass once so the opponent holds priority (to respond)."""
        assert self.state.active_idx == 0
        self.pass_()
        assert self.state.active_idx == 1


def instance_in(zone, name):
    return next(c for c in zone if (c.name if isinstance(c, CardInstance) else c.name) == name)
