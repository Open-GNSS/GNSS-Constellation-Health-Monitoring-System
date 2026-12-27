"""The published files in the Almanac: what a job sends, what a reader accepts (almanac/files.py), and the jobs' own steps."""
import gzip
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

import pytest
import requests

from almanac import files

ROOT = Path(__file__).resolve().parent.parent


class Reply:
    def __init__(self, status=200, body=b"", value=None):
        self.status_code, self.content = status, body if value is None else json.dumps(value).encode()
        self.text = self.content.decode(errors="replace")

    def json(self):
        return json.loads(self.content)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


class Almanac:
    """Answers as the Worker does; `trouble` is answered, or raised, first."""
    def __init__(self, *trouble):
        self.trouble, self.asked, self.stored, self.current = list(trouble), [], {}, []

    def request(self, method, url, data, headers, timeout, allow_redirects):
        assert headers["Authorization"] == "Bearer secret" and not allow_redirects
        path = url.removeprefix("https://almanac.opengnss.org")
        self.asked.append((method, path))
        if self.trouble:
            trouble = self.trouble.pop(0)
            if isinstance(trouble, Exception):
                raise trouble
            return trouble
        if method == "PUT":
            self.stored[path.removeprefix("/v1/")] = data
            return Reply(value={"key": path, "size": len(data)})
        batch = json.loads(data)
        self.current = [{**file, "key": f"files/{file['name']}/{file['day'] or 'current'}/{file['sha256']}.json.gz",
                         "size": 1, "made_at": batch["made_at"], "run": batch["run"]} for file in batch["files"]]
        assert all(entry["key"] in self.stored for entry in self.current)
        return Reply(value={"files": self.current})

    def get(self, url, timeout):
        path = url.removeprefix("https://almanac.opengnss.org/v1/")
        if path == "files":
            return Reply(value={"schema": files.SCHEMA, "files": self.current})
        return Reply(body=self.stored[path]) if path in self.stored else Reply(404)


def written(folder, name, value):
    (folder / name).write_text(json.dumps(value))
    return folder / name


def test_what_is_sent_is_what_is_read_back(tmp_path, monkeypatch):
    monkeypatch.delenv("ALMANAC_URL", raising=False)
    monkeypatch.setenv("GITHUB_RUN_ID", "77")
    paths = [written(tmp_path, "GPS-2026-12-27.json", {"day": "2026-12-27"}), written(tmp_path, "GPS-fine-2026-12-27.json", {"fine": 1})]
    almanac = Almanac()
    files.send(paths, "coverage-", "secret", almanac)

    assert [method for method, _ in almanac.asked] == ["PUT", "PUT", "POST"]   # named together, after every file is stored
    current = files.catalogue(almanac)
    assert set(current) == {("coverage-GPS", "2026-12-27"), ("coverage-GPS-fine", "2026-12-27")}
    entry = current["coverage-GPS", "2026-12-27"]
    assert entry["run"] == "77" and files.fetch(entry, almanac) == {"day": "2026-12-27"}


def test_a_file_that_is_not_the_one_the_catalogue_names_is_not_read(tmp_path):
    almanac = Almanac()
    files.send([written(tmp_path, "orbit_gap.json", {"day": "d"})], token="secret", session=almanac)
    entry = files.catalogue(almanac)["orbit_gap", None]
    almanac.stored[entry["key"]] = gzip.compress(b'{"day": "another"}')
    with pytest.raises(files.FilesError, match="SHA-256"):
        files.fetch(entry, almanac)
    for body in (b"not gzip", gzip.compress(b"not json"), gzip.compress(b"[]"), gzip.compress(b"{}"), gzip.compress(b'{"a": 1}')[:-9]):
        almanac.stored[entry["key"]] = body
        with pytest.raises(files.FilesError):
            files.fetch({**entry, "sha256": hashlib.sha256(body).hexdigest()}, almanac)
    del almanac.stored[entry["key"]]
    with pytest.raises(files.FilesError):
        files.fetch(entry, almanac)


@pytest.mark.parametrize("answer", [{"schema": "another", "files": []}, {"schema": files.SCHEMA}, [], {"schema": files.SCHEMA, "files": [{}]}])
def test_a_catalogue_of_another_shape_is_refused(answer, monkeypatch):
    almanac = Almanac()
    monkeypatch.setattr(almanac, "get", lambda url, timeout: Reply(value=answer))
    with pytest.raises(files.FilesError):
        files.catalogue(almanac)


def test_a_send_is_tried_again_for_trouble_that_passes_and_never_for_a_refusal(tmp_path):
    path = written(tmp_path, "orbit_gap.json", {"day": "d"})
    waits = []
    almanac = Almanac(requests.Timeout(), Reply(503), Reply(200, b"<html>"))
    assert files.send([path], token="secret", session=almanac, sleep=waits.append)
    assert tuple(waits) == files.SEND_WAITS

    waits.clear()
    with pytest.raises(files.FilesError, match="after 4 tries"):
        files.send([path], token="secret", session=Almanac(*[Reply(503)] * 4), sleep=waits.append)
    assert tuple(waits) == files.SEND_WAITS

    almanac = Almanac(Reply(422, b"refused"))
    with pytest.raises(files.FilesError, match="422: refused"):
        files.send([path], token="secret", session=almanac, sleep=waits.append)
    assert len(almanac.asked) == 1


def test_nothing_is_sent_when_one_file_is_empty_or_not_json(tmp_path):
    good = written(tmp_path, "GPS-2026-12-27.json", {"day": "d"})
    for value in ({}, [], None):
        almanac = Almanac()
        with pytest.raises(ValueError):
            files.send([good, written(tmp_path, "NavIC-2026-12-27.json", value)], token="secret", session=almanac)
        assert not almanac.asked


def test_the_command_says_why_and_exits_1(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("ALMANAC_TOKEN_REGISTRY", raising=False)
    monkeypatch.setattr("sys.argv", ["files", str(written(tmp_path, "orbit_gap.json", {"day": "d"}))])
    with pytest.raises(SystemExit) as stopped:
        files.main()
    assert stopped.value.code == 1 and "::error::Not in the Almanac: ALMANAC_TOKEN_REGISTRY" in capsys.readouterr().out


SENDS = {"coverage-map.yml": 1, "uere-map.yml": 1, "rinex-check.yml": 1, "archive.yml": 2}


@pytest.mark.parametrize("name", SENDS)
def test_each_job_sends_after_its_own_publishing_and_before_it_reports(name):
    text = (ROOT / ".github/workflows" / name).read_text()
    jobs = re.split(r"\n  (?=[a-z-]+:\n)", text.split("\njobs:\n", 1)[1])
    sends = [job for job in jobs if "python -m almanac.files" in job]
    assert len(sends) == SENDS[name]
    for job in sends:
        assert job.index("git push") < job.index("python -m almanac.files") < job.index("hc-ping.com")
        step = job[job.index("to the Almanac\n"):]
        assert "continue-on-error" not in step   # a failed send must turn the job red, so its check emails


def test_the_orbit_check_sends_what_it_made_under_the_branchs_names(tmp_path):
    """The step's own commands, with a python that lists the folder it is given."""
    text = (ROOT / ".github/workflows/rinex-check.yml").read_text()
    step = text.split("- name: Send them to the Almanac\n", 1)[1].split("\n      - name:", 1)[0]
    command = "\n".join(line[10:] for line in step.split("run: |\n", 1)[1].splitlines())
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/python").write_text('#!/bin/sh\nls "$3"\n')
    (tmp_path / "bin/python").chmod(0o755)
    expected = ["fitted_orbits.json", "orbit_gap.json"]
    for made in (["gap.json", "fitted.json"], ["signals.json", "fit_accuracy.json"]):
        for file in made:
            (tmp_path / file).write_text("{}")
        done = subprocess.run(["bash", "-e", "-c", command], capture_output=True, text=True,
                              env={"PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "RUNNER_TEMP": str(tmp_path)})
        assert done.stdout.split() == expected, done.stderr
        expected = ["fit_accuracy.json", "fitted_orbits.json", "orbit_gap.json", "signals_heard.json"]
        subprocess.run(["rm", "-r", str(tmp_path / "almanac")], check=True)
