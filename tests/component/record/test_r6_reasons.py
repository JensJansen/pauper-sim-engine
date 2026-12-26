"""R6: the record's vocabularies. Every reason the corpus's games emit (on any kind that carries one: move, reveal,
life, tap) is in game.record.REASONS, and every choice event's what in game.record.CHOICES, so a consumer can map
both to fixed vocabularies."""
from game import record as R


def test_every_emitted_reason_is_in_the_vocabulary(record_corpus):
    unknown = {kr: n for kr, n in record_corpus.reasons.items() if kr[1] not in R.REASONS}
    assert not unknown, f"(kind, reason) -> events, reason not in record.REASONS: {unknown}"


def test_the_corpus_emits_reasons(record_corpus):
    assert sum(record_corpus.reasons.values()) > 1000 and len({r for _k, r in record_corpus.reasons}) > 20


def test_every_emitted_choice_is_in_the_vocabulary(record_corpus):
    unknown = {w: n for w, n in record_corpus.choices.items() if w not in R.CHOICES}
    assert not unknown, f"what -> choice events, what not in record.CHOICES: {unknown}"


def test_the_corpus_emits_choices(record_corpus):
    # The pre-game mulligan, a payment asked for while something resolves, and the "may" decisions at resolution.
    assert {"mulligan", "pay", "cast", "reveal"} <= set(record_corpus.choices), dict(record_corpus.choices)
