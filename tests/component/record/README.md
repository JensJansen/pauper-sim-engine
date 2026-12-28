# Component: record (the public game record: who sees what, and that it is complete)

**Contract.** `game.record` (pauper_sim `docs/PLAN.md`, section 4) stores every event a player could know of, in order,
omniscient, and `seat_view(event, seat)` is the one rule of what a player sees of it (owner, 2026-12-24: a card's name
shows when it moves to or from a public zone, is revealed, or to its owner; a look shows its cards to the looker only;
a library move's count and position are public, its card hidden unless revealed; a search shows only the card found;
everything else is public). The record never leaks a card a seat could not have seen, it is complete (each seat can
rebuild the public state and its own hand from its own view alone), and turning it on changes no game. Payments fold
into what they pay for (owner, 2026-12-25).

The corpus (`conftest.py`, `support/record_check.py`) is real self-play with the record on: every ordered pair of the
coverage decks (8 games a pair) and of the 11 real decks, mirrors included, random legal actions. The scenarios
(`support/record_scenes.py`) are hand-built boards on `game.scenario`, played through the agents' own action rows.

| File | What it establishes |
|---|---|
| `test_r1_seat_view.py` | seat_view per kind: a move by zone, reveal and owner (every pair of zones, both seats); a look to its looker only; every other kind in `record.KINDS` shown whole to both |
| `test_r2_leak.py` | over the corpus, no seat's view names a card it couldn't have seen, judged apart from seat_view's code: each name in a hidden-zone move, a look or any other event must come from a public zone at that moment, a move to or from one, a reveal, the seat's own look or its own card, and its own card moving within its library only once it looked at it (so no player learns its own library's order either); the check is shown to catch a leak of each kind, a planted leak (seat_view returning everything) and a planted record of each shuffled library's new order |
| `test_r3_rebuild.py` | completeness: at every decision with nothing in flight (no cast, activation, mana ability or payment under way, no resolution), each seat's rebuild from its own view equals the truth: both battlefields (name, slot) and which permanents are tapped, both graveyards and exiles, the stack (name, controller), its hand, the opponent's hand count, both library counts and life totals. No pending kind is skipped by name. Two planted gaps (cards hidden from graveyard moves, paid_with dropped) are caught |
| `test_r4_onoff.py` | the record on or off, same seeds, with the replay event log on and off (training's setting): the same states and legal action sets at every decision, the same event log when on, the same final state (ignoring the bookkeeping flags `_logged_pt` and `_record_snapshot`) |
| `test_r5_audited.py` | a literal list of every card whose record events were audited equals `game.registry.CARD_DEFS`: a new card fails until audited |
| `test_r6_reasons.py` | every reason the corpus emits is in `record.REASONS`, every choice's what in `record.CHOICES` (and the corpus emits mulligan, pay and "may" choices) |
| `test_r7_reveals.py` | per card, the exact events and each seat's view: Winding Way, Lead the Stampede (its five cards in the caster's record, its "may reveal"), Ancient Stirrings (its card into the hand before the rest's order, D-89), typecycling, Roost Seek, Mesmeric Fiend (its forced "target opponent" recorded), Land Grant (D-50's two reveals) |
| `test_r7_library.py` | Brainstorm's put-backs and positions, Lost Well's scry, the Undercity's Throne, cascade's may-cast, then its bottom in name order (cast: the exiled cards in exile while the hit is cast, D-90, and bottomed after it, D-86; and declined), Deep Analysis and its flashback, Thought Scour |
| `test_r7_casting.py` | madness cast and declined, plot, flashback, an impulse's land and spell, Chain Lightning's copy, a counterspell, a spell and an Undercity room that fizzle |
| `test_r7_permanents.py` | Masked Vandal, Bojuka Bog, Jagged Barrens and Lotleth Giant (a forced "target opponent", recorded), Rakdos Carnarium, Quirion Ranger (its returned Forest in its paid_with), a mulligan taken and kept, a token made and ceasing to exist, a transformed Delver keeping its front name |
| `test_r7_state.py` | stats diffs (Rancor's pump and trample, Unexpected Fangs' counters), a mana event with no payment open, Chromatic Star's draw trigger after its mana (D-87, through the priority round), Sleep of the Dead's tap and the untap step it survives, damage (survived, and lethal: the creature dies after the spell is done, D-85), Vampire's Kiss's life loss and gain, combat (attack, block, combat damage, life) |
| `test_r7_payments.py` | paid_with: a land, a mana creature and a Treasure, Wall of Roots (paying untapped), Saruli Caretaker's other creature (its own tap event, in a payment or not), an ability's own {T} and sacrifice, Fanatical Offering's and Crop Rotation's sacrifices, Relic of Progenitus exiling itself; mana a payment didn't spend (a mana event; of equal mana the earliest made is the one spent), mana floated before a payment (never a paid_with), a creature sacrificed as a cost after its own mana floated, Saruli Caretaker's unspent mana (its creature out too), Chromatic Star's filter (its input's source paying with it, or neither); Spell Pierce's pay_unless as a pay choice, paid (an extra tap a mana event) and declined, and declined after a mana ability (its mana event comes first) |
| `test_r8_triggered.py` | every ability event's `triggered` is true exactly for a triggered ability, judged by which action began an activation; a planted flip (of the stored flag) is caught |

A scenario compares every event, choices included: each public "may" decision made as something resolves is a choice
event (owner, 2026-12-25), so its scenario lists it (madness's and cascade's cast, plot's discard, Chain Lightning's
copy, Masked Vandal's exile, Delver's and Lead the Stampede's reveal).

**Cost.** ~2 min (the corpus is cached on disk, keyed by `src/`). Knobs: `RECORD_GAMES` (games per pair, default 1;
the coverage pairs scale it to 8), `RECORD_ONOFF_STEP` (on/off plays every coverage pair and every n-th real pair,
default 4, mirrors included).
