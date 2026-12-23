"""Oracle suite: a test marked `deviation("D-xx")` demonstrates an unauthorized deviation logged in REPORT.md. It is a
plain test that FAILS while the engine deviates (owner's call, 2026-12-23: deviations must show as failures in a suite
run), with the REPORT.md id added to its failure output. `-m "not deviation"` runs only the conformance tests."""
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
