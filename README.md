# pauper-sim-engine

The rules engine of the [pauper_sim](https://github.com/JensJansen/pauper-sim) Magic: the Gathering subset simulator:
the card catalog, the turn/priority/stack loop, and the legal-action table + mask layer a policy plays through.
It has **no ML dependencies** (numpy only) and is consumed by the main repo as a git submodule (`engine/`,
`pip install -e engine`). Importing is unchanged: `import game`, `import drl_env`.

**Rules faithfulness is the highest-priority standing rule here** -- see [CLAUDE.md](CLAUDE.md).

## Layout

```
src/
  game/                    The engine (package). Zero ML deps.
    cards.py                 EffectId / CardType / CardDef -- the card data model.
    state.py                 PlayerState + GameState: zones, turn/stack bookkeeping.
    record.py                The public game record: plain-data events, and who sees what (seat_view).
    turn.py                  Phase/Speed enums; priority rounds; mulligan; the turn loop;
                             game_coroutine + run_multiplayer_game.
    mana.py                  Cast-then-pay mana (CR 601.2): plan_payment checks affordability;
                             the agent makes every tap.
    decklist.py              Parse decklist files against CARD_DEFS.
    registry.py              Union of every color catalog -> CARD_DEFS + EFFECT_REGISTRY.
    scenario.py              Hand-built board states for tests (shared with the policy repo's tests).
    catalog/                 Card definitions by color.
    effects/                 Generic effect plumbing: casting, combat, stack + triggers,
                             state_based (SBAs + cleanup), stats, tokens, win_check,
                             madness_and_plot, undercity, shared.
    resolution/              Multi-step decisions made one action at a time: _core (begin/complete
                             state machine) + one handlers_<kind> module per category.
  drl_env/                 Action-table / legal-mask machinery, re-exported flat via __init__.py:
    _actions_common.py       Shared sentinel + hand-count helper.
    _actions_cast.py         Play land / Cast (modal/X/Delve) / Activate / Forestcycle.
    _actions_cast_altzone.py Casting from non-hand zones or alt costs: Flashback, Escape, Plot, Omen, Prototype.
    _actions_combat.py       Attack / Done attacking / Assign Blocker / Done blocking / trample row.
    _actions_resolution.py   Generic pending-resolution dispatch (Pass, by-name choices, permanent targeting, mana spend).
    _actions_mana.py         Mana-ability/extra-cost/filter legal/execute pairs.
    _actions_table.py        build_action_table + legal_action_mask.
    _seat.py                 Per-seat helpers.
    action_bridge.py         The fixed-table / pointer split of the action space: build_fixed_action_table,
                             pointer_legal_mask / execute_pointer_choice / any_pointer_legal / pointer_kind,
                             pointer_identities (what a pointer can address), TOKEN_DEFS.
tests/                     unit/ + component/ + support/ + data/ -- see tests/README.md.
```

The only things this repo knows about its consumer are in comments: the policy repo's `rl.model.*` modules index the
action table (row order is load-bearing -- see below) and build the observation the pointer head points into.

**Row order is load-bearing.** A policy's action head has one logit per fixed-table row, so reordering or inserting rows
silently scrambles every saved checkpoint. The pin that guards it (`action_table_snapshot.json`, over the real league
decks) lives in the **parent repo's** tests; a change here that alters any table's row order or labels will fail it and needs
the owner's sign-off.

## The game engine (`src/game/`)

Self-contained, no ML dependency.

- **Turn structure & priority.** Full phase sequence (untap, upkeep, draw,
  main1, beginning of combat, declare-attackers, declare-blockers,
  first-strike damage, combat-damage, end of combat, main2, end) with real
  priority rounds. The declarations of attackers and blockers are
  turn-based actions made before their step's priority (508.1, 509.1); the
  first-strike damage step comes only when an attacking or blocking
  creature has first strike (510.4); with no attacker declared, the
  declare-blockers and both combat damage steps are skipped (508.8), and
  every creature leaves combat as the end of combat step ends (511.3).
- **The stack & triggers.** Spells/abilities go on the stack and resolve;
  triggers queue and get promoted to the stack. State-based actions are
  checked, and triggers put on the stack, only when a player would receive
  priority (704.3, 603.3): never partway through a resolution (D-85) or a
  mana ability (D-87).
- **Combat.** Attackers/blockers, summoning sickness, per-permanent
  identity, gang-blocking, menace, first strike (its own combat damage
  step, with its triggers and priority, 510.4), and removal from combat
  (506.4); a blocked creature stays blocked even if every blocker dies
  (509.1h).
- **Mana — cast then pay (CR 601.2).** See below.
- **Card mechanics.** Madness, plot, flashback, auras/bestow, scry/surveil,
  fetch/search, initiative/Undercity, mulligans, token generation (Blood,
  Robot, Warrior, Eldrazi Spawn, Food, Clue, Treasure, and more),
  affinity/delve/escape cost reduction, state-based actions, decking out,
  life-total win checks.
- **Game end.** A life total at 0 or less, or decking out, ends the game:
  `state.turn_won` is set and `game.turn` asks no one for anything further and
  resolves nothing further (it finishes the effect that decided the game, then
  stops). One effect taking both players to 0 is a draw (`state.winner` None,
  `state.is_draw` True).

> **AUTHORIZED SIMPLIFICATION, D-73** (owner-approved 2026-11-16). The game ends as
> soon as the effect that took a life total to 0 has finished resolving, not
> at the next state-based-action check (704.5a), so a later
> trigger or effect cannot bring it back above 0 first (a gain within the same
> effect still counts: Vampire's Kiss on yourself at 2 life); the first player to reach 0 loses unless the same
> effect also takes the other player to 0 (a draw, 104.4a). A combat damage
> step is one such effect: its damage and lifelink gains are all applied
> before the check (510.2, 702.15b).

### Mana: cast then pay

Real Magic announces a spell, settles modes/X/targets, determines total cost
(601.2f), then activates mana abilities (601.2g) and pays (601.2h). Every
affordability gate is `game.plan_payment(state, cost) is not None` — could
the floating pool plus whatever's still tappable cover this? The agent makes
every tap; the solver only decides whether a cost is payable.

**Exact solver**, via the deficiency form of Hall's theorem: payable iff
there are at least as many mana units as pips, and for every subset of
colours demanded, at least that many units can produce one of them. At most
six colours can be demanded, so the subset sweep is <=63 iterations. A mana
filter (Conduit Pylons, Barrels of Blasting Jelly, Chromatic Star: "{1}: Add
one mana of any colour") is a mana ability too, so it counts: the solver tries
each filter unused or used on each distinct input (`game.mana.Filter`).
Saruli Caretaker ("{T}, Tap an untapped creature you control: Add one mana of
any colour") counts the same way: the solver tries each Saruli unused or
tapping each creature it may tap, which loses that creature's own mana
(`game.mana.Convert`).

**Stranding invariant** (AUTHORIZED SIMPLIFICATION D-77). A payment can't be abandoned, so any action taken
mid-payment that reduces available mana is gated on the payment surviving
it. A dual-colour source counts as one unit until tapped, so tapping it for
the wrong colour can strand a payment; filters and cost-paid mana sources
(e.g. Saruli Caretaker) are handled the same way. `begin_pay_cost` asserts
the invariant itself. An activated ability with {T} in its cost (Tocasia's
Dig Site's "{3}, {T}") reserves its own permanent for the payment
(`begin_pay_cost(..., reserved=...)`): it can't also tap for mana toward the
{3} (601.2h), and the ability is legal only if the rest pays without it.

**Order of a cast** (`game.effects.stack.begin_cast`): the mode / X / copy
choice, then the targets (601.2c), then the mana payment, then any non-mana
cost — a sacrifice, life, an exile from the graveyard (601.2h; a card records
it with `add_cast_cost`) — and only then does the spell go on the stack and
count as cast (601.2i, "whenever you cast" triggers). Mana comes before a
sacrifice, so the land that tapped for Crop Rotation may be the one it
sacrifices. An activated ability follows the same order (602.2b,
`game.effects.stack.begin_activation`): the copy, then its targets, then the
mana, then its non-mana cost (`add_cast_cost`), and only then the stack — so
Makeshift Munitions may sacrifice its own target, and then fizzles (608.2b).

Mana abilities are illegal for the whole of an in-flight cast or activation
outside its own mana payment (no player receives priority during 601.2).

> **AUTHORIZED SIMPLIFICATION** (D-75; owner-approved 2026-08-17). Speculative
> floating — a mana ability activated with no payment open — is restricted
> to the active player's own main phase, instead of any priority window as
> in real Magic. Low cost in practice: holding mana up just means leaving
> lands untapped, and paying for an instant on the opponent's turn goes
> through the payment window anyway.

> **AUTHORIZED SIMPLIFICATION** (D-41; owner-approved 2026-12-23). In that main
> phase a mana ability is also legal while a resolving spell or ability waits
> on a non-payment decision (a scry, a search, Rakdos Carnarium's
> return-a-land choice); real Magic gives no window during a resolution
> (605.3a).

### The public game record (`game.record`)

`state.record_log` is the whole game as its players could know it, in order: casts and activations with their
targets, modes and X, what paid for them, resolutions, zone moves, draws, reveals and looks, attacks, blocks, damage,
life, counters and other board changes, choices, mulligans, shuffles, turns, passes and phases. It is off by default
(`None`); `record_log=[]` in `new_multiplayer_game_state` or `run_multiplayer_game` turns it on. It is pure logging:
with it off, play, the `event_log`, the action tables and the observation are what they were without it, and a game
plays the same with it on.

- **One writer**, `GameState.record_event(kind, **fields)`, a no-op while the record is off. Card code passes raw
  objects (a `Permanent`, `CardDef`, `CardInstance` or `PlayerState`) and `game.record` stores plain data: a
  permanent is (the name it entered with, slot, owner), a target `("player", idx)`, `("perm", name, slot, owner)`,
  `("card", name, owner, zone)` or `("stack", name, controller, slot)`. A method is invisible to the policy repo's
  card-behaviour features (`rl/model/card_behavior.py` walks module functions), so card code may call it, but
  adds no other name and no small int literal for it (a library's top is the string `"top"`).
- **Kinds, fields, reasons, choices.** Every event has `kind`, `turn`, `phase` and `tp` (the turn player's index).
  `record.KINDS` lists the kinds, `record.py`'s docstring each kind's fields, `record.REASONS` every reason and
  `record.CHOICES` every choice event's `what`, the public "may" decisions made as something resolves among them
  (value True or False); the policy repo's tokenizer (`src/rl/model/record_tokens.py`) reads all three. An ability
  event names its source permanent's slot (None when the source is no permanent: an Undercity room, a cast trigger).
  Every target is in its cast or ability event as it is chosen, a forced "target opponent" included. Events follow
  the rules' order where the engine's differs: a found card moves before its library is shuffled, Land Grant's cost
  reveal comes before its cast, a mulligan's choice before its hand goes back, and a fizzled spell goes to its
  graveyard with reason `fizzle`.
- **Who sees what** (owner, 2026-12-24; game behaviour under the mandate) is `record.seat_view(event, seat)`. A move
  names its card to a player only when it goes to or from a public zone (the battlefield, a graveyard, exile, the
  stack, or nowhere: a token made or gone), when the card is revealed, or when the player owns it; counts and library
  positions are public. A look's cards show to the looker only. Everything else is public.
- **Board changes.** At each state-based-action check the record diffs every permanent's board state (power,
  toughness, keywords, counters, attachment, goad, skipping its untap) against the last it stored, and stores a
  `stats` event for each that changed. An Aura's keywords leave out the ones it grants (Rancor's trample).
- **Payments fold into what they pay for** (owner, 2026-12-25). A cast or ability event's `paid_with` is exactly
  what paid for it, sorted, from the start of its casting or activation (`begin_cast`, `begin_activation`, or a
  payment `drl_env` opens itself) to its `push_to_stack`: every permanent whose mana ability made mana the payment
  spent, whether that tapped it, sacrificed it or neither (Wall of Roots' counter, Barrels of Blasting Jelly's
  filter), with what that ability's own cost tapped or sacrificed (Saruli Caretaker's creature, a Chromatic Star) and
  what made the mana a filter turned into the mana spent; and every permanent that paid a cost of its own: a {T}, a
  sacrifice, a return or exile (Quirion Ranger's Forest, Relic of Progenitus), a tap another's cost made (Pinnacle
  Kill-Ship's Station). Mana is fungible, so the mana spent is taken to be the earliest of its color that the
  payment's mana abilities made (`GameState.record_spend` tells the record each pip spent); mana floated before the
  payment began may pay too but is never listed, and a mana ability the payment spent none of (its mana floats) is a
  `mana` event. What a `paid_with` lists gets no event of its own, except that a permanent that left keeps its move
  and a tap another's cost made its `tap`, reason `cost`; a `paid_with` doesn't say which mana a source made.
  Everything recorded while a payment is open is stored as it closes, in order, just before the event it paid for.
  A payment asked for while something resolves (`pay_unless`: Spell Pierce, ward) is a `choice` event, `what="pay"`, value True
  with its `paid_with`, or False with `paid_with` empty, the mana abilities activated while it was asked recorded
  before it, in order, as outside a payment; a Plot's payment folds into its move. Outside a payment a mana ability
  is a `mana` event (D-75's floating mana) and an effect's tap or untap a `tap` event.
- **Bookkeeping, never game state:** `state.record_payment` (the open payment and the events it holds; always `None`
  with the record off; a priority round's casting backstop closes one left open, unpaid) and
  the flag `_record_snapshot` (the last board state stored), like the event log's `_logged_pt`. A comparison of two
  states skips them.

The engine tolerates a no-opponent (1-player) configuration for card-level
unit tests, but the active surface, and everything the DRL system drives,
is 2-player (the policy repo's DRL pipeline is 2-player only).

---

---

## Setup

```
pip install -r requirements.txt     # numpy, pytest, ruff
pip install -e .                    # makes `import game, drl_env` work from anywhere (a plain `pytest` from the root works without it)
git config core.hooksPath .githooks # pre-commit: ruff. No push hook: tests are run by hand (owner, 2026-12-24)
```

## Tests and lint

See [tests/README.md](tests/README.md). `pytest tests/unit` is seconds; `pytest tests/component` is the action-space suite
(corpus of seeded random-legal games over the coverage decks, an independent rules oracle, exhaustive searches), the
state-integrity suite (whole-state invariants over the same self-play, plus the real 4-of decks), the determinism suite
(same seed and actions, same game) and the record suite (the public game record: who sees what, completeness, per-card
events).
`ruff check src tests` must report "All checks passed!" (bug-finding and dead-code rules only; config in `pyproject.toml`).
