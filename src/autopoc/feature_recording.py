"""Live Playwright capture used by an agent-authored CLI or browser scenario."""

from __future__ import annotations

import base64
import codecs
import json
import os
import re
import runpy
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from shlex import join
from typing import TYPE_CHECKING

from autopoc.evidence import REDACTED, _json, _sanitize, sanitize_text
from autopoc.feature_demo import short_plain_text

if TYPE_CHECKING:
    from playwright.sync_api import Page

INTRO_MS, CHAPTER_MS, STEP_DONE_MS, OUTRO_MS = 3500, 2500, 1200, 4000
# Remove common terminal escape sequences before showing text in the recording.
_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\)|[@-_])")
_TERMINAL = """<!doctype html><html lang="en"><meta charset="utf-8">
<title>AutoPoC terminal</title><style>
body{background:#151515;color:#f0f0f0;margin:0;font:22px/1.45 monospace}
header{position:sticky;top:0;display:flex;gap:18px;align-items:center;padding:14px 28px;background:#292929;
font:500 20px/1.3 "Red Hat Text",sans-serif}header:empty{display:none}
#step{color:#9fb3c8}#use{flex:1}
#tag{background:#ee0000;color:#fff;border-radius:999px;padding:4px 14px;font-size:16px;
text-transform:uppercase}
pre{font:inherit;white-space:pre-wrap;overflow-wrap:anywhere;margin:0;padding:24px 28px}
.prompt{color:#7ee787}.command{color:#ffd866}
</style><header id="bar"></header><pre id="terminal"></pre></html>"""
# Cards follow the Red Hat standard presentation template: a red title field
# (black for use-case dividers) above a white band with the Red Hat logo, in
# Red Hat Display and Text. They are built with DOM APIs and textContent so
# storyboard text is never parsed as HTML, and a project's markup cannot alter
# them. Without the brand assets they keep the same layout in system fonts.
_SHOW_CARD = """([layout, kicker, title, lines, footer, brand]) => {
  if (brand.fonts && !document.getElementById('autopoc-brand')) {
    const weights = {Regular: 400, Medium: 500, Bold: 700};
    const style = document.createElement('style');
    style.id = 'autopoc-brand';
    style.textContent = Object.entries(brand.fonts).map(([name, url]) => {
      const [family, weight] = name.split('-');
      return `@font-face{font-family:"Red Hat ${family}";src:url("${url}") format("woff2");` +
        `font-weight:${weights[weight]}}`;
    }).join('');
    (document.head || document.documentElement).append(style);
  }
  const display = '"Red Hat Display", sans-serif', text = '"Red Hat Text", sans-serif';
  const node = (parent, content, style) => {
    const element = document.createElement('div');
    element.textContent = content;
    Object.assign(element.style, style);
    parent.append(element);
    return element;
  };
  const card = document.createElement('div');
  card.id = 'autopoc-card';
  Object.assign(card.style, {position: 'fixed', inset: '0', zIndex: '2147483647',
    display: 'grid', gridTemplateRows: '1fr 96px', background: '#ffffff'});
  const field = node(card, '', {background: layout === 'divider' ? '#151515' : '#ee0000',
    color: '#ffffff', padding: '0 96px', display: 'flex', alignItems: 'center', gap: '64px'});
  const main = node(field, '', {flex: '1.4'});
  node(main, kicker, {font: `500 22px/1.3 ${text}`, letterSpacing: '0.06em',
    textTransform: 'uppercase', color: layout === 'divider' ? '#ee0000' : '#ffffff'});
  node(main, title, {font: `500 54px/1.15 ${display}`, margin: '16px 0 24px'});
  const closing = layout === 'closing';
  for (const line of closing ? [] : lines) node(main, line, {font: `400 26px/1.45 ${text}`});
  if (footer) node(main, footer, closing
    ? {font: `500 30px/1.35 ${display}`, paddingLeft: '20px', borderLeft: '6px solid #ffffff'}
    : {font: `400 20px/1.4 ${text}`, marginTop: '32px'});
  if (closing) {
    const list = node(field, '', {flex: '1'});
    for (const line of lines) node(list, line, {font: `500 26px/1.4 ${text}`, margin: '14px 0'});
  }
  const band = node(card, '', {display: 'flex', alignItems: 'center',
    justifyContent: 'flex-end', padding: '0 64px'});
  if (brand.logo) {
    const logo = document.createElement('img');
    logo.src = brand.logo;
    logo.alt = 'Red Hat';
    logo.style.height = '40px';
    band.append(logo);
  }
  (document.body || document.documentElement).append(card);
  const credit = document.getElementById('autopoc-credit');
  if (credit) {
    const transition = card.animate([{clipPath: 'inset(0 0 0 100%)'}, {clipPath: 'inset(0)'}], 400);
    transition.finished.then(() => credit.remove());
  }
  return document.fonts.ready.then(() => true);
}"""
_HIDE_CARD = "() => document.getElementById('autopoc-card')?.remove()"


def show_credit(page: Page) -> None:
    """Show the shared opening before the title or first browser navigation."""
    asset = Path(__file__).with_name("demo-credit.png")
    page.evaluate(
        """async src => {
          const image = new Image();
          image.src = src;
          await image.decode();
          image.id = 'autopoc-credit';
          image.style.cssText = 'position:fixed;inset:0;width:100%;height:100%;' +
            'object-fit:contain;background:white;z-index:2147483647';
          document.body.append(image);
        }""",
        "data:image/png;base64," + base64.b64encode(asset.read_bytes()).decode(),
    )
    page.wait_for_timeout(7600)


def _brand() -> dict:
    """Red Hat fonts and logo from the renderer's committed brand assets, as data URLs."""
    default = Path(__file__).resolve().parents[2] / "renderer/assets/redhat"
    root = Path(os.environ.get("AUTOPOC_BRAND_ASSETS", default))
    try:
        fonts = {
            f"{family}-{weight}": "data:font/woff2;base64,"
            + base64.b64encode(
                (root / f"fonts/RedHat{family}-{weight}.woff2").read_bytes()
            ).decode()
            for family, weight in (("Display", "Medium"), ("Text", "Regular"), ("Text", "Medium"))
        }
        logo = (root / "logos/redhat-logo-standard.svg").read_bytes()
    except OSError:
        # ponytail: an unbranded card beats a failed recording; the layout stays the same.
        return {}
    return {"fonts": fonts, "logo": "data:image/svg+xml;base64," + base64.b64encode(logo).decode()}


class Recorder:
    """Shows the validated storyboard on camera and keeps a clip-relative timeline.

    UI scenarios receive this object and drive ``recorder.page`` directly.
    """

    def __init__(self, page: Page, story: dict, origin: float) -> None:
        self.page = page
        self.story = story
        self.origin = origin
        self.timeline: list[dict] = []
        self._next = 0
        self._in_step = False
        self.brand = _brand()

    def _now(self) -> float:
        return round(time.monotonic() - self.origin, 2)

    def _card(
        self,
        event: dict,
        layout: str,
        kicker: str,
        title: str,
        lines: list[str],
        footer: str,
        delay: int,
    ) -> None:
        event["at"] = self._now()
        self.page.evaluate(_SHOW_CARD, [layout, kicker, title, lines, footer, self.brand])
        self.page.wait_for_timeout(delay)
        event["end"] = self._now()
        self.timeline.append(event)

    def intro(self) -> None:
        start = self._now()
        show_credit(self.page)
        self.timeline.append(
            {"event": "credit", "at": start, "end": self._now(), "voiceover": True}
        )
        story = self.story
        if overview := story.get("overview"):
            lines = [overview["description"], story["pitch"]]
            footer = "PoC scope   /   " + overview["scope"]
            delay = 14000
        else:
            count = len(story["chapters"])
            lines = [f"Challenge: {story['problem']}", f"Solution: {story['pitch']}"]
            footer = f"{count} major use case{'s' * (count > 1)}, live on OpenShift"
            if story["strategy"]:
                footer += " · Strategy fit: " + ", ".join(story["strategy"])
            delay = 13000 if "evidence" in story else INTRO_MS
        self._card(
            {"event": "intro"},
            "title",
            "AutoPoC live demo",
            story["title"],
            lines,
            footer,
            delay,
        )
        if "opening" in story:
            from autopoc.demo_opening import show_opening

            show_opening(self, story["opening"])
        self.page.evaluate(_HIDE_CARD)

        if "evidence" in story:
            self._explanation(
                "setup", "Deployment", "How the project runs", story["evidence"]["setup"], 18000
            )

    def _explanation(
        self, event: str, label: str, title: str, lines: list[str], delay: int
    ) -> None:
        self._card({"event": event}, "divider", label, title, lines, "", delay)
        self.page.evaluate(_HIDE_CARD)

    def _finish_chapter(self) -> None:
        if self._in_step:
            raise ValueError("Finish the current step before leaving its chapter")
        if self._next:
            chapter = self.story["chapters"][self._next - 1]["id"]
            if not any(e.get("chapter") == chapter and e["event"] == "step" for e in self.timeline):
                raise ValueError(f"Chapter {chapter} needs a completed step")

    def chapter(self, chapter_id: str) -> None:
        """Introduce the next storyboard use case before the scenario performs it."""
        chapters = self.story["chapters"]
        if self._next >= len(chapters) or chapters[self._next]["id"] != chapter_id:
            raise ValueError("Scenario chapters must follow the storyboard order")
        self._finish_chapter()
        chapter = chapters[self._next]
        self._next += 1
        self._card(
            {"event": "chapter", "id": chapter_id},
            "divider",
            f"Use case {self._next} of {len(chapters)} · {chapter['capability']}",
            chapter["title"],
            [chapter["value"]],
            "",
            4000 if "evidence" in self.story else CHAPTER_MS,
        )
        self._entered(chapter)
        self.page.evaluate(_HIDE_CARD)

    def _entered(self, chapter: dict) -> None:
        """Hook for recorders that show the active use case outside the card."""

    @contextmanager
    def step(self, caption: str) -> Iterator[None]:
        """Record the step in the private timeline after its checks pass."""
        if not self._next:
            raise ValueError("Start a storyboard chapter before its first step")
        if self._in_step or not short_plain_text(caption, 80):
            raise ValueError("Step captions must be short plain text and not nested")
        chapter = self.story["chapters"][self._next - 1]["id"]
        event = {"event": "step", "chapter": chapter, "at": self._now(), "text": caption}
        self._in_step = True
        try:
            yield
        finally:
            self._in_step = False
        event["end"] = self._now()
        self.timeline.append(event)
        # Hold the result briefly so viewers can see the outcome.
        self.page.wait_for_timeout(STEP_DONE_MS)

    def outro(self) -> None:
        chapters = self.story["chapters"]
        if self._next != len(chapters):
            raise ValueError("Scenario skipped storyboard chapters")
        self._finish_chapter()
        if "evidence" in self.story:
            evidence = self.story["evidence"]
            numbers = {c["id"]: i for i, c in enumerate(chapters, 1)}
            rows = [
                f"{name}   ·   " + (f"Chapter {numbers[target]}" if target else "Tested off camera")
                for name, target in evidence["checks"].items()
            ]
            for offset in range(0, len(rows), 5):
                self._explanation(
                    "checks",
                    "Original PoC results",
                    f"{len(rows)} of {len(rows)} checks passed",
                    rows[offset : offset + 5],
                    18000,
                )
            self._explanation(
                "limits", "Scope of this run", "What the results mean", evidence["limits"], 22000
            )
            self._card(
                {"event": "outro"},
                "title",
                "Thank you",
                "Questions & answers",
                [self.story["takeaway"]],
                "",
                9000,
            )
            return
        lines = [f"✓ {chapter['title']}" for chapter in chapters]
        # The final card stays on screen so the clip ends on the takeaway.
        self._card(
            {"event": "outro"},
            "closing",
            "Shown live on OpenShift",
            self.story["title"],
            lines,
            self.story["takeaway"],
            OUTRO_MS,
        )


def _project_json(output: str, fields: tuple[str, ...]) -> str:
    """Only show scalar leaves, preserving their original field paths and values."""
    if (
        not isinstance(fields, tuple)
        or not 1 <= len(fields) <= 8
        or len(set(fields)) != len(fields)
    ):
        raise ValueError("Select one to eight distinct JSON fields")
    document = _sanitize(_json(output.encode()))
    selected = {}
    for field in fields:
        if not re.fullmatch(r"[a-zA-Z0-9_-]+(?:\.[a-zA-Z0-9_-]+)*", field):
            raise ValueError("Invalid JSON field path")
        value = document
        for key in field.split("."):
            if isinstance(value, dict) and key in value:
                value = value[key]
            elif isinstance(value, list) and key.isdecimal() and int(key) < len(value):
                value = value[int(key)]
            else:
                raise ValueError("Missing JSON field")
        if isinstance(value, (list, dict)) or len(str(value)) > 160:
            raise ValueError("Select short scalar JSON fields")
        selected[field] = value
    text = json.dumps(selected, indent=2, ensure_ascii=False) + "\n"
    if REDACTED in text or sanitize_text(text) != text:
        raise ValueError("Selected JSON contains sensitive data")
    return text


class Terminal(Recorder):
    def __init__(self, page: Page, story: dict, origin: float) -> None:
        super().__init__(page, story, origin)
        page.set_content(_TERMINAL)

    def _show(self, text: str, style: str = "") -> None:
        self.page.evaluate(
            """async ([text, style]) => {
                const terminal = document.getElementById('terminal');
                const node = document.createElement('span');
                node.className = style;
                terminal.append(node);
                if (style === "command") {
                    // Preserve the 16 ms typing pace without adding a Playwright
                    // round trip for every character on a busy recording pod.
                    const start = performance.now();
                    for (;;) {
                        const end = 1 + Math.floor((performance.now() - start) / 16);
                        if (end >= text.length) break;
                        node.textContent = text.slice(0, end);
                        window.scrollTo(0, document.body.scrollHeight);
                        await new Promise(resolve => setTimeout(resolve, 32));
                    }
                }
                node.textContent = text;
                window.scrollTo(0, document.body.scrollHeight);
            }""",
            [text, style],
        )

    def _entered(self, chapter: dict) -> None:
        # Each use case starts on a clean screen under a persistent chapter header.
        self.page.evaluate(
            """([step, title, tag]) => {
                const bar = document.getElementById('bar');
                bar.replaceChildren(...[['step', step], ['use', title], ['tag', tag]].map(
                    ([id, text]) => Object.assign(document.createElement('span'),
                        {id, textContent: text})));
                document.getElementById('terminal').replaceChildren();
            }""",
            [
                f"{self._next}/{len(self.story['chapters'])}",
                chapter["title"],
                chapter["capability"],
            ],
        )

    def clear(self) -> None:
        """Start the next command on an empty terminal, retaining the chapter header."""
        self.page.evaluate("() => document.getElementById('terminal').replaceChildren()")

    def cli(
        self,
        argv: list[str],
        *,
        caption: str | None = None,
        expected: str | None = None,
        stdin: str = "",
        json_fields: tuple[str, ...] | None = None,
    ) -> str:
        """Run a CLI and record its step label and verified output.

        Omit the caption only inside ``step()``, when the scenario checks the
        returned output before the step is marked done. With json_fields, only the
        requested scalar paths are displayed, returned and checked.
        """
        if caption is None:
            if not self._in_step:
                raise ValueError("Every CLI command needs a caption or an enclosing step")
            return self._run(argv, expected, stdin, json_fields)
        with self.step(caption):
            return self._run(argv, expected, stdin, json_fields)

    def _run(
        self, argv: list[str], expected: str | None, stdin: str, json_fields: tuple[str, ...] | None
    ) -> str:
        if len(stdin.encode()) > 4096:
            raise ValueError("CLI input exceeds the feature recording limit")
        command = join(argv)
        if sanitize_text(command) != command:
            raise ValueError("Command contains sensitive data")
        event = {"event": "command", "at": self._now(), "command": command}
        self._show("$ ", "prompt")
        self._show(command, "command")
        self._show("\n")
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        output = ""
        pending = ""
        with subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if json_fields is None else subprocess.DEVNULL,
        ) as process:
            assert process.stdin is not None and process.stdout is not None
            process.stdin.write(stdin.encode())
            process.stdin.close()
            while chunk := os.read(process.stdout.fileno(), 4096):
                pending += decoder.decode(chunk)
                if len(output) + len(pending) > 128 * 1024:
                    process.kill()
                    raise ValueError("CLI output exceeded the feature recording limit")
                if json_fields is not None:
                    continue
                lines, separator, pending = pending.rpartition("\n")
                if separator:
                    clean = sanitize_text(_ANSI.sub("", lines + separator))
                    output += clean
                    self._show(clean)
                else:
                    pending = lines or pending
            pending += decoder.decode(b"", final=True)
            if process.wait() != 0:
                raise ValueError("CLI scenario assertion failed")
            if json_fields is None:
                clean = sanitize_text(_ANSI.sub("", pending))
                output += clean
                self._show(clean)
            else:
                # Never stream a full response when a scenario requested selected fields.
                output = _project_json(pending, json_fields)
                self._show("Selected JSON fields\n", "prompt")
                self._show(output)
                event["json_fields"] = list(json_fields)
            if expected is not None and expected not in output:
                raise ValueError("CLI scenario assertion failed")
        self._show("\n" if not output.endswith("\n") else "")
        event["end"] = self._now()
        self.timeline.append(event)
        return output


def record(script: Path, output: Path, kind: str, story_path: Path) -> None:
    # Playwright is needed only on the capture path, not for other CLI consumers.
    from playwright.sync_api import sync_playwright

    story = json.loads(story_path.read_text())
    scenario = runpy.run_path(str(script))
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
            if "opening" in story
            else []
        )
        try:
            context = browser.new_context(
                viewport={"width": 1280, "height": 720},
                record_video_dir=output.parent,
                record_video_size={"width": 1280, "height": 720},
            )
            try:
                page = context.new_page()
                # ponytail: recording starts with the page, so this origin can trail
                # the first frame by tens of milliseconds; fine for narration cues.
                origin = time.monotonic()
                video = page.video
                if video is None:
                    raise RuntimeError("Browser recording is unavailable")
                recorder = (Terminal if kind == "cli" else Recorder)(page, story, origin)
                recorder.intro()
                scenario["run"](recorder)
                recorder.outro()
                page.wait_for_timeout(1500)
            finally:
                context.close()
            # Preserve only the selected page and only after all assertions pass.
            raw = Path(video.path())
            raw.replace(output)
            output.with_name("timeline.json").write_text(json.dumps(recorder.timeline))
        finally:
            browser.close()


if __name__ == "__main__":
    record(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4]))
