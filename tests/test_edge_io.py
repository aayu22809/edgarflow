import json

from edgar_edge.config import Settings
from edgar_edge.ingest import persist as persist_mod
from edgar_edge.ingest.bulk_ingest import IngestOptions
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


def test_build_and_persist_modeling_table_writes_source_range_metadata(tmp_path, monkeypatch):
    pd = __import__("pandas")
    frame = pd.DataFrame([{"as_of_dt": "2024-01-01T00:00:00", "feature": 1, "label": 0}])

    def _fake_build(start, end, settings, ingest_options=None):
        return frame, {
            "feature_list": ["feature"],
            "label_list": ["label"],
            "source_date_range": [start, end],
            "as_of_min": "2024-01-01T00:00:00",
            "as_of_max": "2024-01-01T00:00:00",
        }, {}

    monkeypatch.setattr(persist_mod, "build_modeling_frame_for_window", _fake_build)
    out_path, _ = persist_mod.build_and_persist_modeling_table(
        "2024-01-01",
        "2024-01-31",
        Settings(sec_user_agent="test-agent", data_dir=tmp_path / "data"),
        out_dir=tmp_path / "processed",
        ingest_options=IngestOptions(),
    )
    meta = read_parquet_meta(out_path)
    assert meta["source_date_range"] == ["2024-01-01", "2024-01-31"]
    assert meta["as_of_min"] == "2024-01-01T00:00:00"
    assert "build_timestamp" in meta
