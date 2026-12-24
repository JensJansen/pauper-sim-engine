"""Oracle suite: a test marked `deviation("D-xx")` tests the real rule where the engine deviates from it, a deviation
logged in REPORT.md -- unauthorized, or authorized (owner, 2026-12-24: an authorized one gets such a test too). It is a
plain test that FAILS while the engine deviates (owner's call, 2026-12-23: deviations must show as failures in a suite
run), with the REPORT.md id added to its failure output. `-m "not deviation"` runs only the conformance tests; the
pre-push gate runs that."""
import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    mark = item.get_closest_marker("deviation")
    if mark is not None and rep.when == "call":
        rep.sections.append(("deviation", f"REPORT.md {', '.join(mark.args)}"))
        if rep.passed:
            rep.sections.append(("deviation", "PASSES NOW: the engine matches the oracle -- update REPORT.md and drop the marker"))
