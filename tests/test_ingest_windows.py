from edgar_edge.ingest.edgar_form4 import _monthly_windows
from edgar_edge.ingest.windows import quarterly_windows


def test_monthly_windows_split_multi_year_range():
    windows = _monthly_windows("2024-01-15", "2024-03-02")
    assert windows == [
        ("2024-01-15", "2024-01-31"),
        ("2024-02-01", "2024-02-29"),
        ("2024-03-01", "2024-03-02"),
    ]


def test_quarterly_windows():
    windows = quarterly_windows("2024-01-10", "2024-05-02")
    assert windows[0] == ("2024-01-10", "2024-03-31")
    assert ("2024-04-01", "2024-05-02") in windows
