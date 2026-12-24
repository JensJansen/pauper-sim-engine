# Oracle suite: report

The per-card oracle-conformance suite (`tests/oracle/`, opt-in: `pytest tests/oracle --run-oracle`). Oracle text comes
from the Scryfall snapshot `data/scryfall_oracle.json` (fetched 2026-12-23; all 141 engine cards matched). A deviation
gets the next free id (D-75 onward) and a row under "Open deviations", or under "Unauthorized deviations" once the
owner puts it in that class (CLAUDE.md). Its tests are marked
`@pytest.mark.deviation("D-xx")`. They **fail** while the engine deviates (owner's call, 2026-12-23), and the failure
output names the id. So does the test of an authorized deviation: it tests the real rule, and fails by design (owner,
2026-12-24). I-05 never gets one: the owner made it the engine's law. When the engine is fixed, the row and the mark go. `-m "not deviation"` runs only the conformance tests;
`-m deviation` runs only the deviations.

**Status (2026-12-24):** every card is covered, plus its tokens. 1416 passed, 8 failed by design (the
authorized D-41, D-63 and D-71 below). The open D-50 has no test yet: nothing in the engine can show it until revealed-card memory exists.
Nor have the authorized D-51 and D-62: no card in the pool can show them. Nor will I-05: it is the engine's law. The
unauthorized D-72's test lives in pauper_sim, whose encoder it concerns. Since that run: the unauthorized D-74's test
was added, failing by design; the authorized D-73 has no test of the real rule yet, since the one case in the pool
found to show it, combat damage with a lifelink blocker, the owner ruled a separate deviation (D-74).

## Open deviations

| ID | What | Rule | Engine | Tests |
|---|---|---|---|---|
| D-50 | Land Grant's two reveals show the opponent nothing: the hand revealed for the alternative cost, and the Forest card found. | 701.20a: a revealed card is shown to all players. | the reveals are no-ops, and the observation keeps no memory of a revealed card. Found 2026-12-23 in the comment review. **Owner, 2026-12-24: build revealed-card memory**; then, the same day, tabled for a longer discussion of what the opponent should still believe after a card leaves a hand face down, and whether known library positions count too. The same gap likely covers the other tutors that reveal the card they find, and cards put into a hand from a public zone. **Owner, 2026-12-24, both answered**, after a survey of every hand and library move: a card that leaves a hand face down tells the opponent nothing of which card it was, so tracking a card it saw enter a hand is the agent's job (an Island found, then Brainstormed back: the opponent learns of the Island found, the Brainstorm, and two cards put on top, not which); a library move's count and position are public, its cards' identities not, unless revealed. The memory record (pauper_sim `docs/PLAN.md`, section 4, item 2) settles D-50. | none yet |

## Unauthorized deviations

Known and highly unimpactful, but left in place because fixing them would make the active agents' training stale. All
are fixed together between experiments, at a point the owner chooses (the owner's definition and timing, 2026-12-24, in
CLAUDE.md). Each is marked
`UNAUTHORIZED DEVIATION` at its code.

| ID | What | Where |
|---|---|---|
| D-72 | When Lead the Stampede shows its caster the top five cards, the agent's input leaves them out. Its Keep and Bottom actions name no card, so the agent can tell only whether the card on offer is a creature (Keep is legal only then), never which one, though a player sees every card they look at. Found 2026-12-24 in the survey of who sees what. Owner, 2026-12-24: an unauthorized deviation. | pauper_sim's encoder, `src/rl/model/features.py::build_token_set`: its "revealed" groups cover scry, surveil, Ponder and tuck, not `select_to_hand`. The comment is there. The test `tests/unit/rl/model/test_features.py::test_lead_the_stampede_shows_its_caster_the_cards` (pauper_sim) fails by design |
| D-74 | A combat damage step is one simultaneous event (510.2), and a lifelink source's damage gains its controller life as part of it (702.15b), so the defending player loses only if the whole event leaves them at 0 or less (704.5a). The engine applies the defender's damage in parts (the unblocked total, then each blocked pair's trample overflow) with the end-of-game check after each, so a lifelink blocker's gain from later in the same event comes after the defender has already lost. In the four-deck league, dmir_terror's Unexpected Fangs on a blocker reaches it. Found 2026-12-24 while giving the game-end simplification its id (D-73). Owner, 2026-12-24: an unauthorized deviation, not part of D-73. | `game/effects/combat.py::combat_damage_step`; the comment is there. The test `test_black::test_a_fangs_lifelink_blocker_gains_its_life_in_the_same_combat_damage_event` fails by design |

## Authorized deviations the suite accommodates

Each is marked `AUTHORIZED SIMPLIFICATION` at the code that implements it.

| ID | What | Where |
|---|---|---|
| D-41 | Mana abilities are legal while a non-payment resolution decision is pending in the active player's main phase (605.3a allows them only with priority or during a payment). Owner, 2026-12-23. | `drl_env/_actions_mana.py::_mana_timing_legal`; the test `test_white_multi::test_no_mana_abilities_during_a_resolution_decision` fails by design |
| D-51 | Cast Down may target a legendary creature: supertypes aren't modeled, so "nonlegendary" isn't checked. No legendary card is in the pool, so no game can see it. Owner, 2026-12-24: authorized until a legendary card joins the pool. | `black_cards.cast_cast_down` |
| D-63 | Scry puts the cards the player sends to the bottom there in a random order, not one the player picks (701.22a: "on the bottom of your library in any order"). Which cards, and how many, stay the player's choice. Found 2026-12-24 in the event-site audit (see History). Owner, 2026-12-24: authorized, with a note at the code. | `handlers_library._finish_scry_surveil`; the test `test_colorless::test_scry_the_player_orders_the_cards_put_on_the_bottom` fails by design |
| D-62 | A target that becomes illegal other than by leaving the battlefield (gains hexproof or shroud, stops being a creature) still counts as legal on resolution, where 608.2b re-checks every targeting requirement. No card in the pool can do that to a target, so no game can see it. Found 2026-12-24 while planning D-59. Owner, 2026-12-24: authorized until such a card joins the pool. | `casting.target_still_legal`; `stats.can_be_targeted` notes it |
| I-05 | A player who draws from an empty library loses at once, mid-effect, not at the next state-based check (704.5b). Two players decking in one effect is not the draw 104.4a would make it: the first to draw loses. Owner, 2026-12-23. **Owner, 2026-12-24: more than authorized, this is the engine's law, taken as fact: it gets no test of the real rule and is not to be revisited.** In the pool, only a Bonder's Ornament mirror with both libraries empty tells the two rules apart, and it plays by this one. | `PlayerState.draw` |
| D-71 | Hybrid costs played as one colour: Slippery Bogle {G/U} as {G}, Abandon Attachments {1}{U/R} as {1}{U}, Burning-Tree Emissary {R/G}{R/G} as {R}{R}. Owner, 2026-07-31; the id given 2026-12-24, when its tests stopped skipping. Burning-Tree Emissary also adds {R}{R}, not {R}{G} (2026-08-02). | the catalog files; `test_characteristics.AUTHORIZED`: 6 tests, failing by design |
| D-73 | The game ends as soon as the effect that took a life total to 0 has finished resolving, not at the next state-based check (704.5a), so a life total cannot recover above 0 first; the first player to reach 0 loses unless the same effect also takes the other player to 0 (a draw, 104.4a). Owner, 2026-11-16; the id given 2026-12-24. Not part of it: combat damage reaching the check in parts (D-74). | `win_check._check_end_of_game`; `tests/unit/game/test_game_end.py` pins the engine's behavior; no test of the real rule yet (see Status) |

## History

The suite found D-01 to D-46. All of them except the authorized D-41 were fixed on 2026-12-23 on the branch
`oracle-fixes`. The full record is `git show 2d37f86:tests/oracle/REPORT.md`. For each deviation it gives the oracle
text, the engine's old behavior, the fix and its tests. It also holds the owner's answers to Q-01 to Q-05, and the
main-repo follow-ups I-01 to I-11, all done.

D-47 to D-49 were found in the 2026-12-23 cleanup review, D-52 came from the owner's Q-06 answer, D-53 to D-55
were found on 2026-12-24 while planning D-50, and D-56 to D-58 the same day by a card-conservation check over self-play
with the real 4-of decks (the suites' coverage decks hold one copy of each nonland card, so no test had two copies of a
spell), D-59 and D-60 while fixing D-58, and D-61 by the mask-vs-oracle check over the same real-deck self-play. All are
fixed on the branch `cleanup-2026-12`:

| ID | Fix |
|---|---|
| D-47 | An activated ability's targets come before its costs (602.2b runs 601.2b-h): `game.effects.stack.begin_activation` opens it, the card's resolve picks the targets and records its non-mana cost with `add_cast_cost`, and the push pays the mana, then that cost. Makeshift Munitions may sacrifice its own target (608.2b); its {1} moved to the cost_key path, its fodder to `cost_legal`. Cycling counts as casting while it pays. Tests: `test_cast_order` (activated), `test_i2_checker_and_findings` |
| D-48 | A spell's whole castability gate (its target check included) was kept payable through its mana, so a source that was also its only target could not tap. Now only the non-mana cost's precondition (`cost_legal`) is. Test: `tests/unit/drl_env/test_sac_cost_taps.py` |
| D-49 | Utopia Sprawl could not be cast with only an opponent's Forest to enchant. Test: `test_green::test_utopia_sprawl_may_enchant_an_opponents_forest` |
| D-52 | Pinnacle Kill-Ship's station read the tapped creature's power as it was tapped (Q-05's answer) and added a negative power. Wizards' Edge of Eternities release notes: the power as the ability resolves, last-known if the creature has left, and no counters for a negative power. The owner chose the release notes on 2026-12-24 (Q-06). Tests: `test_colorless::test_pinnacle_kill_ship_station_*` |
| D-53 | A permanent spell or Aura cast from hand took a card out of hand again as it resolved, but the card had left hand as it was cast (601.2a). Hands hold interned CardDefs, so the resolve deleted a second copy still in hand. Tests: `test_cast_order::test_resolving_a_permanent_spell_leaves_a_second_copy_in_hand`, `..._an_aura_...` |
| D-54 | Countering a spell (701.6a) did the same, deleting a second copy from its controller's hand. Test: `test_cast_order::test_countering_a_spell_leaves_a_second_copy_in_hand` |
| D-55 | A hand choice (discard, Brainstorm's put-back) left out one copy per same-named spell on the stack, as if that spell were still in hand. Tests: `test_cast_order::test_a_copy_of_a_spell_on_the_stack_may_be_put_back`, `test_blue_cards::test_brainstorm_may_put_back_a_copy_of_a_spell_on_the_stack` |
| D-56 | A transformed Delver (Insectile Aberration, only "Flying", 712.8e) still had Delver's upkeep trigger: it could transform again, which lost its front face, so it later left the battlefield as a token and the Delver card was gone. Test: `test_blue::test_insectile_aberration_has_no_upkeep_trigger` |
| D-57 | A countered ability put its source card into the graveyard, as if it were a spell (701.6a): Ward countering Quirion Ranger's ability left a second Quirion Ranger there. Test: `test_blue::test_ward_counters_an_ability_and_its_source_stays_put` |
| D-58 | Ward countered whatever was under its trigger on the stack, not the spell or ability that targeted; the active player's other triggers (Guttersnipe's) land in between (603.3b). Test: `test_blue::test_ward_counters_the_spell_that_targeted_not_a_trigger_above_it` |
| D-59 | Undercity's room abilities resolved inside the venture, never on the stack: no priority before them, Ward could not counter Forge or Arena, and the dungeon was completed on entering its last room. Now each is a triggered ability from the dungeon card (309.4c), placed like any trigger with its target chosen then (603.3d), and the dungeon is removed only once its last room's ability has left the stack (704.5t). Tests: `test_green::test_undercity_*` |
| D-60 | Impulse-exiled cards are face up in exile (406.3), but neither observation showed them, and once their window ended they were dropped from the game. They now stay in exile, and both players' observations show them as exile cards (parent repo, `rl.model.features`). Test: `test_red_other::test_reckless_impulse_cards_stay_in_exile_once_their_window_ends` |
| D-61 | Grab the Prize's discard check asked for two other cards while the spell was being cast (`available_hand_counts` already leaves the cast card out then), so beside a Treasure or Lotus Petal no mana source could be tapped and the cast was stuck. Test: `test_red_other::test_grab_the_prize_with_one_other_card_may_be_paid_with_a_treasure` |

D-63 to D-70 were found on 2026-12-24 in an audit of the engine's event sites, made to plan the memory experiment's
public event record (parent repo, `docs/PLAN.md`); D-69 and D-70 while confirming the others. D-63 is authorized
(above). The rest are fixed on the branch `rules-fixes`:

| ID | Fix |
|---|---|
| D-64 | A search for a card of a stated quality may find nothing even with one there (701.23b), and every search here is one. Only an optional search had a way out ("Decline (search)"). Now every search also offers "Find nothing (search)", which still shuffles (`execute_search_fetch_find_nothing`). Tests: `test_colorless::test_expedition_map_may_find_nothing`, `test_red_other::test_cleansing_wildfire_search_may_find_nothing` |
| D-65 | A resolving instant or sorcery was put into its owner's graveyard before its effects, not as the final part of its resolution (608.2n). An ability, likewise, left the stack before it resolved. Now the entry stays on the stack, through every decision its resolution opens, and leaves it only at the end: a spell's card then goes to its graveyard (or exile for flashback, or its library for an Omen spell). A permanent spell still leaves at once, as it becomes the permanent (608.3). `game.effects.stack.finish_resolution` does it, as the resolve returns, as the outermost callback of a closed decision returns (`game.resolution._core.run_decision_callback`), and before each state-based check. Tests: `test_green::test_crop_rotation_is_on_the_stack_until_it_resolves`, `test_green::test_roost_seek_is_on_the_stack_through_its_search`, `test_red_other::test_cleansing_wildfire_is_on_the_stack_through_the_search` |
| D-66 | Rancor went straight from the battlefield to its owner's hand. Its return is a triggered ability ("When this Aura is put into a graveyard from the battlefield"): it now goes to the graveyard, and the trigger goes on the stack, where it can be answered. It returns the card that went there, or nothing if that card has left (400.7). Destroying a non-creature permanent now records its graveyard card too, for such a trigger. Test: `test_green::test_rancor_returns_by_a_trigger_that_uses_the_stack` |
| D-67 | Delver of Secrets offered its reveal only when the top card was an instant or sorcery. "You may reveal that card" holds for any card; only an instant or sorcery revealed this way transforms it. The decision is now `may_reveal`, with the rows "Reveal top card" / "Don't reveal top card". Test: `test_blue::test_delver_may_reveal_a_land_and_does_not_transform` |
| D-68 | A declined "you may search" still shuffled the library, and with nothing to find the player was not asked at all. Not searching is no search: no shuffle. The decline is now offered whenever the search is optional (`SEARCH_DECLINED`). Tests: `test_green::test_gatecreeper_vine_a_declined_search_does_not_shuffle`, `test_green::test_gatecreeper_vine_may_search_with_nothing_to_find`, `test_red_other::test_cleansing_wildfire_a_declined_search_does_not_shuffle` |
| D-69 | A "leaves the battlefield" trigger fired only when the permanent went to a graveyard. Exiled (Masked Vandal) or put into a library (Deem Inferior), Mesmeric Fiend never returned its card, and Experimental Synthesizer and Sewer-veillance Cam never triggered. It now triggers whatever zone the permanent goes to (603.6c): `state_based.leave_battlefield`, which every route goes through, queues it (registry `ltb_any_zone`). A "dies" or "put into a graveyard" trigger still waits on a graveyard, a token's included (700.4). Tests: `test_green::test_masked_vandal_exiling_experimental_synthesizer_triggers_its_leaves_ability`, `test_black::test_mesmeric_fiend_put_into_a_library_still_returns_the_card`, `test_blue::test_sewer_cam_exiled_still_triggers`, `test_blue::test_deem_inferior_puts_rancor_into_the_library_where_it_stays` |
| D-70 | Sewer-veillance Cam's "you may tap or untap target creature" let its controller choose no target, and always flipped the target. With a creature to target, one must be targeted (601.2c, 603.3d), and with none the trigger is removed from the stack. Whether to tap or untap it is chosen as it resolves (608.2d): the new decision `may_tap_or_untap`, with the rows "Toggle target (tap or untap)" / "Leave target as it is" (of tapping and untapping, one always changes nothing). Tests: `test_blue::test_sewer_cam_must_target_but_may_leave_the_target_as_it_is`, `test_blue::test_sewer_cam_with_no_creature_to_target_its_trigger_leaves_the_stack` |
