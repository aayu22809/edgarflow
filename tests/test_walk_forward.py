from datetime import datetime

from edgar_edge.model.walk_forward import generate_walk_forward_folds, validate_fold_temporal_order


def test_walk_forward_fold_boundaries_are_strictly_ordered():
    folds = generate_walk_forward_folds(
        start=datetime(2018, 1, 1),
        end=datetime(2024, 12, 31),
    )

    assert folds
    for fold in folds:
        assert fold.train_start < fold.train_end < fold.calibration_end < fold.test_end


def test_validate_fold_temporal_order_checks_train_before_test():
    fold = generate_walk_forward_folds(
        start=datetime(2018, 1, 1),
        end=datetime(2024, 12, 31),
    )[0]
    rows = [
        {"as_of_ts": "2018-02-01T00:00:00", "as_of_dt": datetime(2018, 2, 1)},
        {"as_of_ts": "2021-02-01T00:00:00", "as_of_dt": datetime(2021, 2, 1)},
    ]

    assert validate_fold_temporal_order(rows, fold) is True
