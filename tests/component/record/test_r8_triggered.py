"""R8: an ability event's `triggered` flag is the truth. The truth comes from the action layer, not from the record
(support.record_check.TriggerTruth): an ability is activated iff a player picked an activation row (an "Activate",
"Cycle" or "Forestcycle" row of the fixed action table) and this is the first ability event since, while that
activation was still under way; every other ability event is a trigger. No trigger can reach the stack in between:
a triggered ability waits for the next time a player would receive priority (117.5), after the activation is done."""
from support import pool as P
from support import record_check as RC
from game import record as R


def test_every_ability_event_says_truly_whether_it_triggered(record_corpus):
    c = record_corpus
    assert not c.triggered_wrong, f"(source, should be triggered) -> events: {dict(c.triggered_wrong)}; " \
                                  f"samples {c.triggered_samples}"


def test_every_activation_reaches_the_stack(record_corpus):
    # An activation row picked, but no ability event before the activation was over: its ability went unrecorded.
    assert not record_corpus.unfinished_activations, dict(record_corpus.unfinished_activations)


def test_both_kinds_of_ability_are_exercised(record_corpus):
    seen = record_corpus.abilities
    assert seen[(True, True)] > 200 and seen[(False, False)] > 200, dict(seen)


def test_the_check_notices_a_wrong_flag(monkeypatch):
    # The check's own test: a record that stores every ability's flag the wrong way round must be caught. Flipped as
    # stored, not as asked for: an activation asked for as a trigger would also leave its payment open (game.record).
    real = R.append

    def flipped(state, kind, fields):
        start = len(state.record_log)
        real(state, kind, fields)
        for ev in state.record_log[start:]:
            if ev["kind"] == "ability":
                ev["triggered"] = not ev["triggered"]

    monkeypatch.setattr(R, "append", flipped)
    c = RC.Checker().play(P.build_pool(), [("coverage_1", "coverage_2"), ("coverage_3", "coverage_4")])
    assert sum(c.triggered_wrong.values()) == sum(c.abilities.values()) > 0, dict(c.abilities)
