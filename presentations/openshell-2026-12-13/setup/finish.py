import array
import hashlib
import io
import json
import math
import os
import subprocess as sp
import wave
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

old = Path(os.environ["OPENSHELL_EDIT_DIR"]).resolve()
ff = "ffmpeg"


def probe(f):
    return json.loads(
        sp.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_name,codec_type,width,height,nb_frames:format=duration:chapter=start_time,end_time:chapter_tags=title",
                "-of",
                "json",
                f,
            ]
        )
    )


def frame(f, t):
    data = sp.check_output(
        [
            ff,
            "-v",
            "error",
            "-ss",
            str(t),
            "-i",
            str(f),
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


with wave.open(str(old / "master.wav")) as w:
    assert w.getframerate() == 24000 and w.getnchannels() == 1
    orig = w.readframes(w.getnframes())
clips = []
chapters = []
chunks = []
frames = 0


def append(path, pcm, n, title=None):
    global frames
    inf = probe(path)
    assert int(inf["streams"][0]["nb_frames"]) == n, (path, n, inf)
    assert len(pcm) == n * 1920
    if title:
        chapters.append((frames * 0.04, title))
    frames += n
    chunks.append(pcm)
    clips.append(path.resolve())


offset = 0
inserted = ["images", "install", "identity", "workspace"]
setup_titles = [
    "Setup · Build and registry",
    "Setup · Helm and storage",
    "Setup · Identity and permissions",
    "Setup · Sandbox placement",
]
chap_names = {
    "title": "OpenShell and OpenShift AI",
    "create": "Create a workspace",
    "task": "Run a non-root task",
    "retire": "Retire the workspace",
    "results": "Pilot findings",
    "qa": "Thank you and Q & A",
}
for idx, (key, length) in enumerate(json.loads((old / "edit.json").read_text())["segments"]):
    n = round(length * 25)
    pcm = orig[offset : offset + n * 1920]
    offset += len(pcm)
    if key != "architecture":
        append(old / f"{idx:02}.mp4", pcm, n, chap_names.get(key))
        continue
    for scene, title in zip(inserted, setup_titles):
        path = Path(scene + ".mp4")
        with wave.open("voice/" + scene + ".wav") as w:
            assert w.getframerate() == 24000 and w.getnchannels() == 1
            audio = w.readframes(w.getnframes())
        count = math.ceil((len(audio) / 48000 + 2) * 25)
        # Verify captured text is readable throughout and the 3D diagram moves.
        reference = Image.open("check-" + scene + ".jpg").convert("RGB")
        views = [frame(path, t) for t in (0.3, 4.5, count / 25 - 0.6)]
        for v in views:
            right = (875, 175, 1210, 525)
            assert (
                max(
                    ImageStat.Stat(ImageChops.difference(v.crop(right), reference.crop(right))).mean
                )
                < 8
            ), scene
        diff = ImageChops.difference(views[0], views[1]).crop((70, 195, 765, 548)).convert("L")
        assert sum(diff.histogram()[20:]) > 350, ("frozen", scene)
        voiced = bytes(28800) + audio
        append(path, voiced + bytes(count * 1920 - len(voiced)), count, title)
with wave.open("full.wav", "wb") as w:
    w.setparams((1, 2, 24000, 0, "NONE", "NONE"))
    w.writeframes(b"".join(chunks))
Path("clips.txt").write_text("".join(f"file '{p}'\n" for p in clips))
with open("chapters.txt", "w") as out:
    print(
        ";FFMETADATA1\ntitle=NVIDIA OpenShell on OpenShift — Deployment and live demonstration",
        file=out,
    )
    for (t, label), end in zip(chapters, [t for t, _ in chapters[1:]] + [frames / 25]):
        print(
            f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={round(t * 1000)}\nEND={round(end * 1000)}\ntitle={label}",
            file=out,
        )
v = Path("full.mp4")
sp.run(
    [
        ff,
        "-nostdin",
        "-v",
        "error",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        "clips.txt",
        "-i",
        "full.wav",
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
        v,
    ],
    check=True,
)
info = probe(v)
assert (
    abs(float(info["format"]["duration"]) - frames / 25) < 0.1
    and int(info["streams"][0]["nb_frames"]) == frames
)
assert [s["codec_name"] for s in info["streams"] if s["codec_type"] != "data"] == ["h264", "aac"]
assert len(info["chapters"]) == len(chapters)
sp.run(
    [
        ff,
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-i",
        v,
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
for key, (t, _) in zip(inserted, chapters[1:5]):
    # Compare the delivered chapter to its original Slidev render.
    actual = frame(v, t + 4.5)
    expected = frame(key + ".mp4", 4.5)
    assert max(ImageStat.Stat(ImageChops.difference(actual, expected)).mean) < 3, key
    samples = array.array(
        "h",
        sp.check_output(
            [
                ff,
                "-v",
                "error",
                "-ss",
                str(t + 2),
                "-i",
                v,
                "-t",
                "4",
                "-vn",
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
    assert math.sqrt(sum(x * x for x in samples) / len(samples)) > 150, key
assert (
    max(
        ImageStat.Stat(
            ImageChops.difference(
                frame(v, frames / 25 - 1), Image.open(old / "qa.png").convert("RGB")
            )
        ).mean
    )
    < 4
)
raw = v.read_bytes()
h = hashlib.sha256(raw).hexdigest()
dest = Path.cwd() / f"openshell-deployment-walkthrough-{h[:8]}.mp4"
if dest.exists():
    assert hashlib.sha256(dest.read_bytes()).hexdigest() == h
else:
    with dest.open("xb") as f:
        f.write(raw)
    dest.chmod(0o600)
print(
    json.dumps({"path": str(dest), "sha256": h, "length": frames / 25, "chapters": chapters}),
    flush=True,
)
