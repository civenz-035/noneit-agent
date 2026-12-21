from scripts.handoff import _format_test_counts


def test_handoff_test_counts_exclude_skipped_from_passed():
    assert _format_test_counts(452, 0, 0, 4) == "448 passed, 4 skipped"


def test_handoff_test_counts_report_failures_and_errors():
    assert _format_test_counts(452, 1, 1, 4) == "446 passed, 1 failed, 1 errors, 4 skipped"
