"""Record project context and a deployment path with the offline Slidev deck."""

import os
from pathlib import Path
from urllib.parse import urlsplit

SECTIONS = ("Project purpose", "Main features", "Why run this PoC?", "Deployment", "Deployment")
ORIGIN = "https://opening.invalid"


def validate_opening(slides, plain):
    if not isinstance(slides, list) or len(slides) not in (4, 5):
        raise ValueError("Expected purpose, features, rationale and one or two deployment views")
    for i, slide in enumerate(slides):
        keys = {"heading", "facts", "footer"}
        if i >= 3:
            keys.add("nodes")
        if (
            not isinstance(slide, dict)
            or set(slide) != keys
            or not plain(slide["heading"], 44)
            or not plain(slide["footer"], 80)
        ):
            raise ValueError("Invalid opening heading or footer")
        facts = slide["facts"]
        if (
            not isinstance(facts, list)
            or len(facts) != 3
            or not all(
                isinstance(pair, list)
                and len(pair) == 2
                and plain(pair[0], 21)
                and plain(pair[1], 78)
                for pair in facts
            )
        ):
            raise ValueError("Each opening view needs three short facts")
        if i >= 3:
            nodes = slide["nodes"]
            if (
                not isinstance(nodes, list)
                or not 2 <= len(nodes) <= 4
                or not all(
                    isinstance(pair, list)
                    and len(pair) == 2
                    and plain(pair[0], 18)
                    and pair[1] in ("external", "control", "pod", "store")
                    for pair in nodes
                )
                or len({pair[0] for pair in nodes}) != len(nodes)
            ):
                raise ValueError("Expected a deployment path with two to four distinct nodes")


def show_opening(recorder, slides):
    page = recorder.page
    root = Path(
        os.environ.get(
            "AUTOPOC_OPENING_DIR", Path(__file__).resolve().parents[2] / "renderer/walkthrough-dist"
        )
    ).resolve()
    if not (root / "index.html").is_file():
        raise FileNotFoundError(
            "Build the offline Slidev deck with bash renderer/build-walkthrough.sh"
        )

    def serve(route):
        name = urlsplit(route.request.url).path.lstrip("/") or "index.html"
        asset = (root / name).resolve()
        if asset.is_relative_to(root) and asset.is_file():
            route.fulfill(path=asset)
        else:
            route.abort()

    pattern = ORIGIN + "/**"
    page.route(pattern, serve)
    try:
        page.evaluate(
            """url => new Promise(resolve => {
          const frame = document.createElement('iframe')
          frame.name='demo-opening'
          frame.style.cssText='position:fixed;inset:0;border:none;width:100%;height:100%;z-index:2147483647;opacity:0'
          frame.src=url
          frame.onload=() => resolve(true)
          document.body.append(frame)
        })""",
            ORIGIN + "/?embedded",
        )
        frame = page.frame(name="demo-opening")
        frame.wait_for_function("typeof window.showOpening === 'function'", timeout=20000)
        for i, slide in enumerate(slides):
            frame.evaluate(
                "data => window.showOpening(data)", dict(slide, index=i, section=SECTIONS[i])
            )
            frame.wait_for_selector(f'.opening[data-step="{i}"]')
            frame.evaluate("document.fonts.ready")
            if "nodes" in slide:
                frame.wait_for_selector(".tl-node-t:visible", timeout=10000)
                if (
                    frame.locator(".tl-canvas canvas:visible").count() != 1
                    or frame.locator(".tl-fatal:visible").count()
                ):
                    raise ValueError("TopoLoop could not render the deployment")
            if frame.evaluate("""() => {
                const title = document.querySelector('.opening h1')
                return title.offsetWidth > 1170 || [...document.querySelectorAll('.opening section')].some(
                  el => el.scrollHeight > el.clientHeight + 1 || el.getBoundingClientRect().bottom > 630)
            }"""):
                raise ValueError("Shorten the opening text to fit the slide")
            if not i:
                page.evaluate(
                    "document.querySelector('iframe[name=demo-opening]').style.opacity='1'"
                )
            start = recorder._now()
            page.wait_for_timeout(22000)
            recorder.timeline.append(
                {
                    "event": "deployment" if i >= 3 else "context",
                    "index": i,
                    "at": start,
                    "end": recorder._now(),
                    "title": slide["heading"],
                }
            )
    finally:
        page.evaluate("document.querySelector('iframe[name=demo-opening]')?.remove()")
        page.unroute(pattern, serve)
