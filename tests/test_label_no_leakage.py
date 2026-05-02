from edgar_edge.features.insider import attach_prior_outcomes, build_history_snapshot


def test_attach_prior_outcomes_uses_only_earlier_trades():
    trades = [
        {"insider_key": "insider-x", "as_of_ts": "2024-01-01T09:30:00", "label_21_pos": 1},
        {"insider_key": "insider-x", "as_of_ts": "2024-02-01T09:30:00", "label_21_pos": 0},
        {"insider_key": "insider-x", "as_of_ts": "2024-03-01T09:30:00", "label_21_pos": 1},
    ]

    enriched = attach_prior_outcomes(trades, "label_21_pos")

    assert enriched[0]["n_prior_trades"] == 0
    assert enriched[0]["prior_win_rate"] is None
    assert enriched[1]["n_prior_trades"] == 1
    assert enriched[1]["prior_win_rate"] == 1.0
    assert enriched[2]["n_prior_trades"] == 2
    assert enriched[2]["prior_win_rate"] == 0.5


def test_build_history_snapshot_excludes_future_events():
    trades = [
        {"insider_key": "insider-x", "as_of_ts": "2024-01-01T09:30:00", "transaction_code": "P"},
        {"insider_key": "insider-x", "as_of_ts": "2024-02-01T09:30:00", "transaction_code": "P"},
        {"insider_key": "insider-x", "as_of_ts": "2024-03-01T09:30:00", "transaction_code": "S"},
    ]

    snapshot = build_history_snapshot(trades, "2024-02-01T09:30:00")

    assert snapshot["insider-x"]["n_prior_buys_2y"] == 1
    assert snapshot["insider-x"]["n_prior_sells_2y"] == 0
