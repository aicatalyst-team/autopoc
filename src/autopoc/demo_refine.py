"""Return review findings to the generator and promote an independently improved cut in place."""

import fcntl
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path

from pydantic import BaseModel

from autopoc import demo_edit
from autopoc.capture import _locked, _write
from autopoc.demo_review import VERSION, Reviewer, model_identity, report_content, review_demo, sha


class Improvement(BaseModel):
    resolved_findings: list[str]
    regressions: list[str]


def _feedback(doc):
    return {
        "verdict": doc["verdict"],
        "takeaways": doc["takeaways"],
        "viewer_account": doc["viewer"]["account"],
    }


def edit_plan(model, doc, report, rejected=None):
    err = ""
    for attempt in range(2):
        plan = model.ask(
            "You are the AutoPoC video generator editing this project's current demo. Use the independent review's verdict, report sections, time citations and suggested edits. "
            "Correct the most important misunderstandings. Insert short report-backed cards at natural pauses; replace an unsupported claim including its narration when necessary. "
            "Use a hold only on a visible result that needs reading time. Never fabricate terminal output or imply a report card demonstrates an action. "
            "The viewer saw sampled frames. Never say a command returned no output or a shot was absent solely because the samples missed it. "
            "If visibility is uncertain, request verification in requires_capture and leave the footage intact. "
            "If a requested shot is unavailable, say what needs capture and distinguish reported results from live evidence. "
            "Do not imply every scenario ran on camera. Mention unshown checks only as reported findings. "
            "Keep the limits of the run explicit. Never insert into a spoken sentence or cover a visible result. "
            "Preserve useful footage and the opening and closing. Return edits in timeline order. Each card's quote must occur verbatim in the actual report. "
            "If a prior edit was rejected, use its findings to propose a different correction on the supplied current timeline. Return no edits if the remaining issues all require new footage.",
            {
                "report": report,
                "feedback": _feedback(doc),
                "seconds": doc["duration_seconds"],
                "observations": doc["viewer"]["windows"],
                "validation_feedback": err,
                "rejected_edit": rejected,
            },
            demo_edit.EditPlan,
        )
        try:
            demo_edit.validate(plan, doc["duration_seconds"], report)
            return plan
        except ValueError as exc:
            if attempt:
                raise
            err = str(exc)
    raise AssertionError("unreachable")


def improvement(model, previous, candidate):
    ranks = {"misleading": 0, "needs edits": 1, "clear": 2}
    if (
        candidate["verdict"] == "misleading"
        or ranks[candidate["verdict"]] < ranks[previous["verdict"]]
    ):
        return False, {"reason": "Misleading or lower verdict"}
    if candidate["verdict"] == "clear":
        return True, {"reason": "Independent viewer returned clear"}
    assessment = model.ask(
        "Compare these two independent stakeholder reviews against the same report. Identify specific earlier editing findings resolved by the new cut, and any new material omissions, unsupported claims or losses of visible proof. Only count a regression if the new cut introduced it. A gap already present in the source is an outstanding issue. Cite substantive evidence from both reviews.",
        {"before": _feedback(previous), "after": _feedback(candidate)},
        Improvement,
    )
    accepted = bool(assessment.resolved_findings) and not assessment.regressions
    return accepted, assessment.model_dump()


def refine(report: Path, video: Path, output: Path, **expected):
    """Use the final filename for the accepted media. Trial renders live only in scratch."""
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    identity = hashlib.sha256(
        json.dumps([str(video.resolve()), model_identity(), VERSION, "edit-v1"]).encode()
    ).hexdigest()
    directory = output / ("edit-" + identity)
    directory.mkdir(mode=0o700, exist_ok=True)
    journal = directory / "feedback.json"
    with video.with_name("." + video.name + ".edit.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if video.suffix.lower() not in {".mp4", ".webm"}:
            raise ValueError("Refinement requires an MP4 or WebM output")
        saved = json.loads(journal.read_text()) if journal.is_file() else {}
        # Resume between atomic promotion and saving the new media digest in run state.
        if (
            expected.get("expected_video")
            and expected["expected_video"] == saved.get("source")
            and saved.get("selected")
            and report.is_file()
            and sha(report) == saved.get("report")
            and video.is_file()
            and sha(video) == saved["selected"]
        ):
            expected["expected_video"] = saved["selected"]
        baseline = review_demo(report, video, output, **expected)
        if baseline["status"] != "complete":
            return baseline
        initial = json.loads(Path(baseline["path"]).read_text())
        original = initial["sha256"]["video"]
        if saved.get("report") == initial["sha256"]["report"] and saved.get("selected") == original:
            return baseline | {"refinement": saved["status"], "feedback": str(journal)}
        if baseline["verdict"] == "clear":
            return baseline | {"refinement": "already clear"}
        record = {
            "report": initial["sha256"]["report"],
            "source": original,
            "attempts": [],
            "status": "editing",
        }
        # An incomplete candidate review can reuse the exact validated edit plan.
        retry = (saved.get("attempts") or [{}])[-1]
        retry_plan = None
        if (
            retry.get("retryable")
            and saved.get("source") == original
            and saved.get("report") == record["report"]
            and retry.get("input_review") == baseline["path"]
        ):
            retry_plan = retry.get("generator_response")
        best, source, receipt = initial, video, baseline
        # Use the same filesystem as the deliverable so promotion is a single atomic rename.
        with tempfile.TemporaryDirectory(dir=video.parent, prefix=".demo-edit-") as scratch:
            try:
                model = Reviewer()
                rejected = None
                for number in (1, 2):
                    step = {"input_review": receipt["path"]}
                    record["attempts"].append(step)
                    _write(journal, record)
                    content = report_content(report.read_text())
                    if number == 1 and retry_plan:
                        plan = demo_edit.EditPlan.model_validate(retry_plan)
                        demo_edit.validate(plan, best["duration_seconds"], content)
                    else:
                        plan = edit_plan(model, best, content, rejected)
                    step["generator_response"] = plan.model_dump()
                    if not plan.edits:
                        break
                    candidate = Path(scratch) / f"edit-{number}{video.suffix}"
                    demo_edit.render(source, plan, candidate)
                    inspected = review_demo(
                        report, candidate, output, expected_report=record["report"]
                    )
                    step["candidate_review"] = inspected
                    if inspected["status"] != "complete":
                        step["retryable"] = True
                        break
                    observed = json.loads(Path(inspected["path"]).read_text())
                    step["accepted"], step["assessment"] = improvement(model, best, observed)
                    if not step["accepted"]:
                        rejected = {
                            "plan": step["generator_response"],
                            "candidate_feedback": _feedback(observed),
                            "assessment": step["assessment"],
                        }
                        continue
                    source, best, receipt = candidate, observed, inspected
                    if observed["verdict"] == "clear":
                        break
            except Exception as exc:  # noqa: BLE001 - preserve the last verified cut on editor failure
                record["error"] = type(exc).__name__
            if sha(video) != original or sha(report) != record["report"]:
                raise ValueError("Inputs changed during editing")
            changed = source != video
            record["status"] = "improved" if changed else "no verified improvement"
            record["selected"] = best["sha256"]["video"]
            if not changed and (
                "error" in record or any(a.get("retryable") for a in record["attempts"])
            ):
                record.pop("selected")  # retry a temporary failure on the next invocation
            # Journal first: after a crash a matching selected digest proves promotion succeeded.
            _write(journal, record)
            if changed:
                if sha(source) != record["selected"]:
                    raise ValueError("Candidate bytes changed after review")
                os.replace(source, video)
        result = receipt | {"refinement": record["status"], "feedback": str(journal)}
        if "selected" not in record:
            result["retryable"] = True
        return result


def select_cut(report: Path, video: Path, output: Path, original: str) -> tuple[dict, str]:
    """A reviewer outage is advisory. An unverified change of media is not."""
    try:
        result = refine(report, video, output, expected_video=original)
    except (OSError, ValueError, KeyError) as exc:
        result = {"status": "incomplete", "reason": f"Review unavailable ({type(exc).__name__})"}
    digest = sha(video)
    if digest != original and (
        result.get("status") != "complete"
        or result.get("refinement") != "improved"
        or json.loads(Path(result["path"]).read_text())["sha256"]["video"] != digest
    ):
        raise ValueError("The final cut differs from its verified review")
    return result, digest


def _previous_improvement(
    receipt_path: Path, original: str, report_digest: str | None, *, in_place: bool
) -> dict | None:
    """Find a verified improvement for these inputs, including older export receipts."""
    try:
        receipt = json.loads(receipt_path.read_text())
        review = receipt["demo_review"]
        if review["status"] != "complete" or review.get("refinement") != "improved":
            return None
        selected = receipt["sha256"]
        if "source_sha256" in receipt:
            source_digest = receipt["source_sha256"]
            previous_report = receipt["report_sha256"]
        else:
            feedback_path = Path(review["feedback"]).resolve()
            if not feedback_path.is_relative_to(receipt_path.parent.resolve()):
                return None
            feedback = json.loads(feedback_path.read_text())
            if feedback["selected"] != selected:
                return None
            source_digest, previous_report = feedback["source"], feedback["report"]
        if (
            report_digest
            and report_digest == previous_report
            and (original == source_digest or (in_place and original == selected))
        ):
            return receipt | {"source_sha256": source_digest, "report_sha256": previous_report}
    except (OSError, ValueError, KeyError, TypeError):
        pass  # Missing or unreadable history cannot verify an existing deliverable.
    return None


def export_demo(source: Path, destination: Path, report: Path) -> dict:
    """Finish a local recut through the same feedback loop as the worker."""
    if source.suffix.lower() not in {".mp4", ".webm"} or source.suffix != destination.suffix:
        raise ValueError("Draft and output must use the same MP4 or WebM format")
    if destination.resolve() == report.resolve() or destination.is_symlink():
        raise ValueError("Invalid demo destination")
    root = destination.parent / "demo-reviews" / destination.name
    receipt_path = root / "export.json"
    with _locked(receipt_path):
        original = sha(source)
        report_digest = sha(report) if report.is_file() else None
        in_place = source.resolve() == destination.resolve()
        previous = _previous_improvement(receipt_path, original, report_digest, in_place=in_place)
        # Keep a stable path for the journal, but never follow links or truncate the input.
        draft = root / ("draft" + source.suffix)
        if draft.resolve() in {source.resolve(), report.resolve()}:
            raise ValueError("Draft conflicts with an export input")
        draft.unlink(missing_ok=True)
        try:
            with source.open("rb") as src, draft.open("xb") as dest:
                shutil.copyfileobj(src, dest)
            if sha(draft) != original:
                raise ValueError("Draft changed during export")
            result, digest = select_cut(report, draft, root, original)
            if (sha(report) if report.is_file() else None) != report_digest:
                raise ValueError("Report changed during export")
            if in_place and sha(source) != original:
                raise ValueError("Video changed during export")
            if (
                previous
                and (result["status"] == "incomplete" or result.get("retryable"))
                and destination.is_file()
                and not destination.is_symlink()
                and sha(destination) == previous["sha256"]
            ):
                _write(receipt_path, previous)
                return previous
            draft.chmod(0o600)
            os.replace(draft, destination)
            receipt = {
                "video": str(destination),
                "sha256": digest,
                "source_sha256": original,
                "report_sha256": report_digest,
                "demo_review": result,
            }
            _write(receipt_path, receipt)
            return receipt
        finally:
            draft.unlink(missing_ok=True)


def register_refine(subparsers):
    export = subparsers.add_parser("demo-export", help="Review, refine and deliver a local demo")
    export.add_argument("--source", type=Path, required=True)
    export.add_argument("--output", type=Path, required=True)
    export.add_argument("--report", type=Path)
    export.set_defaults(
        func=lambda args: print(
            json.dumps(
                export_demo(
                    args.source, args.output, args.report or args.output.parent / "poc-report.md"
                )
            )
        )
    )
    p = subparsers.add_parser(
        "demo-refine", help="Revise the supplied MP4 or WebM in place from review feedback"
    )
    for key in ("report", "video", "output-dir"):
        p.add_argument("--" + key, type=Path, required=True)
    p.set_defaults(
        func=lambda args: print(json.dumps(refine(args.report, args.video, args.output_dir)))
    )
