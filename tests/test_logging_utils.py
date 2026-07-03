import json
from pathlib import Path

from artwork_restorer.logging_utils import SessionLogger
from artwork_restorer.models import FileJob, Outcome, ProcessingResult, ProcessingSettings


def make_result(tmp_path, outcome, warnings=(), error=None):
    job = FileJob(tmp_path / "input.png", tmp_path / "output.png", Path("input.png"))
    return ProcessingResult(job, outcome, 0.25, warnings=warnings, error=error)


def test_session_log_has_settings_and_one_parseable_record_per_file(tmp_path):
    with SessionLogger(tmp_path / "nested", ProcessingSettings(sharpen=7)) as logger:
        logger.log_result(make_result(tmp_path, Outcome.SUCCESS, ("review this",)))
        logger.log_result(make_result(tmp_path, Outcome.FAILED, error="bad\nvalue\rhere"))

    lines = (tmp_path / "nested" / "processing.log").read_text(encoding="utf-8").splitlines()
    header = json.loads(lines[0])
    records = [json.loads(line) for line in lines[1:]]
    assert header["type"] == "settings"
    assert header["settings"]["sharpen"] == 7
    assert [record["outcome"] for record in records] == ["success", "failed"]
    assert records[0]["warnings"] == ["review this"]
    assert records[1]["error"] == "bad value here"
    assert all("timestamp" in line for line in (header, *records))


def test_session_log_appends_and_flushes_each_result(tmp_path):
    folder = tmp_path / "output"
    first = SessionLogger(folder, ProcessingSettings())
    first.log_result(make_result(tmp_path, Outcome.SUCCESS))
    assert "success" in (folder / "processing.log").read_text(encoding="utf-8")
    first.close()

    with SessionLogger(folder, ProcessingSettings()) as second:
        second.log_result(make_result(tmp_path, Outcome.SKIPPED))

    lines = (folder / "processing.log").read_text(encoding="utf-8").splitlines()
    assert sum(json.loads(line).get("type") == "result" for line in lines) == 2
