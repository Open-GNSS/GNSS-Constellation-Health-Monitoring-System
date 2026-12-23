"""twitterapi.io credit readings written by scripts/x_credits.py."""
import io
import json
import re
import sys
from pathlib import Path
from urllib import error

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import x_credits  # noqa: E402


def test_with_a_credit_answer_the_script_writes_header_and_line(tmp_path, monkeypatch):
    monkeypatch.setenv(x_credits.costs_settings.CREDITS_KEY_VARIABLE, "secret-key")

    def opener(req, timeout):
        assert timeout == 30
        assert req.get_header("X-api-key") == "secret-key"
        return io.BytesIO(json.dumps({"recharge_credits": 1_999_000}).encode())

    assert x_credits.run(tmp_path, opener=opener) == 0

    lines = (tmp_path / "runs" / "x_credits.csv").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "checked_at,credits_left"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z,1999000", lines[1])


def test_without_the_key_the_script_says_so_and_writes_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(x_credits.costs_settings.CREDITS_KEY_VARIABLE, raising=False)

    assert x_credits.run(tmp_path, opener=lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked without key"))) == 0
    assert not (tmp_path / "runs" / "x_credits.csv").exists()
    assert "no TWITTERAPI_IO_KEY value" in capsys.readouterr().out


def test_http_401_and_non_integer_answers_write_nothing_and_hide_the_key(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(x_credits.costs_settings.CREDITS_KEY_VARIABLE, "super-secret")

    def unauthorized(req, timeout):
        raise error.HTTPError(req.full_url, 401, "unauthorized", hdrs=None, fp=None)

    assert x_credits.run(tmp_path, opener=unauthorized) == 0
    assert not (tmp_path / "runs" / "x_credits.csv").exists()
    assert "super-secret" not in capsys.readouterr().out

    def not_an_int(req, timeout):
        return io.BytesIO(json.dumps({"recharge_credits": "1999000"}).encode())

    assert x_credits.run(tmp_path, opener=not_an_int) == 0
    assert not (tmp_path / "runs" / "x_credits.csv").exists()
    said = capsys.readouterr().out
    assert "super-secret" not in said
    assert "recharge_credits" in said

    def negative(req, timeout):
        return io.BytesIO(json.dumps({"recharge_credits": -1}).encode())

    assert x_credits.run(tmp_path, opener=negative) == 0
    assert not (tmp_path / "runs" / "x_credits.csv").exists()


def test_a_closed_service_says_so_and_writes_no_reading(tmp_path, monkeypatch, capsys):
    # twitterapi.io shut down for good on 19 Dec 2026: every address answers 410 service_discontinued.
    monkeypatch.setenv(x_credits.costs_settings.CREDITS_KEY_VARIABLE, "super-secret")

    def gone(req, timeout):
        raise error.HTTPError(req.full_url, 410, "Gone", hdrs=None, fp=None)

    assert x_credits.run(tmp_path, opener=gone) == 0
    said = capsys.readouterr().out
    assert "closed for good" in said and "no reading written" in said and "super-secret" not in said
    assert not (tmp_path / "runs" / "x_credits.csv").exists()
