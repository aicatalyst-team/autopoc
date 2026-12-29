"""Generate offline Heart narration for a reviewed live demo, timed from the clip start."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

from autopoc import feature_demo
from autopoc.executive_speech import (
    LEXICON,
    SAMPLE_RATE,
    SpeechEngine,
    _HeartEngine,
    _write_wav,
    verify_speech_assets,
)

MeasuredCue = tuple[float, float, str]


def soundtrack(
    cues: list[dict], duration: float, engine: SpeechEngine
) -> tuple[bytes, list[MeasuredCue]]:
    feature_demo.validate_demo_cues(cues)
    if not 0 < duration <= feature_demo.MAX_DEMO_SECONDS + 5:
        raise ValueError("Invalid feature demo duration")
    pcm = bytearray(round(duration * SAMPLE_RATE) * 2)
    measured = []
    previous_end = 0
    for cue in cues:
        start = round(cue["at"] * SAMPLE_RATE)
        audio = engine.synthesize(LEXICON.apply(cue["text"]))
        if audio.sample_rate != SAMPLE_RATE or len(audio.pcm16) % 2 or not any(audio.pcm16):
            raise ValueError("Invalid demo speech audio")
        end = start + len(audio.pcm16) // 2
        if start < previous_end or 2 * end > len(pcm):
            raise ValueError("Shorten the demo narration to fit the recorded action")
        pcm[2 * start : 2 * end] = audio.pcm16
        measured.append((start / SAMPLE_RATE, end / SAMPLE_RATE, cue["text"]))
        previous_end = end
    return bytes(pcm), measured


def generate(clip: Path, review: Path, assets: Path, output: Path) -> None:
    """Write a standalone narrated MP4, the PCM for the slide deck, and the measured cue times."""
    document = json.loads(review.read_text())
    duration = feature_demo._verify_clip(clip, feature_demo.MAX_DEMO_SECONDS + 5)
    with clip.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != document["feature_demo_sha256"]:
            raise ValueError("Narration belongs to a different capture")
    cues = document["feature_demo_narration"]
    feature_demo.validate_demo_cues(cues)
    output.mkdir(mode=0o700, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError("Demo narration needs an empty output directory")
    engine = _HeartEngine(assets, verify_speech_assets(assets))
    pcm, measured = soundtrack(cues, duration, engine)
    with tempfile.TemporaryDirectory(dir=output) as directory:
        stage = Path(directory)
        wav = stage / "narration.wav"
        _write_wav(wav, pcm)
        (stage / "timing.json").write_text(json.dumps(measured))
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-i",
                str(clip),
                "-i",
                str(wav),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-movflags",
                "+faststart",
                str(stage / "feature-demo.mp4"),
            ],
            check=True,
            timeout=180,
        )
        for path in stage.iterdir():
            path.replace(output / path.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("clip", "review", "assets", "output"):
        parser.add_argument("--" + option, required=True, type=Path)
    args = parser.parse_args()
    generate(args.clip, args.review, args.assets, args.output)
