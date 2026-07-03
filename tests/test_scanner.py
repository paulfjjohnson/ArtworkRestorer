from pathlib import Path

import pytest

from artwork_restorer.models import OverwritePolicy, ProcessingSettings
from artwork_restorer.scanner import discover_images, plan_jobs


def test_discovery_is_sorted_and_filters_extensions(tmp_path):
    (tmp_path / "b.webp").write_bytes(b"x")
    (tmp_path / "a.PNG").write_bytes(b"x")
    (tmp_path / "ignore.gif").write_bytes(b"x")
    assert [p.name for p in discover_images(tmp_path, False)] == ["a.PNG", "b.webp"]


def test_recursive_discovery_includes_supported_nested_files(tmp_path):
    nested = tmp_path / "nested"
    nested.mkdir()
    (nested / "art.JPEG").write_bytes(b"x")
    assert discover_images(tmp_path, False) == []
    assert discover_images(tmp_path, True) == [nested / "art.JPEG"]


def test_recursive_discovery_excludes_nested_output_subtree(tmp_path):
    source = tmp_path / "source.png"; source.write_bytes(b"x")
    output = tmp_path / "restored"; output.mkdir(); (output / "source_restored.png").write_bytes(b"x")
    assert discover_images(tmp_path, True, excluded_subtree=output) == [source]


def test_recursive_job_preserves_structure(tmp_path):
    source = tmp_path / "in" / "team" / "shirt.jpg"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"x")
    settings = ProcessingSettings(recursive=True, preserve_structure=True)
    jobs = plan_jobs(tmp_path / "in", tmp_path / "out", [source], settings)
    assert jobs[0].destination == tmp_path / "out" / "team" / "shirt_restored.png"
    assert jobs[0].relative_path == Path("team/shirt.jpg")


def test_flat_job_drops_source_subfolders(tmp_path):
    source = tmp_path / "in" / "team" / "shirt.jpg"
    jobs = plan_jobs(
        tmp_path / "in", tmp_path / "out", [source],
        ProcessingSettings(preserve_structure=False, suffix="_clean"),
    )
    assert jobs[0].destination == tmp_path / "out" / "shirt_clean.png"


def test_append_number_avoids_existing_and_planned_collisions(tmp_path):
    output = tmp_path / "out"
    output.mkdir()
    (output / "shirt_restored.png").write_bytes(b"old")
    files = [tmp_path / "in" / "shirt.jpg", tmp_path / "in" / "shirt.png"]
    settings = ProcessingSettings(overwrite=OverwritePolicy.APPEND_NUMBER)
    jobs = plan_jobs(tmp_path / "in", output, files, settings)
    assert [job.destination.name for job in jobs] == [
        "shirt_restored_2.png", "shirt_restored_3.png"
    ]


@pytest.mark.parametrize("policy", [OverwritePolicy.SKIP, OverwritePolicy.OVERWRITE])
def test_flattened_same_stem_collision_is_rejected(policy, tmp_path):
    files = [tmp_path / "in" / "a" / "shirt.jpg", tmp_path / "in" / "b" / "shirt.png"]
    with pytest.raises(ValueError, match="collision"):
        plan_jobs(tmp_path / "in", tmp_path / "out", files,
                  ProcessingSettings(preserve_structure=False, overwrite=policy))


def test_plan_jobs_rejects_source_as_destination(tmp_path):
    source = tmp_path / "art.png"
    with pytest.raises(ValueError, match="source"):
        plan_jobs(tmp_path, tmp_path, [source], ProcessingSettings(suffix=""))


def test_plan_jobs_rejects_suffix_that_escapes_output_root(tmp_path):
    source = tmp_path / "in" / "art.jpg"
    settings = ProcessingSettings(suffix="/../../escaped")
    with pytest.raises(ValueError, match="suffix"):
        plan_jobs(tmp_path / "in", tmp_path / "out", [source], settings)


def test_plan_jobs_rejects_separator_in_direct_settings_suffix(tmp_path):
    source = tmp_path / "in" / "art.jpg"
    with pytest.raises(ValueError, match="suffix"):
        plan_jobs(
            tmp_path / "in", tmp_path / "out", [source],
            ProcessingSettings(suffix=r"bad\folder"),
        )


def test_plan_jobs_rejects_relative_source_path_traversal(tmp_path):
    source = tmp_path / "in" / ".." / "outside.jpg"
    with pytest.raises(ValueError, match="output root"):
        plan_jobs(tmp_path / "in", tmp_path / "out", [source], ProcessingSettings())
