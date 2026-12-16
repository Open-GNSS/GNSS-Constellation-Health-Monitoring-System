"""CSV helper behavior for Almanac logs."""

from almanac import logs as almanac_logs


def test_append_rows_writes_header_when_file_exists_but_is_empty(tmp_path):
    path = tmp_path / "run.csv"
    path.touch()

    almanac_logs.append_rows(
        path,
        ("id", "job", "started", "finished", "result"),
        [{"id": "run-1", "job": "almanac status", "started": "a", "finished": "b", "result": "failed"}],
    )

    text = path.read_text(encoding="utf-8")
    assert text.startswith("id,job,started,finished,result\n")
