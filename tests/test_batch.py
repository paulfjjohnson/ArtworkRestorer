from pathlib import Path

from artwork_restorer.batch import CancellationToken, run_batch
from artwork_restorer.models import FileJob, Outcome, ProcessingResult, ProcessingSettings


def two_jobs():
    return [
        FileJob(Path(f"source-{number}.png"), Path(f"out-{number}.png"), Path(f"source-{number}.png"))
        for number in (1, 2)
    ]


def result(job, outcome=Outcome.SUCCESS, elapsed=0.1):
    return ProcessingResult(job, outcome, elapsed)


def test_batch_continues_after_failure():
    outcomes = iter((Outcome.FAILED, Outcome.SUCCESS))

    def processor(job, settings):
        return result(job, next(outcomes))

    summary = run_batch(two_jobs(), ProcessingSettings(), processor=processor)

    assert summary.count(Outcome.FAILED) == 1
    assert summary.count(Outcome.SUCCESS) == 1


def test_cancel_stops_before_next_file_and_preserves_total():
    token = CancellationToken()

    def processor(job, settings):
        token.cancel()
        return result(job)

    summary = run_batch(two_jobs(), ProcessingSettings(), processor=processor, cancellation=token)

    assert len(summary.results) == 2
    assert summary.results[1].outcome == Outcome.CANCELLED


def test_progress_is_monotonic_with_nonnegative_eta():
    updates = []
    jobs = two_jobs()

    run_batch(jobs, ProcessingSettings(), processor=lambda job, settings: result(job), on_progress=updates.append)

    assert [update.current for update in updates] == [1, 2]
    assert all(update.total == 2 for update in updates)
    assert [update.filename for update in updates] == [job.source.name for job in jobs]
    assert all(update.elapsed_seconds >= 0 for update in updates)
    assert all(update.eta_seconds >= 0 for update in updates)


def test_processor_exception_becomes_failed_result_and_batch_continues():
    calls = iter((OSError("broken"), None))

    def processor(job, settings):
        failure = next(calls)
        if failure:
            raise failure
        return result(job)

    summary = run_batch(two_jobs(), ProcessingSettings(), processor=processor)

    assert [item.outcome for item in summary.results] == [Outcome.FAILED, Outcome.SUCCESS]
    assert summary.results[0].error == "OSError: broken"
