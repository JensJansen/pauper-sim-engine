# Oracle suite: report

The per-card oracle-conformance suite (`tests/oracle/`, opt-in: `pytest tests/oracle --run-oracle`). Oracle text comes
from the Scryfall snapshot `data/scryfall_oracle.json` (fetched 2026-12-23; all 141 engine cards matched). A deviation
found by a test gets the next free id (D-47 onward) and a row under "Open deviations". Its tests are marked
`@pytest.mark.deviation("D-xx")`. They **fail** while the engine deviates (owner's call, 2026-12-23), and the failure
output names the id. When the engine is fixed, the row and the mark go. `-m "not deviation"` runs only the conformance
tests; `-m deviation` runs only the deviations.

**Status (2026-12-23):** every card is covered, plus its tokens. 1376 passed, 7 skipped (the authorized deviations
below), 0 failed.

## Open deviations

None.

## Authorized deviations the suite accommodates

Each is marked `AUTHORIZED SIMPLIFICATION` at the code that implements it.

| ID | What | Where |
|---|---|---|
| D-41 | Mana abilities are legal while a non-payment resolution decision is pending in the active player's main phase (605.3a allows them only with priority or during a payment). Owner, 2026-12-23. | `drl_env/_actions_mana.py::_mana_timing_legal`; the test `test_white_multi::test_no_mana_abilities_during_a_resolution_decision` is skipped |
| I-05 | A player who draws from an empty library loses at once, mid-effect, not at the next state-based check (704.5b). Two players decking in one effect is not the draw 104.4a would make it: the first to draw loses. Owner, 2026-12-23. | `PlayerState.draw` |
| — | Hybrid costs played as one colour: Slippery Bogle {G/U} as {G}, Abandon Attachments {1}{U/R} as {1}{U}, Burning-Tree Emissary {R/G}{R/G} as {R}{R}. Owner, 2026-07-31. Burning-Tree Emissary also adds {R}{R}, not {R}{G} (2026-08-02). | the catalog files; `test_characteristics.AUTHORIZED` (6 skipped tests) |

## History

The suite found D-01 to D-46. All of them except the authorized D-41 were fixed on 2026-12-23 on the branch
`oracle-fixes`. The full record is `git show 2d37f86:tests/oracle/REPORT.md`. For each deviation it gives the oracle
text, the engine's old behavior, the fix and its tests. It also holds the owner's answers to Q-01 to Q-05, and the
main-repo follow-ups I-01 to I-11, all done.
