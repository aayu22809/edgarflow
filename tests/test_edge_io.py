import json

from edgar_edge.io import read_parquet, read_parquet_meta, write_parquet


def test_write_parquet_creates_sidecar_metadata(tmp_path):
    pd = __import__("pandas")
    frame = pd.DataFrame([{"as_of_dt": "2024-01-01", "feature": 1, "label": 0}])
    out_path = tmp_path / "sample.parquet"

    write_parquet(
        frame,
        out_path,
        metadata={"as_of_max": "2024-01-01T00:00:00", "feature_list": ["feature"], "label_list": ["label"]},
    )

    meta = read_parquet_meta(out_path)
    assert meta["schema_version"] == "v1"
    assert meta["row_count"] == 1
    assert meta["feature_list"] == ["feature"]
    assert meta["label_list"] == ["label"]
    assert read_parquet(out_path).iloc[0]["feature"] == 1
