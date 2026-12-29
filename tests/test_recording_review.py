"""The standalone recorder resolves its own project's report and calls the shared reviewer."""

import hashlib
import json
import subprocess
from pathlib import Path

import pytest
import yaml

from autopoc import recorder_review as recorder


@pytest.mark.parametrize("project", ["document-search", "model-serving"])
def test_recorded_projects_follow_their_immutable_report_head(tmp_path, monkeypatch, project):
    run = "trial-42"
    directory = tmp_path / project / "demo"
    directory.mkdir(parents=True)
    video = directory / "demo.webm"
    video.write_bytes(b"final recording")
    revision = hashlib.sha256(project.encode()).hexdigest()
    commit = "a" * 40
    prefix = f"runs/{run}/report/{revision}"
    report = f"# {project} results\n".encode()

    def github(repo, resource, *, raw=False):
        assert repo == f"team/{project}"
        payloads = {
            "git/ref/heads/autopoc-artifacts": {"object": {"sha": commit}},
            f"contents/runs?ref={commit}": [{"name": run, "type": "dir"}],
            f"contents/runs/{run}/heads/report.json?ref={commit}": {
                "kind": "report",
                "run_id": run,
                "revision": revision,
                "path": prefix,
            },
        }
        if resource == f"contents/{prefix}/poc-report.md?ref={commit}":
            assert raw
            return report
        return json.dumps(payloads[resource]).encode()

    def review(path, cut, output):
        assert path.read_bytes() == report and cut == video and output == directory / "reviews"
        return {"status": "complete", "verdict": "clear"}

    monkeypatch.setattr(recorder, "_github", github)
    monkeypatch.setattr(recorder, "refine", review)
    assert recorder.finish_recording(directory, project, None, "team", "")["status"] == "complete"
    mounted = tmp_path / "from-gitlab.md"
    mounted.write_bytes(report)
    assert recorder.finish_recording(directory, project, mounted, None, "")["status"] == "complete"


def test_ambiguous_project_preserves_recording(tmp_path, monkeypatch):
    (tmp_path / "demo.webm").write_bytes(b"recording")

    def github(repo, resource):
        data = (
            {"object": {"sha": "a" * 40}}
            if resource.startswith("git/")
            else [{"name": "first", "type": "dir"}, {"name": "next", "type": "dir"}]
        )
        return json.dumps(data).encode()

    monkeypatch.setattr(recorder, "_github", github)
    completed = recorder.finish_recording(tmp_path, "two-runs", None, "team", "")
    assert completed["status"] == "incomplete"
    assert "--run-id" in completed["reason"]
    assert (tmp_path / "demo.webm").read_bytes() == b"recording"


def test_recorder_job_starts_review_and_mounts_project_inputs():
    script = Path(__file__).resolve().parents[1] / "scripts/record-demo.sh"
    manifest = subprocess.check_output(
        [
            script,
            "example",
            "--report-secret",
            "example-report",
            "--work-pvc",
            "private-work",
            "--dry-run",
        ],
        text=True,
    )
    spec = yaml.safe_load(manifest)["spec"]["template"]["spec"]
    container = spec["containers"][0]
    assert container["command"] == ["/usr/local/bin/record-and-review.sh"]
    env = {entry["name"]: entry for entry in container["env"]}
    assert env["AUTOPOC_RECORDER_REPORT"]["value"].endswith("/poc-report.md")
    assert env["AUTOPOC_REVIEW_PROVIDER"]["valueFrom"]["secretKeyRef"]["optional"]
    volumes = {v["name"]: v for v in spec["volumes"]}
    assert volumes["recording-report"]["secret"]["secretName"] == "example-report"
    assert volumes["work"]["persistentVolumeClaim"]["claimName"] == "private-work"
