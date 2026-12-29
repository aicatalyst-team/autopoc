import math
import subprocess as sp
import sys
import wave

from preview import launch, navigate, root, server, sync_playwright

ff = "ffmpeg"
port = server()
with sync_playwright() as p:
    b = launch(p)
    for i in [int(x) for x in sys.argv[1:]]:
        key = ["images", "install", "identity", "workspace"][i - 1]
        with wave.open(str(root / "voice" / f"{key}.wav")) as w:
            speech = w.getnframes() / w.getframerate()
        frames = math.ceil((speech + 2.0) * 25)
        dur = frames / 25
        ctx = b.new_context(
            viewport={"width": 1280, "height": 720},
            record_video_dir=str(root / "raw"),
            record_video_size={"width": 1280, "height": 720},
        )
        page = ctx.new_page()
        navigate(page, port, i)
        page.add_style_tag(
            content=".setup .topo{overflow:hidden}.setup .tl-wrap{transform:scale(1.28);transform-origin:31% 50%}.setup .tl-node.off .tl-node-t{font-size:15px}.setup .tl-node{transition:none}"
        )
        page.mouse.move(1277, 717)
        page.wait_for_timeout(400)
        page.screenshot(path=str(root / f"check-{key}.jpg"))
        page.wait_for_timeout((dur + 2.8) * 1000)
        v = page.video
        ctx.close()
        raw = v.path()
        raw_length = float(
            sp.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "csv=p=0",
                    raw,
                ],
                text=True,
            )
        )
        assert raw_length > dur + 1
        movie = root / f"{key}.mp4"
        sp.run(
            [
                ff,
                "-nostdin",
                "-v",
                "error",
                "-y",
                "-ss",
                str(raw_length - dur - 0.4),
                "-i",
                raw,
                "-an",
                "-vf",
                "fps=25,setsar=1",
                "-frames:v",
                str(frames),
                "-c:v",
                "libx264",
                "-threads",
                "3",
                "-crf",
                "17",
                "-preset",
                "veryfast",
                "-pix_fmt",
                "yuv420p",
                movie,
            ],
            check=True,
        )
        print(key, frames, raw_length, flush=True)
    b.close()
