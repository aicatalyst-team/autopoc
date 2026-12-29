"""Run-scoped live feature recording, publication, and report links."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

from autopoc.artifacts import _identifier
from autopoc.capture import _write
from autopoc.evidence import sanitize_text

CLIP_NAME = "feature-demo.webm"
# Seven minutes cover several major use cases; Playwright's VP8 stays near 1 Mbit/s.
MAX_DEMO_SECONDS = 420
MAX_CLIP_BYTES = 48 * 1024 * 1024
MAX_CHAPTERS = 6
CREDIT_TEXT = (
    "This is AutoPoC, built and run by the Platform Catalyst team at Red Hat AI Engineering."
)
START = "<!-- autopoc-feature-demo:start -->"
END = "<!-- autopoc-feature-demo:end -->"
DRIVE_URL = re.compile(r"https://drive\.google\.com/file/d/[A-Za-z0-9_-]+/view")


def tests_passed(state: dict) -> bool:
    """Require a deployed workload and the complete, successful recorded test invocation."""
    apply = state.get("apply") or {}
    test = state.get("poc_execute") or {}
    results = test.get("results")
    return (
        apply.get("status") == "completed"
        and isinstance(apply.get("namespace"), str)
        and bool(re.fullmatch(r"[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?", apply["namespace"]))
        and bool(test.get("execution_id"))
        and test.get("capture_status") == "completed"
        and type(test.get("test_exit_code")) is int
        and test["test_exit_code"] == 0
        and isinstance(results, list)
        and bool(results)
        and all(isinstance(item, dict) and item.get("status") == "pass" for item in results)
    )


def validate_demo_cues(cues: list[dict]) -> None:
    from autopoc.executive_story import MARKUP

    if not isinstance(cues, list) or not 1 <= len(cues) <= 36:
        raise ValueError("Expected one to thirty-six short demo narration cues")
    previous = -1
    for cue in cues:
        if not isinstance(cue, dict) or set(cue) != {"at", "text"}:
            raise ValueError("Invalid demo narration cue")
        start, text = cue["at"], cue["text"]
        if (
            type(start) not in (float, int)
            or not 0 <= start < MAX_DEMO_SECONDS + 5
            or start <= previous
            or not isinstance(text, str)
            or not 1 <= len(text.split()) <= 30
            or len(text) > 240
            or not text.isprintable()
            or any(character in text for character in "<>")
            or MARKUP.search(text)
            or sanitize_text(text) != text
        ):
            raise ValueError("Invalid demo narration timestamp or text")
        previous = start


def short_plain_text(value: object, limit: int) -> bool:
    """Accept short on-screen text that cannot form Markdown links, code or markup."""
    return (
        isinstance(value, str)
        and 1 <= len(value) <= limit
        and value == value.strip()
        and value.isprintable()
        and not any(character in value for character in "<>`[]\\")
        and sanitize_text(value) == value
    )


def _strategy() -> tuple[list[str], dict[str, str]]:
    """Return the active strategy's evaluation criteria and official strategy area names."""
    data = Path(os.environ.get("AUTOPOC_DATA_DIR") or Path(__file__).resolve().parents[2] / "data")
    active = yaml.safe_load((data / "strategy_config.yaml").read_text())["active_strategy"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", str(active)):
        raise ValueError("Invalid active strategy name")
    profile = yaml.safe_load((data / "strategies" / f"{active}.yaml").read_text())
    baseline = yaml.safe_load((data / "strategy-baseline.yaml").read_text()) or {}
    criteria = [dimension["name"] for dimension in profile["impact_dimensions"]]
    areas = {area["category"]: area["official_name"] for area in baseline.get("strategy_areas", [])}
    return criteria, areas


def brief(state: dict) -> dict:
    """Collect what AutoPoC's evaluation and plan found, as the source for the storyboard."""
    intake = state.get("intake") or {}
    summary = intake.get("repo_summary")
    features = intake.get("main_features")
    evaluation = state.get("evaluate") or {}
    plan = state.get("poc_plan") or {}
    criteria, areas = _strategy()
    working = {
        item.get("scenario_name")
        for item in (state.get("poc_execute") or {}).get("results") or []
        if isinstance(item, dict) and item.get("status") == "pass"
    }
    return {
        "audience": "Product managers, CTO office stakeholders and business unit managers",
        # Documented capabilities are context, never proof of a passing scenario.
        "project_context": {
            "description": summary if short_plain_text(summary, 600) else "",
            "main_features": [item for item in features if short_plain_text(item, 160)][:5]
            if isinstance(features, list)
            else [],
        },
        "max_seconds": MAX_DEMO_SECONDS,
        "max_chapters": MAX_CHAPTERS,
        "evaluation": {
            key: evaluation.get(key)
            for key in ("status", "relationship", "capability_labels", "strengths", "rationale")
        }
        | {
            "strategy_areas": [
                areas.get(area, area) for area in evaluation.get("strategy_areas") or []
            ],
            "evaluation_path": evaluation.get("evaluation_path"),
        },
        "criteria": criteria,
        "poc_type": plan.get("poc_type"),
        # Features that worked on this deployment; safe to demonstrate live.
        "working_features": [
            {key: scenario.get(key) for key in ("name", "description", "expected_behavior")}
            for scenario in plan.get("scenarios") or []
            if isinstance(scenario, dict) and scenario.get("name") in working
        ],
    }


def validate_storyboard(storyboard: object, state: dict) -> dict:
    """Tie every use case on camera to AutoPoC's evaluation of the project."""
    criteria, _ = _strategy()
    labels = set((state.get("evaluate") or {}).get("capability_labels") or [])
    if (
        not isinstance(storyboard, dict)
        or set(storyboard) - {"evidence", "opening", "overview"}
        != {"problem", "pitch", "takeaway", "chapters"}
        or not all(
            short_plain_text(storyboard[key], 120) for key in ("problem", "pitch", "takeaway")
        )
    ):
        raise ValueError("Expected a storyboard with a short problem, pitch, takeaway and chapters")
    chapters = storyboard["chapters"]
    if not isinstance(chapters, list) or not 1 <= len(chapters) <= MAX_CHAPTERS:
        raise ValueError(f"Expected one to {MAX_CHAPTERS} storyboard chapters")
    for chapter in chapters:
        if not (
            isinstance(chapter, dict)
            and set(chapter) == {"id", "title", "capability", "criterion", "value"}
            and isinstance(chapter["id"], str)
            and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", chapter["id"])
            and short_plain_text(chapter["title"], 60)
            and short_plain_text(chapter["capability"], 40)
            and short_plain_text(chapter["value"], 90)
            and chapter["criterion"] in criteria
        ):
            raise ValueError(
                "Each chapter needs a title, capability, evaluation criterion and value"
            )
        # The evaluation step is non-blocking; without its labels, capabilities are free text.
        if labels and chapter["capability"] not in labels:
            raise ValueError("Use a capability label from AutoPoC's evaluation")
    if len({chapter["id"] for chapter in chapters}) != len(chapters):
        raise ValueError("Storyboard chapter IDs must be unique")
    if "overview" in storyboard:
        overview = storyboard["overview"]
        if (
            not isinstance(overview, dict)
            or set(overview) != {"description", "scope"}
            or not short_plain_text(overview["description"], 100)
            or not short_plain_text(overview["scope"], 90)
        ):
            raise ValueError("Expected a short project description and PoC scope")
    if "opening" in storyboard:
        from autopoc.demo_opening import validate_opening

        validate_opening(storyboard["opening"], short_plain_text)
    if "evidence" in storyboard:
        evidence = storyboard["evidence"]
        if not isinstance(evidence, dict) or set(evidence) != {"setup", "limits", "checks"}:
            raise ValueError("Expected setup, limits and a check map")
        for section in ("setup", "limits"):
            lines = evidence[section]
            if not (
                isinstance(lines, list)
                and 1 <= len(lines) <= 5
                and all(short_plain_text(line, 78) for line in lines)
            ):
                raise ValueError("Use one to five short lines for setup and limits")
        mapping = evidence["checks"]
        ids = [chapter["id"] for chapter in chapters]
        results = (state.get("poc_execute") or {}).get("results") or []
        if not tests_passed(state) or not isinstance(mapping, dict) or len(mapping) != len(results):
            raise ValueError("Map each passing check exactly once")
        names = [row.get("scenario_name") for row in results]
        if not all(short_plain_text(name, 54) for name in names) or set(names) != set(mapping):
            raise ValueError("Check names must match the passing execution and be safe to display")
        if any(target is not None and target not in ids for target in mapping.values()):
            raise ValueError("Map checks to a chapter ID or null for off-camera results")
    return storyboard


NARRATED = "Watch the narrated version"


def add_narrated_link(report: str, url: str) -> str:
    """Point readers of the live recording section to the renderer's narrated cut."""
    if not DRIVE_URL.fullmatch(url) or report.count(START) != 1 or report.count(END) != 1:
        return report
    head, rest = report.split(START)
    block, tail = rest.split(END)
    block = re.sub(rf"\n*\[{NARRATED}(?: with captions)?\]\([^)]*\)\n?", "\n", block).rstrip()
    if f"]({url})" in block:
        return f"{head}{START}{block}\n{END}{tail}"
    return f"{head}{START}{block}\n\n[{NARRATED}]({url})\n{END}{tail}"


def criterion_title(name: str) -> str:
    return name.replace("_", " ").capitalize()


def _current_demo(state: dict) -> dict:
    demo = state.get("feature_demo") or {}
    run_id = (state.get("project") or {}).get("run_id")
    if (
        tests_passed(state)
        and run_id
        and demo.get("run_id") == run_id
        and demo.get("execution_id") == state["poc_execute"]["execution_id"]
    ):
        return demo
    return {}


def published_voiceover(state: dict, verified: dict, folder: str) -> dict | None:
    """Find the worker publication for the sealed run, clip and exact reviewed cues."""
    demo = _current_demo(state)
    narrated = demo.get("narrated") or {}
    file_id = narrated.get("drive_id", "")
    if (
        not verified.get("feature_demo_narration")
        or demo.get("run_id") != verified["run_id"]
        or demo.get("sha256") != verified["feature_demo_sha256"]
        or narrated.get("status") != "published"
        or narrated.get("drive_folder") != folder
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", file_id)
        or not re.fullmatch(r"[0-9a-f]{64}", narrated.get("sha256", ""))
        or narrated.get("url") != f"https://drive.google.com/file/d/{file_id}/view"
    ):
        return None
    cues = narrated.get("cues")
    if cues is None and demo.get("path"):
        # Older workers saved the reviewed cues beside the original capture.
        try:
            review = json.loads(Path(demo["path"]).with_name("narration.json").read_text())
        except (OSError, ValueError):
            return None
        if isinstance(review, dict) and review.get("feature_demo_sha256") == demo["sha256"]:
            cues = review.get("feature_demo_narration")
    if cues != verified["feature_demo_narration"]:
        return None
    return {"file_id": file_id, "worker_sha256": narrated["sha256"]}


def link_report(path: Path, state: dict) -> None:
    """Replace the generated block without changing report prose."""
    original = path.read_text()
    body = re.sub(f"\n*{re.escape(START)}.*?{re.escape(END)}\n?", "", original, flags=re.DOTALL)
    demo = _current_demo(state)
    status = demo.get("status")
    url = demo.get("url") or ""
    # Chapter text was validated at capture as short plain text without Markdown links.
    shown = "".join(
        f"\n- {chapter['title']}: {chapter['value']}"
        f" ({chapter['capability']}; {criterion_title(chapter['criterion'])})"
        for chapter in demo.get("chapters", [])
    )
    shown = f"\n\nMajor use cases shown live on OpenShift:\n{shown}" if shown else ""
    narrated = (demo.get("narrated") or {}).get("url") or ""
    if (
        narrated != url
        and (demo.get("narrated") or {}).get("status") == "published"
        and DRIVE_URL.fullmatch(narrated)
    ):
        shown += f"\n\n[{NARRATED}]({narrated})"
    if (demo.get("final_cut") or {}).get("status") == "withheld":
        block = "## Live use-case recording\n\nVideo withheld because the review found it misleading."
    elif status == "published" and DRIVE_URL.fullmatch(url):
        title = re.sub(r"[\[\]\\\r\n]", " ", sanitize_text(demo["title"]))
        block = f"## Live use-case recording\n\n[{title}]({url}){shown}"
    elif status == "captured":
        block = f"## Live use-case recording\n\nThe scenario passed. Video publication is pending.{shown}"
    elif status == "failed":
        block = "## Live use-case recording\n\nThe feature demo failed. See the independent demo status."
    else:
        block = None
    if block:
        path.write_text(f"{body.rstrip()}\n\n{START}\n{block}\n{END}\n")
    elif body != original:
        path.write_text(body.rstrip() + "\n")


def _sha(path: Path) -> str:
    with path.open("rb") as video:
        return hashlib.file_digest(video, "sha256").hexdigest()


def _verify_clip(path: Path, limit: int) -> float:
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= MAX_CLIP_BYTES:
        raise ValueError("Missing or oversized feature clip")
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
        check=True,
        capture_output=True,
        timeout=10,
    )
    info = json.loads(probe.stdout)
    streams = info["streams"]
    if (
        "webm" not in info["format"]["format_name"]
        or len(streams) != 1
        or streams[0]["codec_type"] != "video"
        or not 0 < float(info["format"]["duration"]) <= limit
    ):
        raise ValueError("Invalid feature clip")
    subprocess.run(
        ["ffmpeg", "-v", "error", "-xerror", "-i", str(path), "-f", "null", "-"],
        check=True,
        capture_output=True,
        timeout=120,
    )
    return float(info["format"]["duration"])


def capture(state_path: Path, state: dict, args: argparse.Namespace) -> dict:
    if not tests_passed(state):
        return {"status": "skipped", "reason": "A complete passing test execution is required"}
    if previous := _current_demo(state):
        if previous["status"] == "in_progress":
            # An orphaned recorder can outlive its worker. Its stdout keeps the
            # log lock until it exits, even after the worker releases the state lock.
            log = previous.get("capture_log")
            if log and Path(log).is_file():
                with Path(log).open("rb") as stream:
                    try:
                        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        return previous
            previous.update(status="failed", reason="Capture was interrupted")
            _write(state_path, state)
        if previous["status"] != "failed" or not getattr(args, "retry", False):
            return previous

    run_id = state["project"]["run_id"]
    execution_id = state["poc_execute"]["execution_id"]
    _identifier(run_id)
    _identifier(execution_id)
    title = args.title.strip()
    if not 1 <= len(title) <= 140 or sanitize_text(title) != title or "\n" in title:
        raise ValueError("Invalid feature demo title")
    if not 5 <= args.timeout <= MAX_DEMO_SECONDS:
        raise ValueError(f"Feature demo timeout must be between 5 and {MAX_DEMO_SECONDS} seconds")
    if not isinstance(args.storyboard, Path) or args.storyboard.is_symlink():
        raise ValueError("Expected an agent-authored storyboard")
    storyboard = validate_storyboard(json.loads(args.storyboard.read_text()), state)

    if getattr(args, "require_opening", False) and "opening" not in storyboard:
        raise ValueError("New recordings require project context and a deployment diagram")
    if getattr(args, "require_opening", False) and "overview" not in storyboard:
        raise ValueError("New recordings require a project description and PoC scope")
    namespace = state["apply"]["namespace"]
    cluster = subprocess.run(
        ["oc", "get", "--raw", "/apis/route.openshift.io/v1", "--request-timeout=10s"],
        check=False,
        capture_output=True,
        timeout=15,
    )
    if cluster.returncode != 0:
        return {"status": "skipped", "reason": "An active OpenShift API is required"}
    if not isinstance(args.script, Path) or not args.script.is_file() or args.script.is_symlink():
        raise ValueError("Expected an agent-authored scenario script")

    base = state_path.parent / "feature-demos"
    base.mkdir(mode=0o700, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="capture-", dir=base))
    path = directory / CLIP_NAME
    story = directory / "story.json"
    _, areas = _strategy()
    strategy = [areas.get(a, a) for a in (state.get("evaluate") or {}).get("strategy_areas") or []]
    story.write_text(json.dumps({**storyboard, "title": title, "strategy": strategy}))
    demo = {
        "run_id": run_id,
        "execution_id": execution_id,
        "title": title,
        "kind": args.kind,
        "chapters": storyboard["chapters"],
        "status": "in_progress",
        "capture_log": str(directory / "capture.log"),
    }
    if previous:
        demo["previous_attempts"] = [
            *previous.get("previous_attempts", []),
            {k: v for k, v in previous.items() if k != "previous_attempts"},
        ]
    state["feature_demo"] = demo
    _write(state_path, state)
    try:
        # Scenario output and browser diagnostics may contain private data.
        with (directory / "capture.log").open("wb") as logs:
            fcntl.flock(logs, fcntl.LOCK_EX)
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "autopoc.feature_recording",
                    str(args.script.resolve()),
                    str(path),
                    args.kind,
                    str(story),
                ],
                cwd=args.script.resolve().parent,
                env={**os.environ, "AUTOPOC_FEATURE_NAMESPACE": namespace},
                stdout=logs,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            try:
                if process.wait(timeout=args.timeout) != 0:
                    raise ValueError("Scenario or recording failed")
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
                raise ValueError("Feature demo timed out") from None
        _verify_clip(path, args.timeout + 5)
        timeline = directory / "timeline.json"
        events = json.loads(timeline.read_text())
        shown = [e.get("id") for e in events if e["event"] == "chapter"]
        completed = {e.get("chapter") for e in events if e["event"] == "step"}
        if completed != set(shown):
            raise ValueError("Every recorded chapter needs a completed step")
        if shown != [chapter["id"] for chapter in storyboard["chapters"]]:
            raise ValueError("Recorded chapters differ from the storyboard")
        demo.update(status="captured", path=str(path), sha256=_sha(path), timeline=str(timeline))
    except (OSError, ValueError, subprocess.SubprocessError, KeyError, TypeError):
        demo.update(status="failed", reason="Scenario or video validation failed")
    _write(state_path, state)
    return demo


def prepare_review(state: dict) -> dict:
    """Produce private image sheets OpenCode can read from the exact saved clip."""
    demo = _current_demo(state)
    if demo.get("status") not in ("captured", "published"):
        return {"status": "skipped", "reason": "No verified recording for this execution"}
    path = Path(demo["path"])
    if path.is_symlink() or _sha(path) != demo["sha256"]:
        raise ValueError("Feature demo bytes differ from the captured recording")
    sheets = path.parent / "review"
    sheets.mkdir(mode=0o700, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-y",
            "-i",
            str(path),
            "-vf",
            "fps=1,scale=640:-2,tile=2x4",
            "-start_number",
            "1",
            str(sheets / "sheet-%03d.png"),
        ],
        check=True,
        capture_output=True,
        timeout=120,
    )
    images = sorted(str(image) for image in sheets.glob("sheet-*.png"))
    if not images:
        raise ValueError("No feature demo review frames were generated")
    # Exact chapter and command times let narration cues match the visible action.
    timeline = json.loads(Path(demo["timeline"]).read_text()) if demo.get("timeline") else []
    return {"sha256": demo["sha256"], "images": images, "timeline": timeline}


def _upload(state_path: Path, state: dict, record: dict, path: Path) -> dict:
    """Upload a verified file once to the private artifact folder; retries reuse its Drive ID."""
    from autopoc.tools.google_drive_tools import create_google_drive_service

    folder = os.environ.get("AUTOPOC_EXECUTIVE_FOLDER_ID") or os.environ.get(
        "GOOGLE_DOCS_FOLDER_ID"
    )
    credentials = os.environ.get("AUTOPOC_SHEET_CREDENTIALS")
    if not (folder and credentials and Path(credentials).is_file()):
        return {**record, "reason": "No private artifact destination is configured"}
    drive = create_google_drive_service(credentials)
    if not record.get("drive_id"):
        record.update(drive_id=drive.allocate_file_id(), drive_folder=folder)
        _write(state_path, state)
    if record["drive_folder"] != folder:
        raise ValueError("Feature demo upload destination changed")
    receipt = drive.upload_file_once(str(path), record["drive_id"], folder)
    url = f"https://drive.google.com/file/d/{receipt['file_id']}/view"
    if receipt["sha256"] != record["sha256"] or not DRIVE_URL.fullmatch(url):
        raise ValueError("Unexpected Drive publication receipt")
    record.update(status="published", url=url)
    _write(state_path, state)
    return record


def _reviewed_clip(demo: dict, reviewed_sha256: str) -> Path:
    path = Path(demo["path"])
    if path.is_symlink() or _sha(path) != demo["sha256"] or reviewed_sha256 != demo["sha256"]:
        raise ValueError("Feature demo bytes differ from the reviewed recording")
    return path


def _finish_when_ready(state_path: Path, state: dict, cut: dict, *, draft=False) -> dict:
    """A report can precede the recording on a rerun, or follow it in a new run."""
    report = state.get("poc_report") or {}
    if report.get("run_id") and report["run_id"] != state["project"]["run_id"]:
        raise ValueError("Report belongs to a different run")
    path = report.get("canonical_report_path")
    if not path or not Path(path).is_file():
        return cut
    if (
        report.get("canonical_report_sha256")
        and _sha(Path(path)) != report["canonical_report_sha256"]
    ):
        raise ValueError("Canonical report differs from the recorded run digest")
    return finalize_demo(state_path, state, Path(path), upload=not draft)


def publish(state_path: Path, state: dict, reviewed_sha256: str, *, draft=False) -> dict:
    """Upload only the visually reviewed clip and make retries reuse its Drive ID."""
    demo = _current_demo(state)
    if demo.get("final_cut"):
        return _finish_when_ready(state_path, state, demo["final_cut"], draft=draft)
    if demo.get("status") == "published":
        return demo
    if demo.get("status") != "captured":
        return {"status": "skipped", "reason": "No verified recording for this execution"}
    _reviewed_clip(demo, reviewed_sha256)
    demo.update(reviewed_sha256=reviewed_sha256, defer_publication=True)
    _write(state_path, state)
    return demo if draft else _finish_when_ready(state_path, state, demo)


def narrate(
    state_path: Path, state: dict, reviewed_sha256: str, cues_path: Path, *, draft=False
) -> dict:
    """Voice the reviewed clip with Heart at the reviewed times and publish the narrated cut.

    Render locally even when the report is still being written. Review the result
    as soon as both inputs exist. A failure leaves the silent capture intact.
    """
    demo = _current_demo(state)
    if demo.get("status") not in ("captured", "published"):
        return {"status": "skipped", "reason": "No verified recording for this execution"}
    if demo.get("final_cut"):
        return _finish_when_ready(state_path, state, demo["final_cut"], draft=draft)
    narrated = demo.get("narrated") or {}
    if narrated.get("status") == "published":
        return narrated
    clip = _reviewed_clip(demo, reviewed_sha256)
    demo.update(reviewed_sha256=reviewed_sha256, defer_publication=True)
    _write(state_path, state)
    output = clip.parent / "narrated"
    video = output / "feature-demo.mp4"
    # A reserved Drive ID belongs to the exact generated bytes; resume their upload.
    if not (narrated.get("drive_id") and video.is_file() and _sha(video) == narrated["sha256"]):
        cues = json.loads(cues_path.read_text())
        validate_demo_cues(cues)
        if demo.get("timeline"):
            events = json.loads(Path(demo["timeline"]).read_text())
            if events and events[0].get("event") == "credit" and events[0].get("voiceover"):
                credit = {"at": round(events[0]["at"] + 0.25, 2), "text": CREDIT_TEXT}
                if cues[0] != credit:
                    if cues[0]["at"] < events[0]["end"]:
                        raise ValueError("Start project narration at the intro after the credit")
                    cues.insert(0, credit)
                    validate_demo_cues(cues)
        review = clip.parent / "narration.json"
        review.write_text(
            json.dumps({"feature_demo_sha256": demo["sha256"], "feature_demo_narration": cues})
        )
        shutil.rmtree(output, ignore_errors=True)
        try:
            subprocess.run(
                [
                    os.environ.get("AUTOPOC_SPEECH_PYTHON", "/opt/autopoc/speech-venv/bin/python"),
                    "-m",
                    "autopoc.demo_voiceover",
                    "--clip",
                    str(clip),
                    "--review",
                    str(review),
                    "--assets",
                    os.environ.get("AUTOPOC_SPEECH_ASSETS", "/opt/autopoc/speech-assets"),
                    "--output",
                    str(output),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=900,
            )
            narrated = {
                "status": "generated",
                "path": str(video),
                "sha256": _sha(video),
                "cues": cues,
            }
        except subprocess.CalledProcessError as error:
            reason = (
                "The narration is longer than the recorded action; shorten or move cues"
                if "Shorten the demo narration" in (error.stderr or "")
                else "Narration failed"
            )
            narrated = {"status": "failed", "reason": reason}
        except (OSError, subprocess.SubprocessError):
            narrated = {"status": "failed", "reason": "Narration failed"}
        demo["narrated"] = narrated
        _write(state_path, state)
        if narrated["status"] == "failed":
            return narrated
    return _finish_when_ready(state_path, state, narrated, draft=draft)


def finalize_demo(state_path: Path, state: dict, report: Path, *, upload=True) -> dict:
    """Finish the selected media before reserving a durable ID for its exact bytes."""
    from autopoc.demo_refine import select_cut
    from autopoc.demo_review import report_content

    demo = _current_demo(state)
    final = demo.get("final_cut")
    report_digest = hashlib.sha256(report_content(report.read_text()).encode()).hexdigest()
    if (
        final
        and not final.get("drive_id")
        and (
            final["review"].get("status") == "incomplete"
            or final["review"].get("retryable")
            or final["report_content_sha256"] != report_digest
        )
    ):
        final = None
    if final is None:
        voiced = demo.get("narrated") or {}
        use_voice = voiced.get("status") == "generated"
        cut = voiced if use_voice else demo
        path = Path(cut["path"])
        digest = cut["sha256"]
        if not use_voice and demo.get("reviewed_sha256") != digest:
            raise ValueError("Finalization requires the visually approved capture")
        result, final_digest = select_cut(
            report,
            path,
            state_path.parent
            / "demo-reviews"
            / hashlib.sha256(demo["run_id"].encode()).hexdigest()[:16],
            digest,
        )
        cut["sha256"] = final_digest
        if not use_voice:
            demo["reviewed_sha256"] = final_digest
        final = {
            "path": str(path),
            "sha256": final_digest,
            "status": "generated",
            "voiced": use_voice,
            "report_content_sha256": report_digest,
            "review": result,
        }
        demo["final_cut"] = final
        state["demo_review"] = result
        _write(state_path, state)
    if _sha(Path(final["path"])) != final["sha256"]:
        raise ValueError("Final file differs from the approved delivery")
    if final["review"].get("verdict") == "misleading":
        final["status"] = "withheld"
        _write(state_path, state)
        return final
    if not upload:
        return final
    if final["status"] != "published":
        try:
            _upload(state_path, state, final, Path(final["path"]))
        except Exception:  # noqa: BLE001 - preserve reserved ID and report generation after upload failure
            return final
    if final["status"] == "published":
        demo.update(status="published", url=final["url"])
        if final["voiced"]:
            demo["narrated"].update(
                {k: final[k] for k in ("status", "drive_id", "drive_folder", "url", "sha256")}
            )
        _write(state_path, state)
    return final


def finish_pending_demo(state_path: Path, state: dict, report: Path) -> dict | None:
    """Complete review when the staged report arrives, before any upload."""
    demo = _current_demo(state)
    if not demo.get("defer_publication"):
        return None
    try:
        return finalize_demo(state_path, state, report)["review"]
    except (OSError, ValueError, KeyError) as error:
        state["demo_review"] = {
            "status": "incomplete",
            "reason": f"Final cut verification failed ({type(error).__name__})",
        }
        _write(state_path, state)
        return state["demo_review"]


def finalize_report_video(state_path: Path, run_id: str, report: Path) -> dict | None:
    """Handle report publication even if the agent omitted the explicit link step."""
    from autopoc.capture import _locked

    try:
        with _locked(state_path.with_name(state_path.name + ".feature-demo")):
            state = yaml.safe_load(state_path.read_text()) or {}
            demo = _current_demo(state)
            if demo.get("run_id") != run_id or not demo.get("defer_publication"):
                return None
            receipt = finish_pending_demo(state_path, state, report)
            link_report(report, state)
            return receipt
    except (OSError, ValueError, KeyError, yaml.YAMLError) as error:
        return {
            "status": "incomplete",
            "reason": f"Demo finalization failed ({type(error).__name__})",
        }


def register_feature_demo_commands(subparsers) -> None:
    def command(args: argparse.Namespace) -> None:
        from autopoc.capture import _locked

        with _locked(args.state.with_name(args.state.name + ".feature-demo")):
            state = yaml.safe_load(args.state.read_text())
            if args.command == "feature-demo-capture":
                result = capture(args.state, state, args)
            elif args.command == "feature-demo-publish":
                result = publish(args.state, state, args.reviewed_sha256, draft=args.draft)
            elif args.command == "feature-demo-narrate":
                result = narrate(
                    args.state, state, args.reviewed_sha256, args.cues, draft=args.draft
                )
            elif args.command == "feature-demo-review":
                result = prepare_review(state)
            elif args.command == "feature-demo-brief":
                result = brief(state)
            else:
                review = finish_pending_demo(args.state, state, args.report)
                link_report(args.report, state)
                result = {"report": str(args.report), "demo_review": review}
        print(json.dumps(result))

    runner = subparsers.add_parser("feature-demo-capture")
    runner.add_argument("--script", type=Path, required=True)
    runner.add_argument("--kind", choices=("cli", "ui"), required=True)
    runner.add_argument("--storyboard", type=Path, required=True)
    runner.add_argument("--title", required=True)
    runner.add_argument(
        "--require-opening", action="store_true", help="Require the Slidev deployment walkthrough"
    )
    runner.add_argument("--retry", action="store_true", help="Retry a failed capture")
    runner.add_argument("--timeout", type=int, default=MAX_DEMO_SECONDS)
    briefer = subparsers.add_parser("feature-demo-brief")
    reviewer = subparsers.add_parser("feature-demo-review")
    uploader = subparsers.add_parser("feature-demo-publish")
    uploader.add_argument(
        "--draft",
        action="store_true",
        help="Approve capture and defer upload until report-driven editing finishes",
    )
    uploader.add_argument("--reviewed-sha256", required=True)
    narrator = subparsers.add_parser("feature-demo-narrate")
    narrator.add_argument(
        "--draft", action="store_true", help="Generate narration locally for report-driven editing"
    )
    narrator.add_argument("--reviewed-sha256", required=True)
    narrator.add_argument("--cues", type=Path, required=True)
    linker = subparsers.add_parser("feature-demo-link")
    linker.add_argument("--report", type=Path, required=True)
    for parser in (runner, briefer, reviewer, uploader, narrator, linker):
        parser.add_argument("--state", type=Path, required=True)
        parser.set_defaults(func=command)
