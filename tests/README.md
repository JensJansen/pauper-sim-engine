# Tests

Two tiers, each a folder. Unit tests mirror `src/`; components are named for the subsystem they stress.

| Tier | What it is | Where |
|---|---|---|
| **Unit** | One card, function or rule, with fabricated inputs. Deterministic. | `tests/unit/` (`unit/game/catalog/…`, `unit/game/effects/…`, `unit/drl_env/…`) |
| **Component** | A subsystem tested against its *contract* over real games: independent oracles, invariance checks, coverage gates, exhaustive searches, planted bugs. | `tests/component/<name>/` (today: `action_space`, `state_integrity`, `determinism`, `record`) |
| **Oracle** (opt-in) | Every card against its Scryfall oracle text: castable with resources and targets, not castable without, and the result on resolution. Skipped unless `--run-oracle` is given. Known deviations are failing tests marked `deviation("D-xx")`, listed in `tests/oracle/REPORT.md`. | `tests/oracle/` |

The tier marker (`unit` / `component`) is applied automatically from the folder, so `pytest -m unit` and
`pytest tests/unit` are the same.

```
pip install -r requirements.txt && pip install -e .
pytest tests/unit                          # seconds
pytest tests/component/action_space        # the action-space component
pytest tests/component/state_integrity     # whole-game invariants over real self-play
pytest tests/component/determinism         # same seed + actions => same game, state for state
pytest tests/component/record              # the public game record: who sees what, completeness, per-card events
pytest tests                               # everything but the oracle suite
pytest tests --run-oracle                  # every tier, the deviation tests' expected failures included
pytest tests --run-oracle -m "not deviation"  # every test that should pass (about 9 minutes)
pytest tests/oracle --run-oracle           # per-card oracle conformance (opt-in; -m "not deviation" for the conformance part only)
python tests/support/mutation_sweep.py action_space   # plant deliberate bugs, report any the suite misses
```

## Policies
- **No push gate** (owner, 2026-12-24): tests are run by hand, when a change calls for them. Lint still gates commits
  (`.githooks/pre-commit`); enable it once per clone with `git config core.hooksPath .githooks`.
- **Golden pins need the owner's sign-off.** A pin failing means either an accident or a deliberate change that invalidates
  something downstream. Regenerating one is a deliberate, reviewed act, never a way to make a red test green. (The
  action-table row-order pin guards trained checkpoints, so it lives in the *parent* repo, next to the checkpoints:
  `tests/component/action_space/test_action_table_order.py` there.)
- **Planted-bug lists are maintained together.** Each component keeps `mutations.py`: deliberate bugs, planted one at a time
  in a scratch copy of `src/` (the real tree is never touched). A surviving mutation is a hole in that component's tests.
  When behavior changes, add the mutation that guards it.

## No policy network here
Nothing in this repo imports the policy stack. Tests that need to play real games use the engine-native agents in
`support/agents.py`:
- `FirstLegalAgent` -- always the lowest-index legal action; fully deterministic, for tests that need consistency.
  It can fail to make progress (a repeatable legal action can be first forever), so use a turn horizon.
- `SeededRandomAgent(seed)` -- uniform over legal actions from its own `random.Random`, so a seed replays exactly. The
  action-space corpus uses it.

## Test data (`tests/data/`)
- `decks/coverage_*.txt` -- **fabricated** decks that together contain every implemented card (`tests/unit/test_decks.py`
  fails when a new card is not in one). The action-space suite plays these. They hold one copy of each nonland card.
- `*.txt`, `league_decks.json` -- a **frozen copy** of the main repo's league decklists, for regression tests that were
  written against specific real decks (Tron's filters, Spy, DFC faces), and for the state-integrity corpus's real-deck pass
  (`support.pool.real_deck_files`: only 4-ofs put two copies of a spell in one game). A snapshot: it does not track the
  main repo.

## Shared infrastructure: `tests/support/`
`paths`, `fixtures` (cwd = `src/`), `pool` (the deck pools -- coverage and real -- + fixed tables), `agents` (the decision builder and agents above),
`action_corpus` (seeded random-legal self-play with an on-decision hook, compared against `action_oracle`, an independent
rules oracle; `record=True` turns the public game record on), `fingerprint` (deep identity-canonical state fingerprint;
the event log, the record and its open-payment bookkeeping are logging, left out), `fork` (throw-away forks of live
positions), `search` (exhaustive search over mask-legal move sequences), `cache` (corpus cache keys: a hash of all of
`src/`, the decks and the corpus/oracle code), `record_check` (the record corpus: each seat's rebuild, the leak check,
the triggered check and the reasons and choices emitted, over self-play), `record_scenes` (the record's per-card
scenarios: a board, the action rows, the expected events and each seat's view of them), `mutation_sweep`. Board
builders for hand-made positions are `game.scenario`.
