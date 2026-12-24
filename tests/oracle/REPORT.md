# Oracle suite: report

The per-card oracle-conformance suite (`tests/oracle/`, opt-in: `pytest tests/oracle --run-oracle`). Oracle text comes
from the Scryfall snapshot `data/scryfall_oracle.json` (fetched 2026-12-23; all 141 engine cards matched). A deviation
gets the next free id (D-53 onward) and a row under "Open deviations". Its tests are marked
`@pytest.mark.deviation("D-xx")`. They **fail** while the engine deviates (owner's call, 2026-12-23), and the failure
output names the id. When the engine is fixed, the row and the mark go. `-m "not deviation"` runs only the conformance
tests; `-m deviation` runs only the deviations.

**Status (2026-12-24):** every card is covered, plus its tokens. 1388 passed, 7 skipped (the authorized deviations
below), 0 failed. D-50 has no test yet: nothing in the engine can show it until revealed-card memory exists.

## Open deviations

| ID | What | Rule | Engine | Tests |
|---|---|---|---|---|
| D-50 | Land Grant's two reveals show the opponent nothing: the hand revealed for the alternative cost, and the Forest card found. | 701.20a: a revealed card is shown to all players. | the reveals are no-ops, and the observation keeps no memory of a revealed card. Found 2026-12-23 in the comment review. **Owner, 2026-12-24: build revealed-card memory** (in progress). The same gap likely covers the other tutors that reveal the card they find, and cards put into a hand from a public zone. | none yet |

## Authorized deviations the suite accommodates

Each is marked `AUTHORIZED SIMPLIFICATION` at the code that implements it.

| ID | What | Where |
|---|---|---|
| D-41 | Mana abilities are legal while a non-payment resolution decision is pending in the active player's main phase (605.3a allows them only with priority or during a payment). Owner, 2026-12-23. | `drl_env/_actions_mana.py::_mana_timing_legal`; the test `test_white_multi::test_no_mana_abilities_during_a_resolution_decision` is skipped |
| D-51 | Cast Down may target a legendary creature: supertypes aren't modeled, so "nonlegendary" isn't checked. No legendary card is in the pool, so no game can see it. Owner, 2026-12-24: authorized until a legendary card joins the pool. | `black_cards.cast_cast_down` |
| I-05 | A player who draws from an empty library loses at once, mid-effect, not at the next state-based check (704.5b). Two players decking in one effect is not the draw 104.4a would make it: the first to draw loses. Owner, 2026-12-23. | `PlayerState.draw` |
| — | Hybrid costs played as one colour: Slippery Bogle {G/U} as {G}, Abandon Attachments {1}{U/R} as {1}{U}, Burning-Tree Emissary {R/G}{R/G} as {R}{R}. Owner, 2026-07-31. Burning-Tree Emissary also adds {R}{R}, not {R}{G} (2026-08-02). | the catalog files; `test_characteristics.AUTHORIZED` (6 skipped tests) |

## History

The suite found D-01 to D-46. All of them except the authorized D-41 were fixed on 2026-12-23 on the branch
`oracle-fixes`. The full record is `git show 2d37f86:tests/oracle/REPORT.md`. For each deviation it gives the oracle
text, the engine's old behavior, the fix and its tests. It also holds the owner's answers to Q-01 to Q-05, and the
main-repo follow-ups I-01 to I-11, all done.

D-47 to D-49 were found in the 2026-12-23 cleanup review and fixed on the branch `cleanup-2026-12`:

| ID | Fix |
|---|---|
| D-47 | An activated ability's targets come before its costs (602.2b runs 601.2b-h): `game.effects.stack.begin_activation` opens it, the card's resolve picks the targets and records its non-mana cost with `add_cast_cost`, and the push pays the mana, then that cost. Makeshift Munitions may sacrifice its own target (608.2b); its {1} moved to the cost_key path, its fodder to `cost_legal`. Cycling counts as casting while it pays. Tests: `test_cast_order` (activated), `test_i2_checker_and_findings` |
| D-48 | A spell's whole castability gate (its target check included) was kept payable through its mana, so a source that was also its only target could not tap. Now only the non-mana cost's precondition (`cost_legal`) is. Test: `tests/unit/drl_env/test_sac_cost_taps.py` |
| D-49 | Utopia Sprawl could not be cast with only an opponent's Forest to enchant. Test: `test_green::test_utopia_sprawl_may_enchant_an_opponents_forest` |
| D-52 | Pinnacle Kill-Ship's station read the tapped creature's power as it was tapped (Q-05's answer) and added a negative power. Wizards' Edge of Eternities release notes: the power as the ability resolves, last-known if the creature has left, and no counters for a negative power. The owner chose the release notes on 2026-12-24 (Q-06). Tests: `test_colorless::test_pinnacle_kill_ship_station_*` |
