"""Safeguards of the Stage 4.4a crash-fault harness (``tools/fault_harness.py``), without terminating anything.

The ordinary quality gate never runs a process-kill scenario: these tests check the refusals, the scratch ownership
rules, the job object and one cooperative worker that runs to a normal exit inside its job.
"""

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO = Path(__file__).resolve().parents[2]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("aspicioqda_fault_harness", REPO / "tools" / "fault_harness.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve annotations through the module registry
    spec.loader.exec_module(module)
    return module


harness = _load()


def test_plan_starts_nothing_and_run_requires_destructive(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert harness.main(["plan"]) == 0
    assert "write_before_commit" in capsys.readouterr().out
    assert harness.main(["run", "--scratch-parent", str(tmp_path)]) == 2
    assert "--destructive is required" in capsys.readouterr().err
    assert harness.main(["run", "--scratch-parent", str(tmp_path), "--destructive", "--repetitions", "6"]) == 2
    assert list(tmp_path.iterdir()) == []  # nothing was created
    assert harness.TERMINATIONS == [0]


def test_unsafe_scratch_parents_are_refused(tmp_path: Path) -> None:
    import _winapi

    target = tmp_path / "real"
    target.mkdir()
    junction = tmp_path / "junction"
    _winapi.CreateJunction(str(target), str(junction))
    cases = {
        "relative": ("scratch_not_absolute", "relative/folder"),
        "missing": ("scratch_missing", str(tmp_path / "missing")),
        "junction": ("scratch_not_a_plain_folder", str(junction)),
        "below_junction": ("scratch_alias", str(junction / ".")),
        "repository": ("scratch_overlaps_repository", str(REPO)),
        "inside_repository": ("scratch_overlaps_repository", str(REPO / "tools")),
    }
    for name, (reason, raw) in cases.items():
        if name == "below_junction":
            (target / "sub").mkdir()
            raw = str(junction / "sub")
        with pytest.raises(harness.HarnessError) as caught:
            harness.validate_scratch_parent(raw)
        assert str(caught.value) == reason, name
    assert harness.validate_scratch_parent(str(target)) == target


def test_the_run_folder_is_owned_and_only_its_contents_are_removed(tmp_path: Path) -> None:
    import _winapi

    run = harness.ScratchRun.create(tmp_path)
    marker = json.loads((run.root / harness.RUN_MARKER).read_text(encoding="ascii"))
    assert marker == {"kind": "aspicioqda-fault-run", "token": run.token}
    folder = run.new_dir("scenario")
    (folder / "file.bin").write_bytes(b"x")
    assert run.remove(folder) is True and not folder.exists()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_bytes(b"keep")
    with pytest.raises(harness.HarnessError, match="remove_outside_run"):
        run.remove(outside)
    linked = run.new_dir("linked")
    _winapi.CreateJunction(str(outside), str(linked / "into-outside"))
    assert run.remove(linked) is False  # a reparse point inside: nothing is removed
    assert (outside / "keep.txt").read_bytes() == b"keep" and linked.exists()
    impostor = harness.ScratchRun(run.root, "0" * 32, run.identity)
    with pytest.raises(harness.HarnessError, match="run_not_owned"):
        impostor.new_dir("x")
    assert outside.exists()


def test_a_job_refuses_unauthorized_termination() -> None:
    job = harness.Job()
    try:
        assert job.active_processes() == 0
        with pytest.raises(harness.HarnessError, match="termination_not_authorized"):
            job.terminate()
    finally:
        job.close()


def test_a_cooperative_worker_runs_inside_its_job_and_exits_normally(tmp_path: Path) -> None:
    """Suspended creation, job assignment before any code runs, the pid check, then a normal exit: no termination."""
    target = tmp_path / "proyecto.aspicio"
    worker = harness.Worker("create", target, "after_publish", tmp_path / "worker.err")
    try:
        assert worker.pid > 0 and worker.job.contains(worker.worker_handle)
        worker.send("GO")
        assert worker.expect("AT after_publish") == "AT after_publish"
        worker.send("CONTINUE")
        assert worker.finish_normally() == "ok"
        assert worker.job.active_processes() == 0
    finally:
        worker.close()
    assert target.exists() and harness.TERMINATIONS == [0]
