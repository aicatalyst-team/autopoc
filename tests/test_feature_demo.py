"""Feature footage must follow the passing execution and link a durable artifact."""

import hashlib
import json
from pathlib import Path

import pytest

from autopoc.executive_inputs import seal_inputs, verify_inputs
from autopoc.feature_demo import link_report
from autopoc.feature_demo import tests_passed as demo_eligible
from tests.test_executive_inputs import inputs


def passing_state() -> dict:
    return {
        "project": {"run_id": "run-1"},
        "apply": {"status": "completed", "namespace": "poc-demo"},
        "poc_execute": {
            "execution_id": "exec-1",
            "capture_status": "completed",
            "test_exit_code": 0,
            "results": [{"scenario_name": "feature", "status": "pass"}],
        },
    }


@pytest.mark.parametrize("outcome", ["pass", "fail", "error", "skip", ""])
def test_only_completed_all_pass_run_is_eligible(outcome):
    state = passing_state()
    state["poc_execute"]["results"].append({"scenario_name": "second", "status": outcome})
    assert demo_eligible(state) is (outcome == "pass")
    state["poc_execute"]["capture_status"] = "incomplete"
    assert not demo_eligible(state)


def test_report_preserves_text_and_links_only_this_execution(tmp_path):
    state = passing_state()
    video_url = "https://drive.google.com/file/d/example/view"
    state["feature_demo"] = {
        "status": "published",
        "run_id": "run-1",
        "execution_id": "exec-1",
        "title": "OpenShell sandbox command output",
        "url": video_url,
    }
    report = tmp_path / "poc-report.md"
    report.write_text("# PoC report\n\nOriginal report.\n")
    link_report(report, state)
    link_report(report, state)
    assert report.read_text().startswith("# PoC report\n\nOriginal report.")
    assert report.read_text().count(video_url) == 1

    state["poc_execute"]["execution_id"] = "exec-2"
    link_report(report, state)
    assert video_url not in report.read_text()


def test_report_rejects_unsafe_or_unpublished_links(tmp_path):
    state = passing_state()
    state["feature_demo"] = {
        "status": "published",
        "run_id": "run-1",
        "execution_id": "exec-1",
        "title": "OpenShell",
        "url": "https://drive.google.com.evil.test/file/d/example/view",
    }
    report = tmp_path / "poc-report.md"
    report.write_text("# PoC report\n")
    link_report(report, state)
    assert "evil.test" not in report.read_text()


def test_sealed_clip_is_bound_to_review(tmp_path):
    evidence, narrative, review = inputs(tmp_path)
    clip = Path("tests/fixtures/executive-story/delayed-capture.webm")
    params = {
        "renderer_image": "quay.io/org/image@sha256:" + "b" * 64,
        "feature_demo_path": clip,
    }
    with pytest.raises(ValueError, match="review"):
        seal_inputs(evidence, narrative, review, tmp_path / "sealed", **params)

    reviewed = json.loads(review.read_text())
    reviewed["feature_demo_sha256"] = hashlib.sha256(clip.read_bytes()).hexdigest()
    review.write_text(json.dumps(reviewed))
    archive = seal_inputs(evidence, narrative, review, tmp_path / "sealed", **params)
    assert verify_inputs(archive)["feature_demo_sha256"] == reviewed["feature_demo_sha256"]


STORY = {
    "title": "OpenShell sandboxes",
    "problem": "Agents need to run code without risking shared systems",
    "pitch": "Run agent commands in isolated OpenShift sandboxes",
    "takeaway": "Agents can act on OpenShift with every task contained",
    "strategy": ["Agentic AI"],
    "chapters": [
        {
            "id": "create",
            "title": "Start a sandbox",
            "capability": "agent-runtime",
            "criterion": "platform_leverage",
            "value": "Each task gets a clean environment",
        },
        {
            "id": "run",
            "title": "Run as non-root",
            "capability": "guardrails",
            "criterion": "strategic_alignment",
            "value": "Mistakes cannot take over the cluster",
        },
    ],
}


class FakePage:
    def __init__(self):
        self.calls = []

    def set_content(self, html):
        pass

    def evaluate(self, expression, value=None):
        self.calls.append((expression, value))

    def wait_for_timeout(self, delay):
        pass

    def shown(self):
        return "".join(v[0] for e, v in self.calls if "terminal.append" in e)

    def cards(self):
        return [v for e, v in self.calls if "card.id" in e]


def test_cli_records_real_output_and_rejects_wrong_result(tmp_path, monkeypatch):
    from autopoc.feature_recording import Terminal

    monkeypatch.chdir(tmp_path)
    page = FakePage()
    terminal = Terminal(page, STORY, 0)
    terminal.intro()
    terminal.chapter("create")
    terminal.cli(
        ["/bin/sh", "-c", "printf 'verified result\\n' > result.txt"], caption="Save a result"
    )
    assert (tmp_path / "result.txt").read_text() == "verified result\n"
    output = terminal.cli(["cat", "result.txt"], caption="Read it back", expected="verified result")
    assert output == "verified result\n"
    assert page.shown().endswith("$ cat result.txt\nverified result\n")
    # Typing a long command must not require a browser round trip per character.
    typed = [v[0] for e, v in page.calls if "terminal.append" in e and v[1] == "command"]
    assert len(typed) == 2 and typed[1] == "cat result.txt"
    commands = [e["command"] for e in terminal.timeline if e["event"] == "command"]
    assert commands[1] == "cat result.txt"
    with pytest.raises(ValueError, match="assertion failed"):
        terminal.cli(["cat", "result.txt"], caption="Check", expected="wrong result")
    assert all(event.get("text") != "Check" for event in terminal.timeline)


def test_step_labels_stay_in_private_timeline_after_checks(tmp_path, monkeypatch):
    from autopoc.feature_recording import Terminal

    monkeypatch.chdir(tmp_path)
    page = FakePage()
    terminal = Terminal(page, STORY, 0)
    with pytest.raises(ValueError, match="chapter"):
        terminal.cli(["true"], caption="Too early")
    terminal.chapter("create")
    with pytest.raises(ValueError, match="caption"):
        terminal.cli(["true"])
    with pytest.raises(ValueError, match="plain text"):
        terminal.cli(["true"], caption="See [docs](https://x.test)")
    with terminal.step("Commands run without admin rights"):
        assert terminal.cli(["echo", "1000"]).strip() == "1000"
        assert all(event["event"] != "step" for event in terminal.timeline)
        with pytest.raises(ValueError, match="nested"), terminal.step("Nested"):
            pass
    assert all("Commands run without admin rights" not in str(args) for _, args in page.calls)
    steps = [e for e in terminal.timeline if e["event"] == "step"]
    assert steps[-1]["text"] == "Commands run without admin rights"
    assert steps[-1]["at"] <= steps[-1]["end"]


def test_storyboard_cards_frame_the_business_story():
    from autopoc.feature_recording import Terminal

    page = FakePage()
    terminal = Terminal(page, STORY, 0)
    terminal.intro()
    with pytest.raises(ValueError, match="order"):
        terminal.chapter("run")
    terminal.chapter("create")
    with pytest.raises(ValueError, match="skipped"):
        terminal.outro()
    with pytest.raises(ValueError, match="completed step"):
        terminal.chapter("run")
    terminal.cli(["echo", "created"], caption="Create", expected="created")
    terminal.chapter("run")
    with pytest.raises(ValueError, match="completed step"):
        terminal.outro()
    terminal.cli(["echo", "ready"], caption="Run", expected="ready")
    terminal.outro()
    assert [e["chapter"] for e in terminal.timeline if e["event"] == "step"] == ["create", "run"]
    assert all(0 < e["at"] <= e["end"] for e in terminal.timeline)
    intro, first, second, outro = page.cards()
    assert intro[:5] == [
        "title",
        "AutoPoC live demo",
        "OpenShell sandboxes",
        [f"Challenge: {STORY['problem']}", f"Solution: {STORY['pitch']}"],
        "2 major use cases, live on OpenShift · Strategy fit: Agentic AI",
    ]
    assert first[:4] == [
        "divider",
        "Use case 1 of 2 · agent-runtime",
        "Start a sandbox",
        ["Each task gets a clean environment"],
    ]
    assert second[3:5] == [[STORY["chapters"][1]["value"]], ""]
    assert outro[:1] + outro[3:5] == [
        "closing",
        ["✓ Start a sandbox", "✓ Run as non-root"],
        STORY["takeaway"],
    ]
    assert not any("test" in str(card[:5]).lower() for card in page.cards())
    # Every card carries the Red Hat template's fonts and logo.
    brand = intro[5]
    assert brand["logo"].startswith("data:image/svg+xml;base64,")
    assert set(brand["fonts"]) == {"Display-Medium", "Text-Regular", "Text-Medium"}


def test_cards_fall_back_to_system_fonts_without_brand_assets(tmp_path, monkeypatch):
    from autopoc.feature_recording import Terminal

    monkeypatch.setenv("AUTOPOC_BRAND_ASSETS", str(tmp_path / "missing"))
    page = FakePage()
    terminal = Terminal(page, STORY, 0)
    terminal.intro()
    assert page.cards()[0][5] == {}


def storyboard(**changes):
    chapters = [dict(c) for c in STORY["chapters"]]
    keys = ("problem", "pitch", "takeaway")
    return {**{key: STORY[key] for key in keys}, "chapters": chapters, **changes}


def test_storyboard_follows_autopoc_evaluation():
    from autopoc.feature_demo import validate_storyboard

    state = passing_state()
    assert validate_storyboard(storyboard(), state)["chapters"][1]["criterion"] == (
        "strategic_alignment"
    )
    first = STORY["chapters"][0]
    invalid = [
        storyboard(chapters=[]),
        storyboard(chapters=storyboard()["chapters"] * 4),
        storyboard(chapters=[dict(first, criterion="cheapest")]),
        storyboard(chapters=[dict(first, title="[link](https://x.test)")]),
        storyboard(chapters=[dict(first, value="x" * 91)]),
        storyboard(chapters=[{k: v for k, v in first.items() if k != "value"}]),
        storyboard(chapters=[dict(first, scenario="feature")]),
        storyboard(chapters=[dict(first, id="Bad ID")]),
        storyboard(chapters=[first, dict(STORY["chapters"][1], id="create")]),
        storyboard(pitch="<script>"),
        storyboard(takeaway=""),
        {"pitch": STORY["pitch"], "chapters": STORY["chapters"]},
    ]
    for case in invalid:
        with pytest.raises(ValueError):
            validate_storyboard(case, state)
    # With evaluation labels, each capability must be one AutoPoC assigned.
    state["evaluate"] = {"capability_labels": ["agent-runtime", "guardrails"]}
    validate_storyboard(storyboard(), state)
    with pytest.raises(ValueError, match="evaluation"):
        validate_storyboard(storyboard(chapters=[dict(first, capability="Isolation")]), state)


def test_brief_collects_the_evaluation_for_the_storyboard():
    from autopoc.feature_demo import brief

    state = passing_state()
    state["evaluate"] = {
        "status": "completed",
        "strategy_areas": ["agentic-ai", "unknown-area"],
        "capability_labels": ["agent-runtime"],
        "strengths": ["Sandboxes map to pods"],
        "rationale": "Strong agent story",
        "total_score": 81,
    }
    state["poc_plan"] = {
        "poc_type": "cli-app",
        "scenarios": [
            {"name": "feature", "description": "Create a sandbox", "expected_behavior": "Ready"},
            {"name": "skipped", "description": "Not run", "expected_behavior": ""},
        ],
    }
    result = brief(state)
    assert result["evaluation"]["strategy_areas"] == ["Agentic AI", "unknown-area"]
    assert result["evaluation"]["capability_labels"] == ["agent-runtime"]
    assert "total_score" not in result["evaluation"]
    assert "platform_leverage" in result["criteria"]
    assert [f["name"] for f in result["working_features"]] == ["feature"]
    assert result["max_seconds"] == 420


def test_capture_records_storyboard_and_exact_timeline(tmp_path, monkeypatch):
    import argparse
    import subprocess

    from autopoc import feature_demo

    state = passing_state()
    state["evaluate"] = {"strategy_areas": ["agentic-ai"]}
    (tmp_path / "board.json").write_text(json.dumps(storyboard()))
    (tmp_path / "demo.py").write_text("def run(terminal): pass\n")

    class Recording:
        def __init__(self, argv, **kwargs):
            _script, clip, kind, story = argv[3:]
            assert kind == "cli"
            assert json.loads(Path(story).read_text())["strategy"] == ["Agentic AI"]
            Path(clip).write_bytes(b"clip")
            events = []
            for chapter in ("create", "run"):
                events.append({"event": "chapter", "id": chapter})
                if args.retry:
                    events.append({"event": "step", "chapter": chapter})
            Path(clip).with_name("timeline.json").write_text(json.dumps(events))
            self.pid = 0

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0))
    monkeypatch.setattr(subprocess, "Popen", Recording)
    monkeypatch.setattr(feature_demo, "_verify_clip", lambda path, limit: 10.0)
    args = argparse.Namespace(
        title="OpenShell sandboxes",
        timeout=60,
        kind="cli",
        script=tmp_path / "demo.py",
        storyboard=tmp_path / "board.json",
    )
    args.retry = False
    args.require_opening = True
    with pytest.raises(ValueError, match="deployment diagram"):
        feature_demo.capture(tmp_path / "state.json", state, args)
    args.require_opening = False
    failed = feature_demo.capture(tmp_path / "state.json", state, args)
    assert failed["status"] == "failed"
    assert feature_demo.capture(tmp_path / "state.json", state, args) == failed
    args.retry = True
    demo = feature_demo.capture(tmp_path / "state.json", state, args)
    assert demo["previous_attempts"] == [failed]
    assert Path(failed["capture_log"]).is_file() and failed["capture_log"] != demo["capture_log"]
    assert feature_demo.capture(tmp_path / "state.json", state, args) == demo
    assert demo["status"] == "captured"
    assert [c["id"] for c in demo["chapters"]] == ["create", "run"]
    assert json.loads(Path(demo["timeline"]).read_text())[2]["id"] == "run"


def test_report_lists_use_cases_and_benefits(tmp_path):
    state = passing_state()
    state["feature_demo"] = {
        "status": "published",
        "run_id": "run-1",
        "execution_id": "exec-1",
        "title": "OpenShell",
        "url": "https://drive.google.com/file/d/abc/view",
        "chapters": STORY["chapters"],
    }
    report = tmp_path / "poc-report.md"
    report.write_text("# PoC report\n")
    link_report(report, state)
    text = report.read_text()
    assert "Major use cases shown live on OpenShift" in text
    assert (
        "- Start a sandbox: Each task gets a clean environment (agent-runtime; Platform leverage)"
        in text
    )
    assert "test" not in text.split("Major use cases")[1].lower()


@pytest.fixture
def ffmpeg_h264():
    import shutil
    import subprocess

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg and ffprobe are needed")
    encoders = subprocess.check_output(["ffmpeg", "-hide_banner", "-encoders"], text=True)
    if "libx264" not in encoders:
        pytest.skip("The renderer's libx264 encoder is needed")


def test_standalone_demo_has_only_video_and_voice(tmp_path, monkeypatch, ffmpeg_h264):
    import subprocess

    from autopoc import demo_voiceover
    from autopoc.executive_speech import SAMPLE_RATE, SpeechChunk

    class Tone:
        def synthesize(self, text):
            return SpeechChunk(SAMPLE_RATE, b"\x00\x20" * (SAMPLE_RATE // 4))

    clip = Path("tests/fixtures/executive-story/delayed-capture.webm")
    review = tmp_path / "review.json"
    review.write_text(
        json.dumps(
            {
                "feature_demo_sha256": hashlib.sha256(clip.read_bytes()).hexdigest(),
                "feature_demo_narration": [{"at": 0, "text": "Open a sandbox."}],
            }
        )
    )
    monkeypatch.setattr(demo_voiceover, "verify_speech_assets", lambda assets: {})
    monkeypatch.setattr(demo_voiceover, "_HeartEngine", lambda *args: Tone())
    output = tmp_path / "demo"
    demo_voiceover.generate(clip, review, tmp_path, output)
    streams = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "csv=p=0",
            str(output / "feature-demo.mp4"),
        ],
        text=True,
    )
    assert streams.splitlines() == ["video", "audio"]


@pytest.mark.parametrize("voice_source", [None, "renderer", "worker"])
def test_appended_demo_preserves_voice_and_only_slide_captions(tmp_path, voice_source, ffmpeg_h264):
    import subprocess

    from autopoc.executive_render import feature_demo_command

    slides, output = tmp_path / "slides.mp4", tmp_path / "joined.mp4"
    subtitles = tmp_path / "captions.srt"
    subtitles.write_text("1\n00:00:00,000 --> 00:00:00,900\nOriginal caption\n")
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=640x360:d=1",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=1",
            "-i",
            str(subtitles),
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            "-c:s",
            "mov_text",
            str(slides),
        ],
        check=True,
        timeout=30,
    )
    clip = Path("tests/fixtures/executive-story/delayed-capture.webm")
    tracks = None
    if voice_source:
        from autopoc.executive_speech import SAMPLE_RATE, _write_wav

        slide_pcm, demo_pcm = tmp_path / "slides.wav", tmp_path / "demo.wav"
        _write_wav(slide_pcm, bytes(2 * SAMPLE_RATE))
        # Audible alternating samples after the slide-to-demo boundary.
        _write_wav(demo_pcm, (b"\x00\x20" * 12 + b"\x00\xe0" * 12) * (SAMPLE_RATE // 24))
        if voice_source == "worker":
            worker = tmp_path / "worker.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    str(clip),
                    "-i",
                    str(demo_pcm),
                    "-c:v",
                    "libx264",
                    "-c:a",
                    "aac",
                    str(worker),
                ],
                check=True,
                timeout=30,
            )
            clip = worker
            tracks = (slide_pcm, worker)
        else:
            tracks = (slide_pcm, demo_pcm)
    subprocess.run(
        feature_demo_command(slides, clip, output, voice_tracks=tracks), check=True, timeout=60
    )
    info = json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(output)],
            timeout=10,
        )
    )
    codecs = {stream["codec_name"] for stream in info["streams"]}
    assert codecs == {"h264", "aac", "mov_text"}
    assert float(info["format"]["duration"]) > 2
    captions = subprocess.check_output(
        ["ffmpeg", "-v", "error", "-i", str(output), "-map", "0:s:0", "-f", "srt", "-"],
        text=True,
        timeout=10,
    )
    assert captions.strip().splitlines() == [
        "1",
        "00:00:00,000 --> 00:00:00,900",
        "Original caption",
    ]
    if voice_source:
        samples = subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(output),
                "-ss",
                "1.1",
                "-t",
                "0.25",
                "-map",
                "0:a:0",
                "-f",
                "s16le",
                "-",
            ]
        )
        assert len(samples) == SAMPLE_RATE // 4 * 2 and any(samples)


def ready_report(tmp_path, state, monkeypatch):
    report = tmp_path / "poc-report.md"
    report.write_text("A project report")
    state["poc_report"] = {"canonical_report_path": str(report)}
    reviews = []

    def refine(path, video, output, *, expected_video):
        assert path == report
        assert hashlib.sha256(video.read_bytes()).hexdigest() == expected_video
        reviews.append(video)
        return {"status": "complete", "verdict": "clear"}

    monkeypatch.setattr("autopoc.demo_refine.refine", refine)
    return reviews


def test_verified_publication_reuses_reserved_artifact(tmp_path, monkeypatch):
    from autopoc.feature_demo import publish
    from autopoc.tools import google_drive_tools

    clip = tmp_path / "feature-demo.webm"
    clip.write_bytes(b"test upload body")
    credentials = tmp_path / "credentials.json"
    credentials.write_text("{}")
    monkeypatch.setenv("AUTOPOC_SHEET_CREDENTIALS", str(credentials))
    monkeypatch.setenv("AUTOPOC_EXECUTIVE_FOLDER_ID", "artifact-folder")
    state_path = tmp_path / "state.json"
    state = passing_state()
    digest = hashlib.sha256(clip.read_bytes()).hexdigest()
    state["feature_demo"] = {
        "status": "captured",
        "run_id": "run-1",
        "execution_id": "exec-1",
        "path": str(clip),
        "sha256": digest,
        "title": "Feature demo",
    }

    class Drive:
        attempts = 0

        def allocate_file_id(self):
            assert self.attempts == 0
            return "reserved-video-id"

        def upload_file_once(self, path, file_id, folder):
            assert (
                json.loads(state_path.read_text())["feature_demo"]["final_cut"]["drive_id"]
                == file_id
            )
            assert Path(path).read_bytes() == b"test upload body"
            assert folder == "artifact-folder"
            self.attempts += 1
            if self.attempts == 1:
                raise OSError("Connection closed before receipt")
            return {"file_id": file_id, "sha256": digest}

    drive = Drive()
    monkeypatch.setattr(google_drive_tools, "create_google_drive_service", lambda _: drive)
    with pytest.raises(ValueError, match="reviewed recording"):
        publish(state_path, state, "wrong-hash")
    reviews = ready_report(tmp_path, state, monkeypatch)
    assert publish(state_path, state, digest)["status"] == "generated"
    assert drive.attempts == 1
    result = publish(state_path, json.loads(state_path.read_text()), digest)
    assert reviews == [clip]
    assert result["status"] == "published"
    assert result["url"] == "https://drive.google.com/file/d/reserved-video-id/view"


def test_interrupted_capture_is_reconciled_without_replaying(tmp_path):
    import argparse

    from autopoc.feature_demo import capture

    state_path = tmp_path / "state.json"
    state = passing_state()
    state["feature_demo"] = {"status": "in_progress", "run_id": "run-1", "execution_id": "exec-1"}
    # No script or cluster is needed when claiming the abandoned capture.
    result = capture(state_path, state, argparse.Namespace())
    assert result["status"] == "failed"
    assert json.loads(state_path.read_text())["feature_demo"] == result
    assert capture(state_path, state, argparse.Namespace()) == result


def test_retry_waits_for_orphaned_recorder(tmp_path):
    import argparse
    import fcntl

    from autopoc.feature_demo import capture

    state = passing_state()
    path = tmp_path / "capture.log"
    state["feature_demo"] = {
        "status": "in_progress",
        "run_id": "run-1",
        "execution_id": "exec-1",
        "capture_log": str(path),
    }
    with path.open("wb") as recorder:
        fcntl.flock(recorder, fcntl.LOCK_EX)
        demo = capture(tmp_path / "state.json", state, argparse.Namespace(retry=True))
    assert demo["status"] == "in_progress"
    assert capture(tmp_path / "state.json", state, argparse.Namespace())["status"] == "failed"


def test_demo_speech_follows_reviewed_times_and_rejects_overlap():
    from autopoc.demo_voiceover import soundtrack
    from autopoc.executive_speech import SAMPLE_RATE, SpeechChunk

    class Tone:
        def synthesize(self, text):
            return SpeechChunk(SAMPLE_RATE, b"\x01\x00" * SAMPLE_RATE)

    cues = [{"at": 0.5, "text": "Create a sandbox."}, {"at": 2, "text": "Verify the file."}]
    pcm, measured = soundtrack(cues, 4, Tone())
    assert len(pcm) == 4 * SAMPLE_RATE * 2
    assert pcm[:SAMPLE_RATE] == bytes(SAMPLE_RATE)
    assert pcm[SAMPLE_RATE : SAMPLE_RATE + 2] == b"\x01\x00"
    assert measured == [(0.5, 1.5, "Create a sandbox."), (2, 3, "Verify the file.")]
    with pytest.raises(ValueError, match="fit"):
        soundtrack(cues, 2.5, Tone())
    with pytest.raises(ValueError, match="fit"):
        soundtrack([cues[0], dict(cues[1], at=1)], 4, Tone())


@pytest.mark.parametrize(
    "cues",
    [
        [],
        [{"at": True, "text": "Run a command."}],
        [{"at": 1, "text": "<break/>"}],
        [{"at": 1, "text": "Open a sandbox."}, {"at": 0, "text": "Finish."}],
    ],
)
def test_invalid_reviewed_demo_cues(cues):
    from autopoc.feature_demo import validate_demo_cues

    with pytest.raises(ValueError):
        validate_demo_cues(cues)


def test_worker_publication_matches_review_and_recovers_legacy_cues(tmp_path):
    from autopoc.feature_demo import published_voiceover

    state = passing_state()
    cues = [{"at": 0.25, "text": "Start a sandbox."}]
    verified = {"run_id": "run-1", "feature_demo_sha256": "a" * 64, "feature_demo_narration": cues}
    state["feature_demo"] = {
        "run_id": "run-1",
        "execution_id": "exec-1",
        "status": "published",
        "path": str(tmp_path / "clip.webm"),
        "sha256": "a" * 64,
        "narrated": {
            "status": "published",
            "sha256": "b" * 64,
            "drive_id": "demo",
            "drive_folder": "folder",
            "url": "https://drive.google.com/file/d/demo/view",
        },
    }
    assert published_voiceover(state, verified, "folder") is None
    (tmp_path / "narration.json").write_text(json.dumps(verified))
    assert published_voiceover(state, verified, "folder") == {
        "file_id": "demo",
        "worker_sha256": "b" * 64,
    }
    for changes in (
        {"run_id": "other"},
        {"feature_demo_sha256": "c" * 64},
        {"feature_demo_narration": []},
    ):
        assert published_voiceover(state, verified | changes, "folder") is None
    assert published_voiceover(state, verified, "elsewhere") is None


def test_narrated_link_needs_a_drive_url_and_one_recording_section():
    from autopoc.feature_demo import END, START, add_narrated_link

    link = "https://drive.google.com/file/d/narrated/view"
    assert add_narrated_link("# Report\n", link) == "# Report\n"
    report = f"# Report\n\n{START}\n## Live use-case recording\n{END}\n"
    assert add_narrated_link(report, "https://evil.test/file/d/x/view") == report
    assert add_narrated_link(report * 2, link) == report * 2
    linked = add_narrated_link(report, link)
    assert linked.count(link) == 1 and add_narrated_link(linked, link) == linked


def narration_setup(tmp_path, monkeypatch, status="published"):
    from autopoc.tools import google_drive_tools

    clip = tmp_path / "feature-demo.webm"
    clip.write_bytes(b"silent recording")
    digest = hashlib.sha256(clip.read_bytes()).hexdigest()
    cues = tmp_path / "cues.json"
    cues.write_text(json.dumps([{"at": 0.5, "text": "Each task gets its own workspace."}]))
    credentials = tmp_path / "credentials.json"
    credentials.write_text("{}")
    monkeypatch.setenv("AUTOPOC_SHEET_CREDENTIALS", str(credentials))
    monkeypatch.setenv("AUTOPOC_EXECUTIVE_FOLDER_ID", "artifact-folder")
    monkeypatch.setenv("AUTOPOC_SPEECH_PYTHON", "/speech/python")
    monkeypatch.setenv("AUTOPOC_SPEECH_ASSETS", "/speech/assets")
    state = passing_state()
    state["feature_demo"] = {
        "status": status,
        "run_id": "run-1",
        "execution_id": "exec-1",
        "path": str(clip),
        "sha256": digest,
        "title": "Feature demo",
    }
    uploads = []

    class Drive:
        def allocate_file_id(self):
            return f"narrated-{len(uploads)}"

        def upload_file_once(self, path, file_id, folder):
            uploads.append((Path(path).name, file_id, folder))
            return {
                "file_id": file_id,
                "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
            }

    monkeypatch.setattr(google_drive_tools, "create_google_drive_service", lambda _: Drive())
    return clip, digest, cues, state, uploads


def test_narration_voices_the_reviewed_clip_and_publishes_it(tmp_path, monkeypatch):
    from autopoc import feature_demo

    _clip, digest, cues, state, uploads = narration_setup(tmp_path, monkeypatch)
    calls = []

    def speak(argv, **kwargs):
        calls.append(argv)
        review = json.loads(Path(argv[argv.index("--review") + 1]).read_text())
        assert review == {
            "feature_demo_sha256": digest,
            "feature_demo_narration": json.loads(cues.read_text()),
        }
        output = Path(argv[argv.index("--output") + 1])
        output.mkdir()
        (output / "feature-demo.mp4").write_bytes(b"narrated cut")

    monkeypatch.setattr(feature_demo.subprocess, "run", speak)
    state_path = tmp_path / "state.json"
    with pytest.raises(ValueError, match="reviewed recording"):
        feature_demo.narrate(state_path, state, "wrong-hash", cues)
    reviews = ready_report(tmp_path, state, monkeypatch)
    result = feature_demo.narrate(state_path, state, digest, cues)
    assert reviews == [tmp_path / "narrated/feature-demo.mp4"]
    assert calls[0][:3] == ["/speech/python", "-m", "autopoc.demo_voiceover"]
    assert calls[0][calls[0].index("--assets") + 1] == "/speech/assets"
    assert result["status"] == "published"
    assert result["url"] == "https://drive.google.com/file/d/narrated-0/view"
    assert uploads == [("feature-demo.mp4", "narrated-0", "artifact-folder")]
    saved = json.loads(state_path.read_text())["feature_demo"]
    assert saved["status"] == "published" and saved["narrated"]["status"] == "published"
    # A published narration is final; retries never voice or upload it twice.
    reloaded = json.loads(state_path.read_text())
    assert feature_demo.narrate(state_path, reloaded, digest, cues)["status"] == "published"
    assert len(calls) == 1 and len(uploads) == 1


def test_narration_too_long_for_the_action_fails_with_a_fixable_reason(tmp_path, monkeypatch):
    import subprocess

    from autopoc import feature_demo

    _clip, digest, cues, state, uploads = narration_setup(tmp_path, monkeypatch, "captured")

    def speak(argv, **kwargs):
        raise subprocess.CalledProcessError(
            1, argv, stderr="ValueError: Shorten the demo narration to fit the recorded action"
        )

    monkeypatch.setattr(feature_demo.subprocess, "run", speak)
    state_path = tmp_path / "state.json"
    result = feature_demo.narrate(state_path, state, digest, cues)
    assert result["status"] == "failed"
    assert "shorten" in result["reason"].lower()
    assert state["feature_demo"]["status"] == "captured"
    assert not uploads


def test_report_links_the_narrated_cut_next_to_the_recording(tmp_path):
    state = passing_state()
    state["feature_demo"] = {
        "status": "published",
        "run_id": "run-1",
        "execution_id": "exec-1",
        "title": "OpenShell",
        "url": "https://drive.google.com/file/d/silent/view",
        "narrated": {
            "status": "published",
            "url": "https://drive.google.com/file/d/narrated/view",
        },
    }
    report = tmp_path / "poc-report.md"
    report.write_text("# PoC report\n")
    link_report(report, state)
    text = report.read_text()
    assert "[OpenShell](https://drive.google.com/file/d/silent/view)" in text
    assert "[Watch the narrated version](https://drive.google.com/file/d/narrated/view)" in text


def test_guided_cards_link_original_checks_without_claiming_replay():
    from autopoc.feature_demo import validate_storyboard
    from autopoc.feature_recording import Terminal

    state = passing_state()
    state["poc_execute"]["results"].append({"scenario_name": "other", "status": "pass"})
    evidence = {
        "setup": ["One pod"],
        "limits": ["Temporary storage"],
        "checks": {"feature": "create", "other": None},
    }
    story = validate_storyboard(storyboard(evidence=evidence), state)
    page = FakePage()
    t = Terminal(page, dict(story, title="Example", strategy=[]), 0)
    t.intro()
    for chapter in ["create", "run"]:
        t.chapter(chapter)
        t.cli(["echo", "ok"], caption="Check result", expected="ok")
    t.outro()
    cards = page.cards()
    assert cards[1][3] == ["One pod"]
    assert cards[-3][2] == "2 of 2 checks passed"
    assert cards[-3][3] == ["feature   ·   Chapter 1", "other   ·   Tested off camera"]
    assert cards[-2][3] == evidence["limits"]
    assert cards[-1][1] == "Thank you"
    assert [e["event"] for e in t.timeline[-3:]] == ["checks", "limits", "outro"]


def test_guided_story_requires_safe_scope_and_exact_check_mapping():
    from autopoc.feature_demo import validate_storyboard

    state = passing_state()
    evidence = {"setup": ["One pod"], "limits": ["Temporary storage"], "checks": {"feature": "run"}}
    for change in [
        {"setup": []},
        {"limits": ["a" * 79]},
        {"limits": ["<bad>"]},
        {"checks": {}},
        {"checks": {"unverified": "run"}},
        {"checks": {"feature": "invalid"}},
        {"count": 10},
    ]:
        with pytest.raises(ValueError):
            validate_storyboard(storyboard(evidence=evidence | change), state)
    state["poc_execute"]["test_exit_code"] = 1
    with pytest.raises(ValueError):
        validate_storyboard(storyboard(evidence=evidence), state)


def test_cli_selected_json_fields_are_the_only_visible_output(tmp_path, monkeypatch):
    from autopoc.feature_recording import Terminal

    monkeypatch.chdir(tmp_path)
    Path("result.json").write_text(
        json.dumps(
            {
                "rows": [{"name": "first", "ok": True}],
                "token": "hidden",
                "unselected": "private",
                "env": {"name": "not public"},
            }
        )
    )
    page = FakePage()
    t = Terminal(page, STORY, 0)
    t.chapter("create")
    args = ["cat", "result.json"]
    fields = ("rows.0.name", "rows.0.ok")
    result = t.cli(args, caption="Inspect the row", json_fields=fields, expected="first")
    assert json.loads(result) == {"rows.0.name": "first", "rows.0.ok": True}
    assert "$ cat result.json" in page.shown() and "Selected JSON fields" in page.shown()
    assert t.timeline[-2]["json_fields"] == list(fields)
    for bad in [
        ("token",),
        ("env.name",),
        ("rows",),
        ("rows.3",),
        ("unknown",),
        (),
        ("rows.0.name", "rows.0.name"),
    ]:
        with pytest.raises(ValueError):
            t.cli(args, caption="Reject", json_fields=bad)
    with pytest.raises(ValueError, match="assertion"):
        t.cli(args, caption="Reject", json_fields=fields, expected="private")
    assert "private" not in page.shown() and "hidden" not in page.shown()
    assert all(e.get("text") != "Reject" for e in t.timeline)


def test_opening_requires_context_and_a_safe_deployment_path():
    from autopoc.feature_demo import validate_storyboard

    view = {"heading": "Workspace", "footer": "One pod", "facts": [["Client", "Runs a task"]] * 3}
    path = [["CLI", "external"], ["Server", "pod"]]
    slides = [view] * 3 + [dict(view, nodes=path)]
    validate_storyboard(storyboard(opening=slides), passing_state())
    for malformed in (
        slides[:3],
        [view] * 4,
        [dict(view, heading="<script>"), *slides[1:]],
        [dict(view, facts=[]), *slides[1:]],
        *(
            [*slides[:3], dict(view, nodes=nodes)]
            for nodes in (
                path[:1],
                path * 2,
                [["Client", "script"], path[1]],
                [["<html>", "pod"], path[1]],
            )
        ),
    ):
        with pytest.raises(ValueError):
            validate_storyboard(storyboard(opening=malformed), passing_state())


def test_opening_events_precede_the_live_scenario(monkeypatch):
    from autopoc import demo_opening
    from autopoc.feature_recording import Terminal

    def show(recorder, slides):
        assert slides == ["fixture"]
        recorder.timeline.append({"event": "deployment"})

    monkeypatch.setattr(demo_opening, "show_opening", show)
    recorder = Terminal(FakePage(), dict(STORY, opening=["fixture"]), 0)
    recorder.intro()
    recorder.chapter("create")
    assert [e["event"] for e in recorder.timeline] == ["credit", "intro", "deployment", "chapter"]
    assert recorder.timeline[0]["voiceover"] is True
    images = [value for js, value in recorder.page.calls if "image.decode()" in js]
    assert len(images) == 1
    assert images[0].startswith("data:image/png;base64,iVBOR")


def test_credit_is_voiced_once_before_project_narration(tmp_path, monkeypatch):
    from autopoc import feature_demo

    _clip, digest, cues, state, _ = narration_setup(tmp_path, monkeypatch)
    timeline = tmp_path / "timeline.json"
    timeline.write_text(json.dumps([{"event": "credit", "at": 0.1, "end": 7.7, "voiceover": True}]))
    state["feature_demo"]["timeline"] = str(timeline)
    state_path = tmp_path / "state.json"

    def narrate():
        return feature_demo.narrate(state_path, state, digest, cues, draft=True)

    with pytest.raises(ValueError, match="after the credit"):
        narrate()

    def speak(argv, **kwargs):
        output = Path(argv[argv.index("--output") + 1])
        output.mkdir()
        (output / "feature-demo.mp4").write_bytes(b"narrated cut")

    monkeypatch.setattr(feature_demo.subprocess, "run", speak)
    project = {"at": 8.3, "text": "Each task gets its own workspace."}
    cues.write_text(json.dumps([project]))
    expected = [{"at": 0.35, "text": feature_demo.CREDIT_TEXT}, project]
    assert narrate()["cues"] == expected
    cues.write_text(json.dumps(expected))
    assert narrate()["cues"] == expected


def test_project_context_is_distinct_from_deployment_results():
    from autopoc.feature_demo import brief

    state = passing_state()
    assert brief(state)["project_context"] == {"description": "", "main_features": []}
    state["intake"] = {
        "repo_summary": "An editor for developers.",
        "main_features": ["Organize tasks", "Review changes", "<script>", "x" * 161],
    }
    data = brief(state)
    assert data["project_context"] == {
        "description": "An editor for developers.",
        "main_features": ["Organize tasks", "Review changes"],
    }
    assert not data["working_features"]


def test_title_card_introduces_the_project_and_test_scope():
    from autopoc.feature_demo import validate_storyboard
    from autopoc.feature_recording import Terminal

    overview = {"description": "An environment for coding agents.", "scope": "Only the server ran."}
    story = validate_storyboard(storyboard(overview=overview), passing_state())
    page = FakePage()
    Terminal(page, dict(story, title="Project on OpenShift", strategy=[]), 0).intro()
    assert page.cards()[0][3:5] == [
        [overview["description"], story["pitch"]],
        "PoC scope   /   Only the server ran.",
    ]
    for bad in ({}, dict(overview, description="<script>"), dict(overview, scope="x" * 91)):
        with pytest.raises(ValueError, match="project description"):
            validate_storyboard(storyboard(overview=bad), passing_state())
