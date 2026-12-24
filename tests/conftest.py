"""Shared pytest configuration: the tier markers, and the opt-in gate for the oracle suite.

Tiers are folders (tests/unit, tests/component); the matching marker is applied from the path, so
`pytest -m unit` and `pytest tests/unit` mean the same thing.

tests/oracle (every card against its Scryfall oracle text) is opt-in: it is skipped unless pytest is run with
--run-oracle. The pre-push gate passes it (with -m "not deviation": a deviation test fails by design); a plain
`pytest tests` doesn't."""
import pytest


def pytest_addoption(parser):
    parser.addoption("--run-oracle", action="store_true", default=False,
                     help="run tests/oracle (per-card oracle-text conformance; opt-in only)")


def pytest_collection_modifyitems(config, items):
    skip_oracle = pytest.mark.skip(reason="oracle suite is opt-in: pass --run-oracle")
    for item in items:
        parts = item.path.parts
        tier_parts = parts[parts.index("tests") + 1:parts.index("tests") + 2]
        for tier in ("unit", "component", "oracle"):
            if tier in tier_parts:
                item.add_marker(getattr(pytest.mark, tier))
        if "oracle" in tier_parts and not config.getoption("--run-oracle"):
            item.add_marker(skip_oracle)
