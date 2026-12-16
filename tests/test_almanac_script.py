"""Failure handling for scripts/almanac_status.py."""

import importlib.util
from pathlib import Path

import pytest


def _load_script():
    root = Path(__file__).resolve().parents[1]
    path = root / "scripts" / "almanac_status.py"
    spec = importlib.util.spec_from_file_location("test_almanac_status_script", path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_main_fails_on_unreadable_orbit_gap_before_writing_facts(monkeypatch, tmp_path):
    script = _load_script()
    monkeypatch.setattr(
        script.requests,
        "get",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(script.requests.Timeout("offline")),
    )
    monkeypatch.setattr(
        script,
        "build_facts_and_decisions",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("facts must not be built")),
    )
    monkeypatch.setattr(
        script.almanac_write,
        "append_status_logs",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("facts must not be written")),
    )
    monkeypatch.setattr(
        script.sys,
        "argv",
        [
            "almanac_status.py",
            "--logs-dir",
            str(tmp_path),
            "--run-id",
            "run-1",
            "--written-by",
            "job:test",
        ],
    )

    with pytest.raises(SystemExit) as ended:
        script.main()
    assert ended.value.code == 1

    run_path = tmp_path / "run.csv"
    assert run_path.exists()
    row = run_path.read_text(encoding="utf-8")
    assert "failed: orbit_gap.json" in row
