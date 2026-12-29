"""Extract viewer evidence from a finished demo without reading its authoring inputs."""

import json
import math
import os
import re
import subprocess
import wave
from pathlib import Path


def _run(args, timeout=300):
    return subprocess.run(args, capture_output=True, check=True, timeout=timeout)


def inspect_video(path):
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
                path,
            ]
        ).stdout
    )
    duration = float(info["format"]["duration"])
    if (
        not math.isfinite(duration)
        or duration <= 0
        or not any(
            s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")
            for s in info["streams"]
        )
    ):
        raise ValueError("No playable video stream")
    audio = any(s["codec_type"] == "audio" for s in info["streams"])
    boundaries = [float(c["start_time"]) for c in info.get("chapters", [])]
    return duration, audio, boundaries


def transcribe(video, directory, duration=None):
    wav = directory / "audio.wav"
    _run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-i",
            video,
            "-map",
            "0:a:0",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            "-y",
            wav,
        ]
    )
    # A muted export can contain an audio stream consisting entirely of silence.
    with wave.open(str(wav), "rb") as decoded:
        audio_seconds = decoded.getnframes() / decoded.getframerate()
        if not any(chunk.strip(b"\0") for chunk in iter(lambda: decoded.readframes(32768), b"")):
            return []
    model = os.getenv("AUTOPOC_WHISPER_MODEL", "/opt/autopoc-whisper/ggml-base.en.bin")
    if not Path(model).is_file():
        raise ValueError("Install the local Whisper model or set AUTOPOC_WHISPER_MODEL")
    prefix = directory / "whisper"
    _run(
        [
            os.getenv("AUTOPOC_WHISPER_CLI", "whisper-cli"),
            "-m",
            model,
            "-f",
            wav,
            "-l",
            "en",
            "-oj",
            "-of",
            prefix,
            "-t",
            "4",
        ],
        timeout=1800,
    )
    rows = json.loads(prefix.with_suffix(".json").read_text())["transcription"]
    limit = min(duration, audio_seconds) if duration is not None else audio_seconds
    return _segments(rows, limit, _silences(wav))


def _silences(wav):
    # Look only at the decoded soundtrack, never the generator's cue script.
    log = _run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-i",
            wav,
            "-af",
            "silencedetect=noise=-50dB:duration=0.6",
            "-f",
            "null",
            "-",
        ]
    ).stderr.decode(errors="replace")
    gaps = []
    start = None
    for kind, value in re.findall(r"silence_(start|end): ([0-9.eE+-]+)", log):
        if kind == "start":
            start = float(value)
        elif start is not None:
            gaps.append((start, float(value)))
            start = None
    return gaps


def _segments(rows, limit, silences=()):
    """Whisper can extend a final segment past the last playable sample."""
    segments = []
    for row in rows:
        start = max(0.0, row["offsets"]["from"] / 1000)
        end = min(limit, row["offsets"]["to"] / 1000)
        # Whisper can assign the entire pause between two sentences to the
        # next line. Trim only the edges. Keep pauses inside spoken segments.
        for left, right in silences:
            if left >= end:
                break
            if left <= start < right:
                start = right
            if left < end <= right:
                end = left
        text = row["text"].strip()
        if text and start < end:
            segments.append({"start": start, "end": end, "text": text})
    if not segments:
        raise ValueError("No intelligible narration was transcribed from the audio track")
    return segments


def sample_times(video, duration, chapters):
    log = _run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-i",
            video,
            "-an",
            "-vf",
            r"scale=320:-2,select=gt(scene\,0.22),showinfo",
            "-fps_mode",
            "vfr",
            "-f",
            "null",
            "-",
        ]
    ).stderr.decode(errors="replace")
    cuts = [float(t) for t in re.findall(r"\bpts_time:([\d.]+)", log)]
    # Keep both sides of transitions, including the last terminal output before a cut.
    last = max(0, duration - 0.15)
    # CLI output can appear and disappear without a scene cut. Sample every
    # four seconds, easing back towards the original eight-second interval
    # above 90 regular panels so a long recording need not double review cost.
    interval = min(8, max(4, math.ceil(duration / 90)))
    candidates = {0.0, last, *range(4, math.ceil(duration), interval)}
    for t in [*cuts, *chapters]:
        candidates.update((max(0, t - 0.35), min(last, t + 0.35)))
    times = []
    for t in sorted(candidates):
        if 0 <= t <= last and (not times or t - times[-1] >= 0.3):
            times.append(round(t, 3))
    return times


def frame(video, seconds):
    ffmpeg = ["ffmpeg", "-nostdin", "-v", "error"]
    jpeg = [
        "-map",
        "0:V:0",
        "-frames:v",
        "1",
        "-c:v",
        "mjpeg",
        "-pix_fmt",
        "yuvj420p",
        "-q:v",
        "3",
        "-threads",
        "1",
        "-f",
        "image2pipe",
        "-",
    ]
    data = _run([*ffmpeg, "-ss", str(seconds), "-i", video, *jpeg]).stdout
    if not data:
        # A player holds the last frame until the container ends. Input seeking
        # can return EOF inside that hold, especially in low-frame-rate WebM.
        data = _run(
            [
                *ffmpeg,
                "-i",
                video,
                "-ss",
                str(seconds),
                "-vf",
                f"tpad=stop_mode=clone:stop_duration={seconds + 1}",
                *jpeg,
            ]
        ).stdout
    if not data:
        raise ValueError(f"No decoded frame at {seconds:g}s")
    return data


def sheet_columns(count: int) -> int:
    # A black filler cell in an odd batch can look like missing footage.
    return 2 if count % 2 == 0 else 1


def contact_sheet(images):
    columns = sheet_columns(len(images))
    return subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "image2pipe",
            "-c:v",
            "mjpeg",
            "-i",
            "-",
            "-vf",
            f"scale=512:288:force_original_aspect_ratio=decrease,pad=512:288:(ow-iw)/2:(oh-ih)/2,tile={columns}x{len(images) // columns}:padding=4:color=gray",
            "-frames:v",
            "1",
            "-c:v",
            "mjpeg",
            "-threads",
            "1",
            "-f",
            "image2pipe",
            "-",
        ],
        input=b"".join(images),
        capture_output=True,
        check=True,
        timeout=60,
    ).stdout
