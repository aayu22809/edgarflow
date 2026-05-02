import math

from edgar_edge.features.build import build_modeling_rows
from edgar_edge.features.market import dist_from_52w_high


def test_dist_from_52w_high_is_bounded():
    closes = [float(idx + 1) for idx in range(252)]
    feature = dist_from_52w_high(closes)
    assert -1.0 <= feature <= 0.0


def test_build_modeling_rows_populates_cluster_and_market_features():
    trades = [
        {
            "ticker": "AAPL",
            "insider_key": "insider-a",
            "as_of_ts": "2024-01-10T09:30:00",
            "transaction_date": "2024-01-08T00:00:00",
            "transaction_code": "P",
            "transaction_value": 100000.0,
            "label_21_pos": 1,
        },
        {
            "ticker": "AAPL",
            "insider_key": "insider-b",
            "as_of_ts": "2024-01-11T09:30:00",
            "transaction_date": "2024-01-10T00:00:00",
            "transaction_code": "P",
            "transaction_value": 150000.0,
            "label_21_pos": 0,
        },
    ]
    prices = {
        "AAPL": {
            "close": [float(idx + 100) for idx in range(260)],
            "dollar_volume_20d_median": 1_000_000.0,
        }
    }

    rows = build_modeling_rows(trades, prices, {"AAPL": 3_000_000_000})

    assert len(rows) == 2
    assert rows[0]["cluster_size_5d"] >= 1
    assert rows[0]["market_cap_bucket"] == "mid"
    assert not math.isnan(rows[0]["dist_from_52w_high"])
    assert not math.isnan(rows[0]["vol_21d"])
