import io
import json
import math
import os
import subprocess as sp
import wave
from concurrent.futures import ThreadPoolExecutor
from itertools import groupby
from pathlib import Path

from PIL import Image

FF = "ffmpeg"
ROOT = Path.cwd()
SOURCE = os.environ["OPENSHELL_CAPTURE"]
FPS = 25
RATE = 24000
# In/out points inside the filmed terminal views. Each includes the command's
# final output, before the next command or divider begins.
cuts = {
    "start": (6.28, 31.50, 1.05),
    "ready": (31.86, 35.16, 1.65),
    "uid": (38.23, 40.39, 1.75),
    "write": (40.78, 43.97, 1.65),
    "read": (44.32, 47.15, 1.75),
    "delete": (50.13, 52.55, 1.75),
    "gone": (52.85, 56.48, 1.6),
}
reveals = {"purpose": (3.8, 6.6), "architecture": (7.9, 12.7), "results": (6.1, 9.5)}
scenes = json.loads(Path("scenes.json").read_text())


def run(*args):
    sp.run([FF, "-nostdin", "-hide_banner", "-v", "error", "-y", *map(str, args)], check=True)


def mark_line(key, cut_end, after):
    if key not in ("ready", "uid", "read", "delete"):
        return ""
    pixels = sp.check_output(
        [
            FF,
            "-v",
            "error",
            "-ss",
            str(cut_end - 0.16),
            "-i",
            SOURCE,
            "-frames:v",
            "1",
            "-c:v",
            "png",
            "-f",
            "image2pipe",
            "-",
        ]
    )
    gray = Image.open(io.BytesIO(pixels)).convert("L")
    bright = gray.point(lambda p: 255 if p > 150 else 0)
    rows = [y for y in range(65, 696) if bright.crop((20, y, 1270, y + 1)).getbbox()]
    groups = [list(v) for _, v in groupby(enumerate(rows), lambda z: z[1] - z[0])]
    line = groups[-1]
    y0 = line[0][1]
    y1 = line[-1][1] + 1
    if y1 - y0 < 7:
        return ""
    box = bright.crop((20, y0, 1270, y1)).getbbox()
    # Underline the observed output; the picture remains the original capture.
    return f",drawbox=x={max(24, box[0] + 20)}:y={y1 + 4}:w={box[2] - box[0]}:h=3:color=0x74c9bd@0.85:t=fill:enable='gte(t,{after:.3f})'"


def build(item):
    i, (key, _, __, speech) = item
    voice = sp.check_output(
        [
            FF,
            "-v",
            "error",
            "-i",
            f"voice/{key}.wav",
            "-af",
            "atempo=0.96",
            "-ar",
            str(RATE),
            "-ac",
            "1",
            "-f",
            "s16le",
            "-",
        ]
    )
    lead = 0.5 if key not in ("title", "qa") else 0.9
    tail = 5.5 if key == "qa" else 1.1
    length = lead + len(voice) / (2 * RATE) + tail
    args = []
    vf = "fps=25,setsar=1"
    if key in cuts:
        begin, end, pace = cuts[key]
        length = max(length, (end - begin) * pace + 1.2)
        args = ["-ss", begin, "-t", end - begin, "-i", SOURCE]
        vf = f"setpts={pace}*(PTS-STARTPTS),fps=25,tpad=stop_mode=clone:stop_duration={length:.2f},setsar=1"
        vf += mark_line(key, end, (end - begin) * pace + 0.1)
    elif key in reveals:
        r1, r2 = reveals[key]
        with open(f"{key}-build.txt", "w") as f:
            for suffix, duration in [("-1", r1), ("-2", r2 - r1), ("", length - r2 + 1)]:
                print(f"file '{key}{suffix}.png'\nduration {duration:.3f}", file=f)
            print(f"file '{key}.png'", file=f)
        args = ["-f", "concat", "-safe", "0", "-i", f"{key}-build.txt"]
    else:
        args = ["-loop", "1", "-framerate", "25", "-i", f"{key}.png"]
    frames = math.ceil(length * FPS)
    run(
        *args,
        "-an",
        "-vf",
        vf,
        "-frames:v",
        frames,
        "-c:v",
        "libx264",
        "-threads",
        "3",
        "-preset",
        "veryfast",
        "-crf",
        "17",
        "-pix_fmt",
        "yuv420p",
        f"{i:02}.mp4",
    )
    pcm = bytes(int(RATE * lead) * 2) + voice
    pcm += bytes(frames * (RATE // FPS) * 2 - len(pcm))
    print(key, frames / FPS, flush=True)
    return key, frames, pcm


with ThreadPoolExecutor(max_workers=3) as pool:
    segments = list(pool.map(build, enumerate(scenes)))
chapters = {
    "title": "Project purpose and OpenShift AI relevance",
    "create": "Start a workspace on demand",
    "task": "Run a task and verify its result",
    "retire": "Retire the workspace",
    "results": "Pilot findings",
    "qa": "Thank you and Q & A",
}
starts = {}
position = 0
with wave.open("master.wav", "wb") as w:
    w.setparams((1, 2, RATE, 0, "NONE", "NONE"))
    for key, frames, pcm in segments:
        if key in chapters:
            starts[key] = position
        w.writeframes(pcm)
        position += frames * 1000 // FPS
Path("segments.txt").write_text("".join(f"file '{n:02}.mp4'\n" for n in range(len(segments))))
with open("chapters.txt", "w") as f:
    print(";FFMETADATA1\ntitle=NVIDIA OpenShell on OpenShift — Extended walkthrough", file=f)
    for (key, t), end in zip(starts.items(), list(starts.values())[1:] + [position]):
        print(f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={t}\nEND={end}\ntitle={chapters[key]}", file=f)
run(
    "-f",
    "concat",
    "-safe",
    "0",
    "-i",
    "segments.txt",
    "-i",
    "master.wav",
    "-i",
    "chapters.txt",
    "-map",
    "0:v:0",
    "-map",
    "1:a:0",
    "-map_metadata",
    "2",
    "-map_chapters",
    "2",
    "-c:v",
    "copy",
    "-c:a",
    "aac",
    "-b:a",
    "128k",
    "-movflags",
    "+faststart",
    "extended.mp4",
)
Path("edit.json").write_text(
    json.dumps(
        {
            "segments": [(k, n / FPS) for k, n, _ in segments],
            "starts": starts,
            "duration": position / 1000,
        }
    )
)
