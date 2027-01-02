"""Planted bugs for the STATE-INTEGRITY component: each re-introduces one of the defects this suite found and the engine
then fixed (F-04, F-05, F-06, D-47's activation count, the cards D-53/D-54 lost, and D-100's plot payment), so a
survivor means the invariants no longer keep that fix in place.

Run:  python tests/support/mutation_sweep.py state_integrity          (all)  |  ... state_integrity 2 4  |  ... --baseline

Each entry: (file under src/, exact old text -- must occur exactly once --, replacement, what bug it models)."""

COMPONENT = "state_integrity"
TIMEOUT = 900
SI = "tests/component/state_integrity"
TEST_PATHS = [f"{SI}/test_i2_checker_and_findings.py", "tests/unit/game/catalog/test_colorless_cards.py", f"{SI}/test_i1_invariants.py"]
ENV = {"ACTION_CORPUS_NOCACHE": "1"}

C = "drl_env/_actions_cast.py"
SB = "game/effects/state_based.py"

MUTATIONS = [
    # --- F-04 / D-47: an activation counts as casting exactly once, until its push ---
    (C, "game.begin_pay_cost(state, card_def.extra[cost_key], on_complete=lambda s: resolve(s, card_def))",
     "game.begin_pay_cost(state, card_def.extra[cost_key], on_complete=lambda s: resolve(s, card_def), counts_as_cast=False)",
     "cycling's payment does not count as casting: an SBA may run mid-activation"),
    ("game/effects/stack.py", '"ability": True, "reserved": tuple(reserved)}\n    state.casting_depth += 1', '"ability": True, "reserved": tuple(reserved)}',
     "D-47 back: an activation does not count as casting"),
    ("game/effects/stack.py", 'if cast is not None and is_spell != cast.get("ability", False):', 'if is_spell and cast is not None:',
     "D-47 back: an ability's push never pays its activation"),
    ("drl_env/_actions_cast_altzone.py", "on_complete=lambda s: resolve(s, card_def), counts_as_cast=False)",
     "on_complete=lambda s: resolve(s, card_def))", "F-04 back: Plot counts as a cast and never uncounts"),
    # --- F-05: 704.5m ---
    (SB, "    orphaned = orphan_unattached_auras(state)  # 704.5m: also catches a non-creature that left some other way",
     "    orphaned = False", "F-05 back: an Aura whose non-creature permanent left stays on the battlefield"),
    (SB, 'and id(p.flags["enchanting"]) not in on_bf]', 'and False]',
     "F-05 back: the orphan sweep never finds a dangling Aura"),
    # --- F-06 ---
    ("game/effects/casting.py",
     "        state.hand.remove(card_def)\n    return enters_battlefield(state, card_def, from_zone=\"hand\", flags=flags)",
     "        state.hand.remove(card_def)\n    state.graveyard.append(card_def)\n    return enters_battlefield(state, card_def, from_zone=\"hand\", flags=flags)",
     "F-06 back: the resolving Maelstrom Colossus goes to the graveyard and then enters the battlefield"),
    # --- D-53 / D-54: a card that resolves or is countered takes a second copy out of hand (real decks only) ---
    ("game/effects/casting.py", "    if card_def is not state.resolving_card and card_def in state.hand:",
     "    if card_def in state.hand:", "D-53 back: a resolving permanent spell removes a second copy from hand"),
    ("game/effects/stack.py", "    if entry.get(\"is_spell\") and not entry.get(\"is_copy\"):\n        if entry.get(\"exiles_on_resolve\"):",
     "    if cd in controller.hand:\n        controller.hand.remove(cd)\n    if entry.get(\"is_spell\") and not entry.get(\"is_copy\"):\n        if entry.get(\"exiles_on_resolve\"):",
     "D-54 back: a countered spell removes a second copy from its controller's hand"),
    # --- D-100's sibling: no state-based check while a special action's cost is paid ---
    ("game/turn.py", "        if state.casting_depth <= 0 and not mana_ability_open and not payment_in_progress(state):",
     "        if state.casting_depth <= 0 and not mana_ability_open:",
     "a state-based check runs mid-payment while plotting (D-100's sibling back)"),
]
