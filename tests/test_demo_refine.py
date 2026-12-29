"""A reviewer-confirmed improvement becomes the sole generated video."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from autopoc import demo_edit, demo_refine, feature_demo
from autopoc.demo_review import sha
from tests.test_feature_demo import passing_state


def report_card():
    return demo_edit.Edit(
        kind="report card",
        at=1,
        resume=2,
        seconds=4,
        title="Local scope",
        body="One worker was tested.",
        quote="One worker was tested.",
        feedback="Correct the scale claim at one second.",
    )


@pytest.mark.parametrize(
    ("before", "after", "wanted", "content"),
    [
        ("misleading", "clear", "improved", b"corrected"),
        ("needs edits", "needs edits", "no verified improvement", b"first"),
        ("clear", None, "already clear", b"first"),
        ("needs edits", "incomplete", "no verified improvement", b"first"),
    ],
)
def test_feedback_and_final_selection(tmp_path, monkeypatch, before, after, wanted, content):
    report, video = tmp_path / "report.md", tmp_path / "final.mp4"
    out = tmp_path / "private"
    report.write_text("One worker was tested.")
    video.write_bytes(b"first")
    original = sha(video)
    requests = []

    def review(report, video, output, **expected):
        assert not expected.get("expected_video") or expected["expected_video"] == sha(video)
        verdict = before if video.read_bytes() == b"first" else after
        if verdict == "incomplete":
            return {"status": "incomplete", "reason": "model unavailable"}
        path = output / f"{sha(video)}.json"
        path.write_text(
            json.dumps(
                {
                    "sha256": {"report": sha(report), "video": sha(video)},
                    "verdict": verdict,
                    "duration_seconds": 5,
                    "takeaways": [{"seconds": [1], "edit": "Correct the scale claim"}],
                    "viewer": {"account": {"summary": "Scale unclear"}, "windows": []},
                }
            )
        )
        return {"status": "complete", "verdict": verdict, "path": str(path)}

    class Model:
        def ask(self, instruction, evidence, schema):
            requests.append(schema)
            if schema is demo_refine.Improvement:
                return schema(resolved_findings=[], regressions=["Lost the visible result"])
            assert evidence["feedback"]["takeaways"][0]["seconds"] == [1]
            assert evidence["feedback"]["verdict"] == before
            assert evidence["report"] == report.read_text()
            return schema(edits=[report_card()], requires_capture=["A second worker"])

    monkeypatch.setattr(demo_refine, "review_demo", review)
    monkeypatch.setattr(demo_refine, "Reviewer", Model)
    monkeypatch.setattr(
        demo_edit, "render", lambda source, plan, dest: dest.write_bytes(b"corrected")
    )
    receipt = demo_refine.refine(report, video, out, expected_video=original)
    assert receipt["refinement"] == wanted
    assert video.read_bytes() == content
    assert list(tmp_path.rglob("*.mp4")) == [video]
    if after is None:
        assert not requests
    else:
        log = json.loads(Path(receipt["feedback"]).read_text())
        assert log["attempts"][0]["generator_response"]["requires_capture"] == ["A second worker"]
        assert log["attempts"][0]["candidate_review"]["status"] == (
            "incomplete" if after == "incomplete" else "complete"
        )
        if before == after:
            assert len(log["attempts"]) == 2
            assert log["attempts"][1]["assessment"]["regressions"]
        if after != "incomplete":
            count = len(requests)
            assert demo_refine.refine(report, video, out, expected_video=original) == receipt
            assert len(requests) == count
        else:
            assert "selected" not in log
            count = len(requests)
            after = "clear"
            resumed = demo_refine.refine(report, video, out, expected_video=original)
            assert len(requests) == count
            assert resumed["refinement"] == "improved"
            assert video.read_bytes() == b"corrected"


@pytest.mark.parametrize("voiced", [True, False])
def test_draft_publishes_only_the_reviewed_replacement(tmp_path, monkeypatch, voiced):
    state = passing_state()
    state_path, report, clip = (
        tmp_path / "state.yaml",
        tmp_path / "report.md",
        tmp_path / "clip.webm",
    )
    report.write_text("One worker was tested.")
    clip.write_bytes(b"first")
    source_hash = sha(clip)
    demo = state["feature_demo"] = {
        "status": "captured",
        "execution_id": "exec-1",
        "run_id": "run-1",
        "path": str(clip),
        "sha256": source_hash,
        "title": "Worker demo",
    }
    if voiced:
        voiceover = tmp_path / "voiceover.mp4"
        voiceover.write_bytes(b"voiced draft")
        demo["narrated"] = {"status": "generated", "path": str(voiceover), "sha256": sha(voiceover)}
    uploads = []

    def upload(state_path, state, record, path):
        uploads.append(path.read_bytes())
        record.update(
            status="published",
            drive_id="selected",
            drive_folder="private",
            url="https://drive.google.com/file/d/selected/view",
        )
        return record

    def refine(report, video, out, *, expected_video):
        assert expected_video == sha(video)
        assert video == (voiceover if voiced else clip)
        video.write_bytes(b"corrected")
        path = tmp_path / "review.json"
        path.write_text(json.dumps({"sha256": {"video": sha(video)}}))
        return {
            "status": "complete",
            "refinement": "improved",
            "verdict": "clear",
            "path": str(path),
        }

    monkeypatch.setattr(demo_refine, "refine", refine)
    monkeypatch.setattr(feature_demo, "_upload", upload)
    feature_demo.publish(state_path, state, source_hash, draft=True)
    feature_demo.publish(state_path, state, source_hash)
    assert demo["defer_publication"] and not uploads
    final = feature_demo.finalize_demo(state_path, state, report)
    feature_demo.link_report(report, state)
    assert feature_demo.finalize_demo(state_path, state, report) == final
    assert (
        feature_demo.narrate(state_path, state, source_hash, tmp_path / "unused", draft=True)
        == final
    )
    assert uploads == [b"corrected"]
    if voiced:
        assert demo["narrated"]["sha256"] == sha(voiceover) == final["sha256"]
        assert demo["narrated"]["url"] == demo["url"]
    assert report.read_text().count(final["url"]) == 1
    assert state["demo_review"]["refinement"] == "improved"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="Requires ffmpeg")
@pytest.mark.parametrize("extension", ["mp4", "webm"])
def test_renderer_preserves_audible_source_and_format(tmp_path, extension, monkeypatch):
    video, target = tmp_path / "source.mkv", tmp_path / ("edit." + extension)
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=320x180:d=4",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=4",
            "-c:v",
            "ffv1",
            "-c:a",
            "pcm_s16le",
            str(video),
        ],
        check=True,
    )
    monkeypatch.setenv("AUTOPOC_SPEECH_ASSETS", str(tmp_path / "absent"))
    monkeypatch.setattr(
        demo_edit,
        "_card_image",
        lambda edit, image: image.write_bytes(demo_edit.media.frame(video, 0)),
    )
    plan = demo_edit.EditPlan(edits=[report_card()], requires_capture=[])
    demo_edit.validate(plan, 4, "One worker was tested.")
    demo_edit.render(video, plan, target)
    duration, audio, _ = demo_edit.media.inspect_video(target)
    assert duration == pytest.approx(7, abs=0.1) and audio
    assert subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(target),
            "-map",
            "0:a",
            "-ac",
            "1",
            "-t",
            "0.75",
            "-f",
            "s16le",
            "-",
        ]
    ).strip(b"\0")


def test_edits_require_a_report_quote_and_a_real_time():
    plan = demo_edit.EditPlan(edits=[report_card()], requires_capture=[])
    with pytest.raises(ValueError, match="excerpt"):
        demo_edit.validate(plan, 3, "Unrelated report")
    with pytest.raises(ValueError, match="outside"):
        demo_edit.validate(plan, 1, "One worker was tested.")


@pytest.mark.parametrize("voiced", [False, True])
def test_executive_assembly_cannot_fall_back_to_an_earlier_cut(tmp_path, voiced):
    from autopoc.executive_cluster import _publication_slots

    state = passing_state()
    state["feature_demo"] = {
        "run_id": "run-1",
        "execution_id": "exec-1",
        "status": "published",
        "final_cut": {"voiced": voiced, "sha256": "b" * 64, "review": {"refinement": "improved"}},
    }
    path = tmp_path / "state.json"
    path.write_text(json.dumps(state))
    with pytest.raises(ValueError, match="selected final demo"):
        _publication_slots(
            {"run_id": "run-1", "feature_demo_sha256": "a" * 64}, path, "folder", None
        )


def test_improvement_with_outstanding_capture_needs():
    report = {"verdict": "needs edits", "takeaways": [], "viewer": {"account": {}}}

    class Model:
        def ask(self, instruction, evidence, schema):
            return schema(
                resolved_findings=["The newly legible title identifies the project"], regressions=[]
            )

    accepted, assessment = demo_refine.improvement(Model(), report, report)
    assert accepted and assessment["resolved_findings"]


@pytest.mark.parametrize("suffix", [".mp4", ".webm"])
def test_local_export_reviews_each_new_cut_before_delivery(tmp_path, monkeypatch, suffix):
    from autopoc.cli_tools import build_parser

    report = tmp_path / "poc-report.md"
    report.write_text("One worker was tested.")
    source = tmp_path / ("source" + suffix)
    destination = tmp_path / ("final" + suffix)
    destination.write_bytes(b"previous")
    seen = []

    def refine(path, draft, root, *, expected_video):
        assert path == report and sha(draft) == expected_video
        seen.append(draft.read_bytes())
        if len(seen) == 1:
            assert destination.read_bytes() == b"previous"
            draft.write_bytes(b"improved")
            review = root / "review.json"
            review.write_text(json.dumps({"sha256": {"video": sha(draft)}}))
            return {"status": "complete", "path": str(review), "refinement": "improved"}
        return {"status": "incomplete", "reason": "Service unavailable"}

    monkeypatch.setattr(demo_refine, "refine", refine)
    args = build_parser().parse_args(
        ["demo-export", "--source", str(source), "--output", str(destination)]
    )
    source.write_bytes(b"first")
    args.func(args)
    assert destination.read_bytes() == b"improved"
    source.write_bytes(b"new cut")
    args.func(args)
    assert destination.read_bytes() == b"new cut"
    assert seen == [b"first", b"new cut"]
    receipt = json.loads((tmp_path / "demo-reviews" / destination.name / "export.json").read_text())
    assert receipt["demo_review"]["status"] == "incomplete"
    assert not list((tmp_path / "demo-reviews").rglob("draft" + suffix))


@pytest.mark.parametrize("legacy_receipt", [False, True])
def test_export_retry_preserves_verified_improvement_during_outage(
    tmp_path, monkeypatch, legacy_receipt
):
    report = tmp_path / "poc-report.md"
    report.write_text("One worker was tested.")
    source = tmp_path / "source.mp4"
    source.write_bytes(b"original")
    destination = tmp_path / "final.mp4"

    def refine(report, draft, output, *, expected_video):
        draft.write_bytes(b"improved")
        review = output / "review.json"
        review.write_text(json.dumps({"sha256": {"video": sha(draft), "report": sha(report)}}))
        feedback = output / "feedback.json"
        feedback.write_text(
            json.dumps({"source": expected_video, "report": sha(report), "selected": sha(draft)})
        )
        return {
            "status": "complete",
            "refinement": "improved",
            "path": str(review),
            "feedback": str(feedback),
        }

    monkeypatch.setattr(demo_refine, "refine", refine)
    first = demo_refine.export_demo(source, destination, report)
    if legacy_receipt:
        receipt = tmp_path / "demo-reviews" / destination.name / "export.json"
        receipt.write_text(
            json.dumps({key: first[key] for key in ("video", "sha256", "demo_review")})
        )

    def unavailable(*args, **kwargs):
        # A new refinement attempt can overwrite the earlier selection journal.
        Path(first["demo_review"]["feedback"]).write_text("{}")
        raise OSError("Reviewer unavailable")

    monkeypatch.setattr(demo_refine, "refine", unavailable)
    for _ in range(2):
        retried = demo_refine.export_demo(source, destination, report)
        assert destination.read_bytes() == b"improved"
        assert retried["sha256"] == first["sha256"]
        assert retried["demo_review"] == first["demo_review"]


def test_narrated_draft_with_report_is_reviewed_without_upload(tmp_path, monkeypatch):
    from tests.test_feature_demo import narration_setup, ready_report

    _, digest, cues, state, uploads = narration_setup(tmp_path, monkeypatch, "captured")
    reviews = ready_report(tmp_path, state, monkeypatch)

    def speak(argv, **kwargs):
        output = Path(argv[argv.index("--output") + 1])
        output.mkdir()
        (output / "feature-demo.mp4").write_bytes(b"voiced")

    monkeypatch.setattr(feature_demo.subprocess, "run", speak)
    state_path = tmp_path / "state.json"
    receipt = feature_demo.narrate(state_path, state, digest, cues, draft=True)
    assert receipt["review"]["verdict"] == "clear"
    assert len(reviews) == 1 and not uploads
    feature_demo.finalize_demo(state_path, state, tmp_path / "poc-report.md")
    assert len(reviews) == len(uploads) == 1


def test_review_failure_cannot_promote_unverified_media(tmp_path, monkeypatch):
    video = tmp_path / "cut.mp4"
    report = tmp_path / "poc-report.md"
    video.write_bytes(b"original")
    report.write_text("Matching report")

    def outage(*args, **kwargs):
        raise OSError("Review unavailable")

    monkeypatch.setattr(demo_refine, "refine", outage)
    receipt = demo_refine.export_demo(video, video, report)
    assert receipt["demo_review"]["status"] == "incomplete"
    assert video.read_bytes() == b"original"

    def corrupted(report, draft, root, **kwargs):
        draft.write_bytes(b"unverified")
        return {"status": "incomplete"}

    monkeypatch.setattr(demo_refine, "refine", corrupted)
    with pytest.raises(ValueError, match="verified review"):
        demo_refine.export_demo(video, video, report)
    assert video.read_bytes() == b"original"


def test_foreign_report_cannot_drive_edits(tmp_path):
    state = passing_state()
    clip = tmp_path / "demo.webm"
    clip.write_bytes(b"recording")
    state["feature_demo"] = {
        "status": "captured",
        "run_id": "run-1",
        "execution_id": "exec-1",
        "path": str(clip),
        "sha256": sha(clip),
    }
    report = tmp_path / "report.md"
    report.write_text("Unrelated report")
    state["poc_report"] = {"run_id": "other", "canonical_report_path": str(report)}
    with pytest.raises(ValueError, match="different run"):
        feature_demo.publish(tmp_path / "state.json", state, sha(clip))
    assert "final_cut" not in state["feature_demo"]


def test_misleading_final_cut_stays_private(tmp_path, monkeypatch):
    state = passing_state()
    clip = tmp_path / "clip.webm"
    clip.write_bytes(b"captured")
    report = tmp_path / "report.md"
    report.write_text("Gateway readiness")
    state["feature_demo"] = {
        "status": "captured",
        "execution_id": "exec-1",
        "run_id": "run-1",
        "path": str(clip),
        "sha256": sha(clip),
        "reviewed_sha256": sha(clip),
    }
    monkeypatch.setattr(
        demo_refine,
        "select_cut",
        lambda *args: ({"status": "complete", "verdict": "misleading"}, sha(clip)),
    )
    monkeypatch.setattr(
        feature_demo, "_upload", lambda *args: pytest.fail("uploaded misleading video")
    )
    for _ in range(2):
        assert (
            feature_demo.finalize_demo(tmp_path / "state.yaml", state, report)["status"]
            == "withheld"
        )
        feature_demo.link_report(report, state)
    assert report.read_text().count("Video withheld") == 1
