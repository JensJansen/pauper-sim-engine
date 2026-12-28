"""I2: the invariant checker itself, and the open findings pinned deterministically.

A checker that never fires proves nothing, so each invariant gets a hand-built position that breaks exactly it. The F-06
test reproduces a corpus-found defect without depending on random play reaching it.
"""
import pytest

import game
from game.state import CardInstance, GameState, Permanent, PlayerState
from support import invariants as I


def _state(bf0=(), bf1=(), gy0=()):
    st = GameState(on_the_play=True, players=[PlayerState(True), PlayerState(False)])
    st.phase = game.turn.Phase.MAIN1
    for pl, names in ((st.players[0], bf0), (st.players[1], bf1)):
        for i, n in enumerate(names):
            p = Permanent(game.CARD_DEFS[n], iid=1000 + 10 * st.players.index(pl) + i)
            p.summoning_sick = False
            p.slot = 1 + sum(1 for q in pl.battlefield if q.card_def.name == n)
            pl.battlefield.append(p)
    for n in gy0:
        st.players[0].graveyard.append(CardInstance(game.CARD_DEFS[n], iid=900 + len(st.players[0].graveyard)))
    return st


def _ids(state, base=None):
    return {inv for inv, _msg in I.check(state, base or I.baseline(state))}


def test_a_clean_position_has_no_violations():
    assert _ids(_state(["Mountain", "Kitchen Imp"], ["Island"])) == set()


def _damaged_creature():
    st = _state(["Kitchen Imp"])
    st.players[0].battlefield[0].damage_marked = 99
    return st


def _orphaned_aura():
    st = _state(["Mountain", "Rancor"])
    st.players[0].battlefield[1].flags["enchanting"] = Permanent(game.CARD_DEFS["Kitchen Imp"])  # not on any battlefield
    return st


def _shared_permanent():
    st = _state(["Mountain"])
    st.players[1].battlefield.append(st.players[0].battlefield[0])
    return st


def _duplicate_slot():
    st = _state(["Mountain", "Mountain"])
    st.players[0].battlefield[1].slot = 1
    return st


def _stray_attacker():
    st = _state(["Kitchen Imp"])
    st.players[0].attackers = [Permanent(game.CARD_DEFS["Kitchen Imp"])]
    return st


PLANTED = {
    "idx": lambda: (lambda st: (setattr(st, "active_idx", 5), st)[1])(_state()),
    "pool": lambda: (lambda st: (st.players[0].mana_pool.update({"R": -1}), st)[1])(_state()),
    "counter": lambda: (lambda st: (setattr(st.players[0], "lands_played_this_turn", -1), st)[1])(_state()),
    "casting_depth": lambda: (lambda st: (setattr(st, "casting_depth", 1), st)[1])(_state()),
    "stack": lambda: (lambda st: (st.stack.append({"card_def": game.CARD_DEFS["Mountain"], "controller": 7, "is_spell": True}),
                               st)[1])(_state()),
    "perm": lambda: (lambda st: (setattr(st.players[0].battlefield[0], "damage_marked", -1), st)[1])(_state(["Kitchen Imp"])),
    "sba": _damaged_creature,
    "aura": _orphaned_aura,
    "zones": _shared_permanent,
    "slots": _duplicate_slot,
    "combat": _stray_attacker,
}


@pytest.mark.parametrize("inv", sorted(PLANTED))
def test_the_checker_fires_on_a_planted_violation(inv):
    assert inv in _ids(PLANTED[inv]()), f"invariant {inv!r} did not notice its planted violation"


def test_conservation_fires_on_a_duplicated_card():
    st = _state(["Mountain"])
    base = I.baseline(st)
    st.players[0].graveyard.append(CardInstance(game.CARD_DEFS["Mountain"], iid=5))  # a second Mountain from nowhere
    assert "conservation" in _ids(st, base)


def test_conservation_fires_on_a_lost_card_at_priority_only():
    st = _state(["Kitchen Imp"], gy0=["Lightning Bolt"])
    base = I.baseline(st)
    st.players[0].graveyard.clear()  # the Bolt is in no zone and not on the stack: lost (D-53/D-54 dropped cards so)
    assert "conservation" in _ids(st, base)
    st.casting_depth = 1  # mid-cast a card from another zone is in none for a moment: not checked then
    st.mana_subdecision = {"kind": "spend"}
    assert "conservation" not in _ids(st, base)
    st.casting_depth, st.mana_subdecision = 0, None
    st.stack.append({"card_def": game.CARD_DEFS["Lightning Bolt"], "card": game.CARD_DEFS["Lightning Bolt"],
                     "controller": 0, "is_spell": True, "is_copy": False})
    assert "conservation" not in _ids(st, base)  # it's a spell on the stack


def test_every_invariant_id_the_corpus_test_lists_can_be_planted():
    assert set(I.IDS) <= set(PLANTED) | {"conservation"}


def test_maelstrom_colossus_is_not_in_the_graveyard_once_it_has_resolved():
    colossus = game.CARD_DEFS["Maelstrom Colossus"]
    st = _state(["Mountain"])
    base = I.baseline(st)
    base[0]["Maelstrom Colossus"] = 1
    base[0]["Mountain"] = 2  # the one in play plus the one in the library
    st.resolving_card = colossus
    st.players[0].library = [game.CARD_DEFS["Mountain"]]
    game.cast_permanent_from_hand(st, colossus)  # Colossus resolving (its Cascade is a cast trigger, already done)
    assert "conservation" not in _ids(st, base)


def test_a_graveyard_ability_payment_is_not_left_counting_as_a_cast():
    """F-04 sibling: Bramble Wurm's exile-from-graveyard ability pays a cost and DOES reach the stack
    (push_ability_to_stack), which uncounts the cast; pinned directly because the corpus rarely reaches it."""
    from drl_env import _actions_cast
    st = _state(["Forest", "Forest", "Forest", "Forest"])
    st.players[0].graveyard.append(CardInstance(game.CARD_DEFS["Bramble Wurm"], iid=900))
    cost = game.CARD_DEFS["Bramble Wurm"].extra["gy_ability_cost"]
    assert game.plan_payment(st, cost) is not None
    _actions_cast._graveyard_ability_execute("Bramble Wurm", "gy_ability_cost",
                                             game.EFFECT_REGISTRY[game.CARD_DEFS["Bramble Wurm"].effect_id]["graveyard_ability"]["resolve"])(st)
    while st.pending_resolution is not None and st.pending_resolution["kind"] == "pay_cost":
        src = next(p for p in st.players[0].battlefield if not p.tapped)
        game.activate_mana_source(st, src)
        for sym in [s for s, k in st.players[0].mana_pool.items() if k]:
            if st.pending_resolution is not None and st.pending_resolution["kind"] == "pay_cost":
                game.execute_pool_spend(st, sym)
    assert st.casting_depth == 0
    assert "casting_depth" not in _ids(st, I.baseline(st))


def _row(st, label):
    import drl_env
    names = sorted({p.card_def.name for pl in st.players for p in pl.battlefield} | {c.name for c in st.players[0].hand})
    table = drl_env.build_action_table([(n, 1) for n in names], game.EFFECT_REGISTRY)
    return next(row for row in table if row[0] == label)


def test_an_activation_counts_as_casting_until_its_push():
    """D-47: an ability counts as being activated (no state-based action may run, 704.3) from its target pick through
    its cost, and stops counting once it is on the stack (602.2b)."""
    st = _state(["Timberwatch Elf"])
    _label, legal, execute = _row(st, "Activate Timberwatch Elf (pump)")
    assert legal(st)
    execute(st)
    assert st.pending_resolution["kind"] == "choose_any_target" and st.casting_depth == 1
    game.resolution.complete_resolution(st, ("creature", 0, "Timberwatch Elf", 1))
    assert st.pending_resolution is None and len(st.stack) == 1 and st.casting_depth == 0
    assert st.cast_in_flight is None and st.players[0].battlefield[0].tapped  # its {T}, paid after the target
    assert "casting_depth" not in _ids(st, I.baseline(st))


def test_cycling_counts_as_casting_while_it_pays():
    """Cycling is an activated ability: casting_depth is 1 while its mana is paid and 0 once its resolve pushes it."""
    st = _state(["Swamp"])
    st.players[0].hand.append(game.CARD_DEFS["Ash Barrens"])
    _label, legal, execute = _row(st, "Forestcycle Ash Barrens")
    assert legal(st)
    execute(st)
    assert st.pending_resolution["kind"] == "pay_cost" and st.casting_depth == 1
    game.activate_mana_source(st, st.players[0].battlefield[0])
    game.execute_pool_spend(st, "B")
    assert st.pending_resolution is None and len(st.stack) == 1 and st.casting_depth == 0


def test_no_state_based_check_while_a_plot_is_paid():
    """D-100's sibling: plotting is a special action (116.2k) that never counts as a cast, and no player gets priority
    until its cost is paid (116.3, 704.3). Driven through the real priority round: a Wall of Roots tapped for the cost
    on its last -0/-1 counter stays until the payment is over, then dies at the next check."""
    st = _state(["Mountain", "Wall of Roots"])
    st.players[0].hand.append(game.CARD_DEFS["Highway Robbery"])
    wall = st.players[0].battlefield[1]
    wall.counters = {"-0/-1": 4}
    rows = {label: _row(st, label)[2] for label in ("Plot Highway Robbery", "Tap Wall of Roots", "Tap Mountain")}
    gen = game.turn._run_priority_round_gen(st)
    next(gen)
    gen.send(lambda: rows["Plot Highway Robbery"](st))
    assert st.pending_resolution["kind"] == "pay_cost" and st.casting_depth == 0
    gen.send(lambda: rows["Tap Wall of Roots"](st))
    assert wall in st.players[0].battlefield, "the Wall stays until the plot's cost is paid"
    gen.send(lambda: rows["Tap Mountain"](st))
    for colour in ("R", "G"):
        if st.pending_resolution is not None:
            gen.send(lambda c=colour: game.execute_pool_spend(st, c))
    assert st.pending_resolution is None and wall not in st.players[0].battlefield
