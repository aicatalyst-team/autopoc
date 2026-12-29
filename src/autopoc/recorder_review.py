"""Review the standalone recorder's final video using the corresponding project report."""

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from autopoc.artifacts import BRANCH, _identifier
from autopoc.demo_refine import refine


def _github(project_repo: str, resource: str, *, raw=False) -> bytes:
    accept = "application/vnd.github.raw+json" if raw else "application/vnd.github+json"
    return subprocess.run(
        ["gh", "api", "-H", f"Accept: {accept}", f"repos/{project_repo}/{resource}"],
        check=True,
        capture_output=True,
        timeout=45,
    ).stdout


def fetch_report(repo: str, run_id: str, destination: Path) -> None:
    """Pin all reads to one artifact snapshot and follow the run's report head."""
    commit = json.loads(_github(repo, f"git/ref/heads/{BRANCH}"))["object"]["sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Invalid artifact commit")
    if not run_id:
        runs = json.loads(_github(repo, f"contents/runs?ref={commit}"))
        candidates = [entry["name"] for entry in runs if entry["type"] == "dir"]
        if len(candidates) != 1:
            raise ValueError("Supply --run-id or --report-secret to identify the matching report")
        run_id = candidates[0]
    _identifier(run_id)
    prefix = f"runs/{run_id}"
    pointer = json.loads(
        _github(repo, f"contents/{prefix}/heads/report.json?ref={commit}", raw=True)
    )
    revision = pointer["revision"]
    expected = f"{prefix}/report/{revision}"
    if (
        not re.fullmatch(r"[a-f0-9]{64}", revision)
        or pointer.get("kind") != "report"
        or pointer.get("run_id") != run_id
        or pointer.get("path") != expected
    ):
        raise ValueError("Invalid report head for this run")
    destination.write_bytes(
        _github(repo, f"contents/{expected}/poc-report.md?ref={commit}", raw=True)
    )


def finish_recording(
    directory: Path, project: str, report: Path | None, owner: str | None, run_id: str
) -> dict:
    video = directory / "demo.webm"
    if not video.is_file():
        return {"status": "incomplete", "reason": "The recorder produced no final video"}
    if report is not None:
        return refine(report, video, directory / "reviews")
    if not owner:
        return {
            "status": "incomplete",
            "reason": "Supply a report Secret or configure GITHUB_ORG for this project",
        }
    with tempfile.TemporaryDirectory(dir=directory, prefix="review-report-") as staging:
        report = Path(staging) / "poc-report.md"
        try:
            fetch_report(f"{owner}/{project}", run_id, report)
        except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError) as exc:
            reason = (
                str(exc)
                if type(exc) is ValueError
                else "Could not read the run's report from its artifact branch"
            )
            return {"status": "incomplete", "reason": reason}
        return refine(report, video, directory / "reviews")


def main():
    project = os.environ["AUTOPOC_PROJECT_NAME"]
    work = Path(os.getenv("AUTOPOC_WORK_DIR", "/tmp/autopoc")) / project / "demo"
    mounted = os.getenv("AUTOPOC_RECORDER_REPORT")
    receipt = finish_recording(
        work,
        project,
        Path(mounted) if mounted else None,
        os.getenv("GITHUB_ORG"),
        os.getenv("AUTOPOC_REVIEW_RUN_ID", ""),
    )
    print(json.dumps({"demo_review": receipt}))


if __name__ == "__main__":
    main()
