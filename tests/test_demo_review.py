import json
from pathlib import Path

import pytest

from autopoc import demo_review as review
from autopoc import demo_review_media as media
from autopoc.cli_tools import build_parser


class TestViewer:
    """A deterministic vision backend for testing isolation and citation handling."""

    def ask(self, instruction, evidence, schema, image=None):
        if schema is not review.Comparison:
            assert "REPORT_ONLY" not in str(evidence)
        if schema is review.Window:
            assert image == b"sheet" and evidence["actual_transcript"][0]["text"] == "actual speech"
            return schema(seen="a shell", heard="a result", unclear="the output", inspect_frame=1)
        if schema is review.Detail:
            assert image == b"frame"
            return schema(visible_evidence="terminal command")
        if schema is review.Account:
            return schema(summary="I saw a shell.", uncertainties=["Was the result shown?"])
        assert "OLD_RECORDING" not in evidence["report"]
        rows = []
        for topic in ["purpose", "setup", "use case", "outcome", "limitation"]:
            rows.append(
                {
                    "topic": topic,
                    "takeaway": topic,
                    "section": "REPORT_ONLY",
                    "evidence": "shown",
                    "seconds": [1],
                    "assessment": "Visible",
                    "severity": "none",
                    "edit": "",
                }
            )
        return schema(takeaways=rows)


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    report = tmp_path / "report.md"
    report.write_text(
        "# REPORT_ONLY\nControlled pilot\n<!-- autopoc-feature-demo:start -->\n## OLD_RECORDING\n<!-- autopoc-feature-demo:end -->"
    )
    video = tmp_path / "demo.mp4"
    video.write_bytes(b"movie")
    monkeypatch.setattr(review, "Reviewer", TestViewer)
    monkeypatch.setattr(media, "inspect_video", lambda path: (397.4, True, [0]))
    monkeypatch.setattr(
        media, "transcribe", lambda *args: [{"start": 0, "end": 3, "text": "actual speech"}]
    )
    monkeypatch.setattr(media, "sample_times", lambda *args: [1])
    monkeypatch.setattr(media, "frame", lambda *args: b"frame")
    monkeypatch.setattr(media, "contact_sheet", lambda frames: b"sheet")
    return report, video, tmp_path / "reviews"


def test_review_from_cli_and_cache(sandbox, monkeypatch, capsys):
    report, video, out = sandbox
    args = build_parser().parse_args(
        ["demo-review", "--report", str(report), "--video", str(video), "--output-dir", str(out)]
    )
    args.func(args)
    receipt = json.loads(capsys.readouterr().out)
    path = Path(receipt["path"])
    assert receipt["verdict"] == "clear"
    assert json.loads(path.read_text())["duration_seconds"] == 397.4
    assert "0:01" in path.with_suffix(".md").read_text()
    assert path.parent.stat().st_mode & 0o077 == 0
    monkeypatch.setattr(media, "transcribe", lambda *a: pytest.fail("should reuse review"))
    assert review.review_demo(*sandbox) == receipt
    monkeypatch.setattr(
        media, "transcribe", lambda *a: (_ for _ in ()).throw(ValueError("ASR unavailable"))
    )
    video.write_bytes(b"changed edit")
    failed = review.review_demo(*sandbox)
    assert failed["path"] != receipt["path"]
    assert failed["status"] == "incomplete" and "ASR unavailable" in failed["reason"]


def test_missing_inputs_and_current_run(sandbox, monkeypatch):
    report, video, out = sandbox
    target = out.parent / "state.yaml"
    target.write_text(
        json.dumps(
            {
                "project": {"run_id": "run"},
                "poc_report": {
                    "canonical_report_path": str(report),
                    "canonical_report_sha256": review.sha(report),
                },
            }
        )
    )
    assert review.review_run(target)["status"] == "incomplete"
    monkeypatch.setattr(
        "autopoc.feature_demo._current_demo",
        lambda state: {"narrated": {"path": str(video), "sha256": review.sha(video)}},
    )
    receipt = review.review_run(target)
    assert receipt["status"] == "complete"
    assert json.loads(target.read_text())["demo_review"] == receipt
    with pytest.raises(ValueError, match="another run"):
        review.review_run(target, run_id="unrelated")
    assert review.review_demo(report, video, out, expected_video="wrong")["status"] == "incomplete"


def test_silent_video_skips_transcription(sandbox, monkeypatch):
    monkeypatch.setattr(media, "inspect_video", lambda path: (7, False, []))
    monkeypatch.setattr(media, "transcribe", lambda *args: pytest.fail("no soundtrack"))
    monkeypatch.setattr(
        review,
        "watch",
        lambda reviewer, video, times, speech, duration: {
            "account": {"summary": "I saw a shell", "uncertainties": []},
            "windows": [{"panel_seconds": [1], "actual_transcript": speech}],
        },
    )
    result = json.loads(Path(review.review_demo(*sandbox)["path"]).read_text())
    assert result["mode"] == "visual only"


@pytest.mark.parametrize(
    ("evidence", "severity", "verdict"),
    [
        ("missing", "edit", "needs edits"),
        ("narrated only", "edit", "needs edits"),
        ("contradicted", "material contradiction", "misleading"),
    ],
)
def test_material_edits_and_invalid_citations(sandbox, monkeypatch, evidence, severity, verdict):
    orig = TestViewer.ask

    def edited(self, instruction, data, schema, image=None):
        result = orig(self, instruction, data, schema, image)
        if schema is review.Comparison:
            row = result.takeaways[-1]
            row.evidence, row.severity, row.edit = evidence, severity, "Revise this scene"
        return result

    monkeypatch.setattr(TestViewer, "ask", edited)
    assert review.review_demo(*sandbox)["verdict"] == verdict
    monkeypatch.setattr(media, "sample_times", lambda *a: [2])
    # No observed picture or transcript boundary at the reviewer's 1s timestamp.
    sandbox[1].write_bytes(b"new")
    assert "unobserved time" in review.review_demo(*sandbox)["reason"]


def test_model_stays_local(monkeypatch):
    monkeypatch.setenv("AUTOPOC_REVIEW_BASE_URL", "https://api.openai.com/v1")
    with pytest.raises(ValueError, match="loopback"):
        review.Reviewer()
    monkeypatch.setenv("AUTOPOC_REVIEW_BASE_URL", "http://localhost:8888/v1")
    assert review.Reviewer().url.endswith("/v1/chat/completions")


def test_enmaas_uses_enterprise_endpoint_and_isolated_key(monkeypatch):
    import httpx

    monkeypatch.setenv("AUTOPOC_REVIEW_PROVIDER", "enmaas")
    monkeypatch.delenv("AUTOPOC_REVIEW_MODEL", raising=False)
    monkeypatch.delenv("AUTOPOC_ENMAAS_API_KEY", raising=False)
    with pytest.raises(ValueError, match="AUTOPOC_ENMAAS_API_KEY"):
        review.Reviewer()
    monkeypatch.setenv("AUTOPOC_ENMAAS_API_KEY", "test-enterprise-key")
    monkeypatch.setenv("LLM_API_KEY", "unrelated")
    monkeypatch.setenv("AUTOPOC_REVIEW_BASE_URL", "https://elsewhere.invalid")

    def post(client, url, *, json, headers):
        assert url == "https://api.enmaas.devshift.net/v1/messages"
        assert json["model"] == "claude-opus-5-5" and headers["x-api-key"] == "test-enterprise-key"
        assert "Authorization" not in headers
        assert json["messages"][0]["content"][-1]["type"] == "image"
        assert "tools" not in json
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "content": [
                    {"type": "thinking"},
                    {"type": "text", "text": '{"visible_evidence":"terminal"}'},
                ]
            },
        )

    monkeypatch.setattr(httpx.Client, "post", post)
    assert (
        review.Reviewer().ask("read the frame", {}, review.Detail, b"frame").visible_evidence
        == "terminal"
    )


def test_real_media_sampling_and_muted_soundtrack(tmp_path):
    import shutil
    import subprocess

    if not all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")):
        pytest.skip("FFmpeg tools unavailable")
    path = tmp_path / "cut.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=white:s=320x180:r=2:d=1",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=16000:cl=mono",
            "-shortest",
            "-c:v",
            "ffv1",
            "-c:a",
            "pcm_s16le",
            path,
        ],
        check=True,
    )
    duration, audio, chapters = media.inspect_video(path)
    assert audio and media.transcribe(path, tmp_path) == []
    times = media.sample_times(path, duration, chapters)
    assert times[0] == 0 and times[-1] < duration
    assert media.contact_sheet([media.frame(path, t) for t in times]).startswith(b"\xff\xd8")


def test_brief_terminal_results_between_scene_changes_are_sampled(monkeypatch):
    from itertools import pairwise
    from subprocess import CompletedProcess

    # Text appearing in an existing terminal need not trigger a scene change.
    monkeypatch.setattr(media, "_run", lambda args: CompletedProcess(args, 0, stderr=b""))
    times = media.sample_times("demo.mp4", 283.2, [])
    assert any(60.11 < t < 66.31 for t in times)
    assert all(b - a <= 4.01 for a, b in pairwise(times))
    # Long recordings retain the original sampling cost.
    assert media.sample_times("long.mp4", 1200, [])[:4] == [0, 4, 12, 20]


def test_decode_silence_boundaries_from_actual_audio(tmp_path):
    import shutil
    import wave

    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg unavailable")
    audio = tmp_path / "pause.wav"
    with wave.open(str(audio), "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", ""))
        pulse = b"\x00\x10\x00\xf0" * 4000
        stream.writeframes(pulse + bytes(32000) + pulse)
    assert media._silences(audio) == [(0.5, 1.5)]


def test_transcript_boundaries_exclude_verified_silence():
    rows = [
        {"offsets": {"from": 84320, "to": 96360}, "text": "Ready"},
        {"offsets": {"from": 96800, "to": 98700}, "text": "[BLANK_AUDIO]"},
        {"offsets": {"from": 101900, "to": 103500}, "text": "Next"},
    ]
    gaps = [(84.22, 93.47), (96.28, 101.87)]
    assert media._segments(rows, 104, gaps) == [
        {"start": 93.47, "end": 96.28, "text": "Ready"},
        {"start": 101.9, "end": 103.5, "text": "Next"},
    ]


def test_whisper_segments_stop_at_the_end_of_playable_media():
    rows = [
        {"offsets": {"from": -200, "to": 700}, "text": "  Intro "},
        {"offsets": {"from": 235000, "to": 254000}, "text": "Closing words"},
        {"offsets": {"from": 254000, "to": 260000}, "text": "After EOF"},
        {"offsets": {"from": 6500, "to": 6000}, "text": "Reversed"},
    ]
    assert media._segments(rows, 245.72) == [
        {"start": 0, "end": 0.7, "text": "Intro"},
        {"start": 235, "end": 245.72, "text": "Closing words"},
    ]
    with pytest.raises(ValueError, match="No intelligible"):
        media._segments(rows[2:], 245.72)


@pytest.mark.parametrize("count", [1, 2, 5, 6])
def test_contact_sheet_contains_exactly_the_supplied_frames(count):
    import shutil
    import subprocess

    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg unavailable")
    frame = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=white:s=320x180",
            "-frames:v",
            "1",
            "-c:v",
            "mjpeg",
            "-threads",
            "1",
            "-f",
            "image2pipe",
            "-",
        ]
    )
    sheet = media.contact_sheet([frame] * count)
    pixels = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", "-", "-pix_fmt", "gray", "-f", "rawvideo", "-"],
        input=sheet,
        capture_output=True,
        check=True,
    ).stdout
    # Gray dividers are allowed. Any black tile indicates fabricated evidence.
    assert pixels.count(b"\xff") > count * 512 * 288 * 0.90
    assert min(pixels) > 50


def test_citation_tolerance_cannot_extend_past_the_video(sandbox, monkeypatch):
    # The model cites 1.0 s. That is close to the sampled 0.8 s but beyond playback.
    monkeypatch.setattr(media, "inspect_video", lambda *_: (0.9, True, []))
    monkeypatch.setattr(media, "sample_times", lambda *_: [0.8])
    assert "unobserved time" in review.review_demo(*sandbox)["reason"]


def test_automatic_citation_repair_uses_observed_times_only(sandbox, monkeypatch):
    ask = TestViewer.ask
    corrections = []

    def mistimed(self, instruction, data, schema, image=None):
        response = ask(self, instruction, data, schema, image)
        if schema is review.Comparison:
            assert data["allowed_seconds"] == [0, 1, 3]
            corrections.append(data["validation_feedback"])
            if len(corrections) < 3:
                response.takeaways[0].seconds = [92.5]
        return response

    monkeypatch.setattr(TestViewer, "ask", mistimed)
    assert review.review_demo(*sandbox)["verdict"] == "clear"
    assert len(corrections) == 3
    assert "92.5" in corrections[-1] and "allowed_seconds" in corrections[-1]
