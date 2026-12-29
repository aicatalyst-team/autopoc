import array
import hashlib
import io
import json
import math
import subprocess as sp
from pathlib import Path

from PIL import Image, ImageChops, ImageStat


def probe(path):
    return json.loads(
        sp.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_streams",
                "-show_format",
                "-show_chapters",
                "-of",
                "json",
                str(path),
            ]
        )
    )


def frame(path, t):
    data = sp.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            str(t),
            "-i",
            str(path),
            "-frames:v",
            "1",
            "-c:v",
            "png",
            "-f",
            "image2pipe",
            "-",
        ]
    )
    return Image.open(io.BytesIO(data)).convert("RGB")


v = Path("extended.mp4")
e = json.loads(Path("edit.json").read_text())
p = probe(v)
streams = p["streams"]
assert [s["codec_name"] for s in streams if s["codec_type"] in ("video", "audio", "subtitle")] == [
    "h264",
    "aac",
]
assert len(p["chapters"]) == 6 and p["chapters"][-1]["tags"]["title"] == "Thank you and Q & A"
assert abs(float(p["format"]["duration"]) - e["duration"]) < 0.12
secs = 0
for i, (name, length) in enumerate(e["segments"]):
    vid = probe(f"{i:02}.mp4")["streams"][0]
    assert int(vid["nb_frames"]) == round(length * 25), (name, length, vid["nb_frames"])
    secs += length
assert secs > 240
sp.run(
    [
        "ffmpeg",
        "-v",
        "error",
        "-xerror",
        "-i",
        str(v),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0",
        "-f",
        "null",
        "-",
    ],
    check=True,
)
pcm = array.array(
    "h",
    sp.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(v),
            "-map",
            "0:a:0",
            "-ar",
            "24000",
            "-ac",
            "1",
            "-f",
            "s16le",
            "-",
        ]
    ),
)
pos = 0
for name, length in e["segments"]:
    samples = pcm[int(pos * 24000) : int((pos + length) * 24000)]
    assert math.sqrt(sum(x * x for x in samples) / len(samples)) > 150, name
    pos += length
closing = frame(v, e["duration"] - 1)
assert (
    max(ImageStat.Stat(ImageChops.difference(closing, Image.open("qa.png").convert("RGB"))).mean)
    < 4
)
digest = hashlib.sha256(v.read_bytes()).hexdigest()
dest = Path.cwd() / ("openshell-extended-walkthrough-" + digest[:8] + ".mp4")
if dest.exists():
    assert hashlib.sha256(dest.read_bytes()).hexdigest() == digest
else:
    with dest.open("xb") as f:
        f.write(v.read_bytes())
    dest.chmod(0o600)
print(dest, digest, e["starts"], secs)
