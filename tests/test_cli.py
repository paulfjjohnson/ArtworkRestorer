from pathlib import Path

from artwork_restorer.cli import main as cli_main
from artwork_restorer.models import BatchSummary, FileJob, Outcome, ProcessingResult


def test_cli_requires_explicit_input_and_output(capsys):
    assert cli_main([]) == 2
    assert "--input" in capsys.readouterr().err


def test_cli_returns_nonzero_when_any_file_fails(tmp_path, monkeypatch):
    job = FileJob(tmp_path / "a.png", tmp_path / "out.png", Path("a.png"))
    summary = BatchSummary((ProcessingResult(job, Outcome.FAILED, 0, error="bad"),))
    monkeypatch.setattr("artwork_restorer.cli.discover_images", lambda *_: [job.source])
    monkeypatch.setattr("artwork_restorer.cli.run_batch", lambda *_, **__: summary)
    assert cli_main(["--input", str(tmp_path), "--output", str(tmp_path / "out")]) == 1


def test_cli_returns_130_for_cancelled_file(tmp_path, monkeypatch):
    job = FileJob(tmp_path / "a.png", tmp_path / "out.png", Path("a.png"))
    summary = BatchSummary((ProcessingResult(job, Outcome.CANCELLED, 0),))
    monkeypatch.setattr("artwork_restorer.cli.discover_images", lambda *_: [job.source])
    monkeypatch.setattr("artwork_restorer.cli.run_batch", lambda *_, **__: summary)
    assert cli_main(["--input", str(tmp_path), "--output", str(tmp_path / "out")]) == 130


def test_cli_returns_130_for_keyboard_interrupt(tmp_path, monkeypatch):
    monkeypatch.setattr("artwork_restorer.cli.discover_images", lambda *_: [])
    monkeypatch.setattr("artwork_restorer.cli.run_batch", lambda *_, **__: (_ for _ in ()).throw(KeyboardInterrupt))
    assert cli_main(["--input", str(tmp_path), "--output", str(tmp_path / "out")]) == 130


def test_cli_maps_all_setting_options(tmp_path, monkeypatch):
    captured = {}
    monkeypatch.setattr("artwork_restorer.cli.discover_images", lambda *_: [])
    monkeypatch.setattr("artwork_restorer.cli.plan_jobs", lambda *args: captured.update(settings=args[-1]) or [])
    monkeypatch.setattr("artwork_restorer.cli.run_batch", lambda *_, **__: BatchSummary())
    code = cli_main(["--input", str(tmp_path), "--output", str(tmp_path / "out"), "--recursive",
                     "--background", "white", "--no-strict", "--upscale", "lanczos_2x",
                     "--overwrite", "overwrite", "--suffix", "_done"])
    assert code == 0
    settings = captured["settings"]
    assert settings.recursive and not settings.strict
    assert settings.background_mode.value == "white" and settings.suffix == "_done"


def test_cli_rejects_malformed_explicit_config(tmp_path, capsys):
    config = tmp_path / "bad.json"
    config.write_text("{not json", encoding="utf-8")
    code = cli_main(["--input", str(tmp_path), "--output", str(tmp_path / "out"),
                     "--config", str(config)])
    assert code == 2
    assert "config" in capsys.readouterr().err.lower()


def test_cli_reports_every_completed_result_in_mixed_batch(tmp_path, monkeypatch, capsys):
    jobs = [FileJob(tmp_path / name, tmp_path / "out" / name, Path(name))
            for name in ("good.png", "bad.png", "later.png")]
    results = (
        ProcessingResult(jobs[0], Outcome.SUCCESS, 0.1),
        ProcessingResult(jobs[1], Outcome.FAILED, 0.1, error="broken"),
        ProcessingResult(jobs[2], Outcome.SUCCESS, 0.1, warnings=("review",)),
    )
    monkeypatch.setattr("artwork_restorer.cli.discover_images", lambda *_: [job.source for job in jobs])
    monkeypatch.setattr("artwork_restorer.cli.plan_jobs", lambda *_: jobs)

    def continuing_batch(_jobs, _settings, on_progress=None):
        from artwork_restorer.batch import ProgressUpdate
        for index, result in enumerate(results, 1):
            on_progress(ProgressUpdate(index, len(results), result.job.source.name, 0.1, 0, result))
        return BatchSummary(results)

    monkeypatch.setattr("artwork_restorer.cli.run_batch", continuing_batch)
    assert cli_main(["--input", str(tmp_path), "--output", str(tmp_path / "out")]) == 1
    reported = capsys.readouterr().err
    assert all(name in reported for name in ("good.png", "bad.png", "later.png"))
    assert "failed" in reported.lower() and "broken" in reported
