"""Render a candidate cut from report-backed edits and recorded footage."""

import json
import math
import os
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from autopoc import demo_review_media as media
from autopoc.feature_recording import _SHOW_CARD, _brand


class Edit(BaseModel):
    kind: Literal["report card", "hold frame"]
    at: float = Field(ge=0, allow_inf_nan=False, description="Seconds on the current cut")
    resume: float = Field(
        ge=0,
        allow_inf_nan=False,
        description="Same as at for insertion, later to replace a misleading passage",
    )
    seconds: float = Field(ge=2, le=25)
    title: str = Field(max_length=64)
    body: str = Field(max_length=240)
    quote: str = Field(
        max_length=500,
        description="Exact supporting report excerpt for a card; empty for a frame hold",
    )
    feedback: str = Field(min_length=1, max_length=500)


class EditPlan(BaseModel):
    edits: list[Edit] = Field(max_length=6)
    requires_capture: list[str]


def validate(plan, duration, report):
    previous = 0.0
    for e in plan.edits:
        if not previous <= e.at <= e.resume <= duration:
            raise ValueError("Edit positions overlap or are outside the current cut")
        if e.kind == "report card":
            if (
                not e.body.strip()
                or not e.title.strip()
                or not e.quote.strip()
                or " ".join(e.quote.split()) not in " ".join(report.split())
            ):
                raise ValueError(
                    "Each report card needs text and an exact supporting report excerpt"
                )
        elif e.at >= duration or e.at != e.resume:
            raise ValueError(
                "A frame hold must reference an existing frame and retain the source footage"
            )
        previous = e.resume


def _run(args, cwd=None):
    return subprocess.run(args, check=True, cwd=cwd, capture_output=True, timeout=900).stdout


def _card_image(edit, image):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 720})
        page.set_content("<html><body></body></html>")
        page.evaluate(
            _SHOW_CARD, ["divider", "From the PoC report", edit.title, [edit.body], "", _brand()]
        )
        page.screenshot(path=str(image))
        browser.close()


def _voice_cards(stage: Path, assets: Path):
    """Run in the worker's offline speech environment, once for the complete edit."""
    from autopoc.executive_speech import LEXICON, _HeartEngine, _write_wav, verify_speech_assets

    engine = _HeartEngine(assets, verify_speech_assets(assets))
    for index, text in json.loads((stage / "cards.json").read_text()).items():
        speech = engine.synthesize(LEXICON.apply(text))
        _write_wav(stage / f"voice-{int(index)}.wav", speech.pcm16)


def _prepare_voices(plan: EditPlan, stage: Path):
    python = Path(os.getenv("AUTOPOC_SPEECH_PYTHON", "/opt/autopoc/speech-venv/bin/python"))
    assets = Path(os.getenv("AUTOPOC_SPEECH_ASSETS", "/opt/autopoc/speech-assets"))
    cards = {
        i: f"{edit.title}. {edit.body}"
        for i, edit in enumerate(plan.edits)
        if edit.kind == "report card"
    }
    if cards and python.is_file() and assets.is_dir():
        (stage / "cards.json").write_text(json.dumps(cards))
        _run([python, "-m", "autopoc.demo_edit", stage, assets])


def _metadata(chapters, pieces, output_duration):
    # Map each source chapter to its first retained/inserted frame on the new timeline.
    def mapped(t):
        elapsed = 0.0
        for start, end, length, original in pieces:
            if start >= t:
                break
            if end > t:
                return elapsed + (t - start if original else 0)
            elapsed += length
        return elapsed

    starts = {}
    for chapter in chapters:
        t = round(mapped(float(chapter["start_time"])) * 1000)
        if t < round(output_duration * 1000):
            title = chapter.get("tags", {}).get("title", "")
            starts[t] = "".join(
                "\\" + c if c in "\\#;=" else " " if c in "\r\n" else c for c in title
            )
    bounds = sorted(starts)
    output = [";FFMETADATA1"]
    for start, end in zip(bounds, bounds[1:] + [round(output_duration * 1000)]):
        output += [
            "[CHAPTER]",
            "TIMEBASE=1/1000",
            f"START={start}",
            f"END={end}",
            f"title={starts[start]}",
        ]
    return "\n".join(output) + "\n"


def render(video: Path, plan: EditPlan, destination: Path):
    info = json.loads(
        _run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_format",
                "-show_streams",
                "-show_chapters",
                "-of",
                "json",
                video,
            ]
        )
    )
    duration = float(info["format"]["duration"])
    stream = next(
        s
        for s in info["streams"]
        if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")
    )
    width, height = (int(stream[k]) // 2 * 2 for k in ("width", "height"))
    audio = any(s["codec_type"] == "audio" for s in info["streams"])
    encoders = _run(["ffmpeg", "-hide_banner", "-encoders"]).decode()
    webm = destination.suffix.lower() == ".webm"
    codec = (
        ["libx264", "-preset", "veryfast", "-crf", "18"]
        if "libx264 " in encoders
        else ["libopenh264", "-b:v", "4M"]
    )
    if webm:
        codec = ["libvpx-vp9", "-crf", "24", "-b:v", "0", "-deadline", "realtime", "-cpu-used", "6"]
    base = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        stage = Path(scratch)
        parts = []
        timeline = []

        if audio:
            _prepare_voices(plan, stage)

        def segment(start, end, edit=None, voice=None):
            if edit is None and end <= start:
                return
            length = end - start if edit is None else edit.seconds
            path = stage / f"part-{len(parts)}.mkv"
            audio_filter = "apad"
            source_filter = "fps=25"
            if edit is None:
                inputs = ["-i", str(video.resolve())]
                # Output seeking can skip the frame held across a cut in variable-rate captures.
                source_filter = (
                    f"fps=25,tpad=stop_mode=clone:stop_duration={duration},"
                    f"trim=start={start},setpts=PTS-STARTPTS"
                )
                audio_map = "0:a:0"
                audio_filter = f"atrim=start={start},asetpts=PTS-STARTPTS,apad"
            else:
                image = stage / f"still-{len(parts)}.png"
                if edit.kind == "hold frame":
                    image = image.with_suffix(".jpg")
                    image.write_bytes(media.frame(video, start))
                else:
                    _card_image(edit, image)
                    length = max(length, 1 + len((edit.title + " " + edit.body).split()) / 2.6)
                inputs = ["-loop", "1", "-framerate", "25", "-i", str(image)]
                audio_map = "1:a:0"
                if audio:
                    if voice and voice.exists():
                        with wave.open(str(voice), "rb") as wav:
                            length = max(length, 1 + wav.getnframes() / wav.getframerate())
                        inputs += ["-i", str(voice)]
                        audio_filter = "adelay=400:all=1,apad"
                    else:
                        inputs += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
            frames = max(1, math.ceil(length * 25 - 1e-7))
            target = frames / 25
            vf = f"{source_filter},scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,tpad=stop_mode=clone:stop_duration={target}"
            args = [
                *base,
                *inputs,
                "-map",
                "0:V:0",
                "-vf",
                vf,
                "-c:v",
                *codec,
                "-threads",
                "2",
                "-pix_fmt",
                "yuv420p",
            ]
            if audio:
                args += [
                    "-map",
                    audio_map,
                    "-af",
                    audio_filter,
                    "-ar",
                    "48000",
                    "-ac",
                    "2",
                    "-c:a",
                    "pcm_s16le",
                ]
            _run([*args, "-map_chapters", "-1", "-t", str(target), str(path)])
            parts.append(path)
            timeline.append((start, end, target, edit is None))

        cursor = 0.0
        for i, edit in enumerate(plan.edits):
            segment(cursor, edit.at)
            segment(edit.at, edit.resume, edit, stage / f"voice-{i}.wav")
            cursor = edit.resume
        segment(cursor, duration)
        expected = sum(row[2] for row in timeline)
        (stage / "parts.txt").write_text("".join(f"file '{p.name}'\n" for p in parts))
        (stage / "chapters.txt").write_text(_metadata(info.get("chapters", []), timeline, expected))
        candidate = stage / ("candidate.webm" if webm else "candidate.mp4")
        _run(
            [
                *base,
                "-f",
                "concat",
                "-safe",
                "1",
                "-i",
                "parts.txt",
                "-f",
                "ffmetadata",
                "-i",
                "chapters.txt",
                "-map",
                "0:v:0",
                "-map",
                "0:a:0?",
                "-map_chapters",
                "1",
                "-c:v",
                "copy",
                "-c:a",
                "libopus" if webm else "aac",
                *([] if webm else ["-movflags", "+faststart"]),
                candidate.name,
            ],
            cwd=stage,
        )
        actual, voiced, _ = media.inspect_video(candidate)
        if abs(actual - expected) > 0.2 or voiced != audio:
            raise ValueError("Revised media duration or audio differs from the edit plan")
        _run([*base, "-xerror", "-i", candidate, "-f", "null", "-"])
        candidate.chmod(0o600)
        candidate.replace(destination)


if __name__ == "__main__":
    _voice_cards(Path(sys.argv[1]), Path(sys.argv[2]))
