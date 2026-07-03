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
    monkeypatch.setattr("artwork_restorer.cli.run_batch", lambda *_: summary)
    assert cli_main(["--input", str(tmp_path), "--output", str(tmp_path / "out")]) == 1


def test_cli_returns_130_for_cancelled_file(tmp_path, monkeypatch):
    job = FileJob(tmp_path / "a.png", tmp_path / "out.png", Path("a.png"))
    summary = BatchSummary((ProcessingResult(job, Outcome.CANCELLED, 0),))
    monkeypatch.setattr("artwork_restorer.cli.discover_images", lambda *_: [job.source])
    monkeypatch.setattr("artwork_restorer.cli.run_batch", lambda *_: summary)
    assert cli_main(["--input", str(tmp_path), "--output", str(tmp_path / "out")]) == 130


def test_cli_returns_130_for_keyboard_interrupt(tmp_path, monkeypatch):
    monkeypatch.setattr("artwork_restorer.cli.discover_images", lambda *_: [])
    monkeypatch.setattr("artwork_restorer.cli.run_batch", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
    assert cli_main(["--input", str(tmp_path), "--output", str(tmp_path / "out")]) == 130


def test_cli_maps_all_setting_options(tmp_path, monkeypatch):
    captured = {}
    monkeypatch.setattr("artwork_restorer.cli.discover_images", lambda *_: [])
    monkeypatch.setattr("artwork_restorer.cli.plan_jobs", lambda *args: captured.update(settings=args[-1]) or [])
    monkeypatch.setattr("artwork_restorer.cli.run_batch", lambda *_: BatchSummary())
    code = cli_main(["--input", str(tmp_path), "--output", str(tmp_path / "out"), "--recursive",
                     "--background", "white", "--no-strict", "--upscale", "lanczos_2x",
                     "--overwrite", "overwrite", "--suffix", "_done"])
    assert code == 0
    settings = captured["settings"]
    assert settings.recursive and not settings.strict
    assert settings.background_mode.value == "white" and settings.suffix == "_done"
