# Component: state integrity (whole-game invariants)

**Contract.** Whatever the cards did, at every decision of every real game the position is *sane*: cards are in one place
and never duplicated or lost, pools and counters are non-negative, Auras enchant something that is still there, combat refers to
creatures that exist, state-based actions are done whenever a player could act, and the engine's own `casting_depth`
bookkeeping is not left dangling. These are facts the rules guarantee, checked by code that shares nothing with the engine's
own bookkeeping (`support/invariants.py` reads raw state only).

| File | What it establishes |
|---|---|
| `support/invariants.py` | `check(state, baseline)` -> `[(invariant_id, message)]`; ids in `IDS` |
| `test_i1_invariants.py` | one test per invariant over random-legal self-play: every ordered pair of the coverage decks, plus one game per ordered pair of the real 4-of decks in `tests/data` (the coverage decks hold one copy of each nonland card, so only these put two copies of a spell in a game); a **coverage gate** that the corpus actually contains Auras, attackers, blocks, tokens, same-named permanents, two copies of a nonland card in a hand, stack entries, pools, counters, damage, 25+ pending kinds |
| `test_i2_checker_and_findings.py` | the checker itself: a hand-built position that breaks each invariant must fire it (a checker that never fires proves nothing);  |

**Findings (all fixed; the invariants keep them fixed).**
- **F-04** `casting_depth` leaked after a Map's explore and Plot: they opened their payment as a cast but never reached `push_to_stack`.
  Plot is not a cast, so it pays with `counts_as_cast=False`. An activated ability counts once, from `begin_activation` to its push
  (602.2b, D-47), and cycling counts while it pays: its resolve pushes the ability, which ends the count.
- **F-05** an Aura outlived a non-creature permanent it enchanted (Crop Rotation sacrificing an enchanted land). 704.5m is now a state-based
  action: `state_based.orphan_unattached_auras`, run by `check_state_based_actions` and on creature death.
- **F-06** Maelstrom Colossus was in the graveyard AND on the battlefield after resolving; its cascade no longer discards the resolving spell.
- **D-53, D-54** (2026-12-24) a permanent spell resolving, or a spell countered, took a second copy out of its controller's hand,
  and **D-56, D-57** a transformed Delver and a Ward-countered ability lost or duplicated a card. Only real decks hold the second
  copy, and conservation then checked only duplicates; it is now exact at priority (below), over real decks too.

**Conservation.** Each seat's real cards (tokens excluded) across its zones and its spells on the stack never exceed the deck's
count, and at priority (no choice open, no cast in flight) never fall short of it: no card leaves the game (an exiled card is in
exile, an expired impulse card too, D-60). Mid-choice a card a scry is looking at, or one cast from another zone, is briefly in
none of them, so a shortfall is not checked then.

**Cost.** ~1.5 min to build the corpus, then cached on disk (`support.cache`). Knob: `INTEGRITY_GAMES` (coverage-deck games per
ordered pair, default 3).
