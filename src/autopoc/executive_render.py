"""Offline execution and publication packaging for sealed executive inputs."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path

from autopoc.executive_inputs import MAX_BYTES, TOPICS, verify_inputs
from autopoc.feature_demo import CLIP_NAME, MAX_DEMO_SECONDS, _verify_clip

TOPIC_TITLES = dict(
    zip(
        TOPICS,
        (
            "Repository purpose",
            "Testing strategy",
            "Test execution",
            "OpenShift and Kubernetes suitability",
        ),
    )
)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_path(path: Path) -> None:
    if any(parent.is_symlink() for parent in (path, *path.parents)):
        raise ValueError("Symbolic links are forbidden")


def _json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def _zip(destination: Path, files: dict[str, bytes]) -> None:
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100600 << 16
            archive.writestr(info, content)


def _tree(root: Path) -> dict[str, bytes]:
    files = {}
    if root.exists():
        for path in sorted(root.rglob("*")):
            _safe_path(path)
            if path.is_file():
                files[path.relative_to(root).as_posix()] = path.read_bytes()
    return files


def _reuse(output: Path, identity: str) -> dict:
    path = output / "presentation-manifest.json"
    _safe_path(path)
    try:
        manifest = json.loads(path.read_text())
        if manifest["status"] != "generated_unpublished" or manifest["input_sha256"] != identity:
            raise ValueError("Output directory conflicts with this render")
        core = {"source", "deck", "pdf", "video", "summary"}
        if not core <= set(manifest["artifacts"]) <= core | {"demo"}:
            raise ValueError("Output integrity conflict")
        for member in output.rglob("*"):
            _safe_path(member)
        voiceover = manifest.get("feature_demo", {}).get("voiceover")
        if voiceover and (
            voiceover["path"] != "feature-demo.mp4"
            or _sha((output / "feature-demo.mp4").read_bytes()) != voiceover["sha256"]
        ):
            raise ValueError("Standalone demo integrity conflict")
        for metadata in manifest["artifacts"].values():
            if metadata["status"] != "generated_unpublished":
                raise ValueError("Output integrity conflict")
            name = metadata["path"]
            if Path(name).name != name:
                raise ValueError("Invalid artifact path")
            artifact = output / name
            _safe_path(artifact)
            raw = artifact.read_bytes()
            if metadata["sha256"] != _sha(raw) or metadata["size"] != len(raw):
                raise ValueError("Output integrity conflict")
        return manifest
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("Output directory conflicts with this render") from exc


def _run_renderer(command: list[str], *, timeout: float, log_path: Path | None = None) -> None:
    """Bound the entire renderer process tree, including Chromium and FFmpeg."""
    descriptor = (
        os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        if log_path is not None
        else os.open(os.devnull, os.O_WRONLY)
    )
    with (
        os.fdopen(descriptor, "wb") as log,
        subprocess.Popen(
            command,
            start_new_session=True,
            stdout=log,
            stderr=log,
        ) as process,
    ):
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            raise
        if process.returncode:
            raise subprocess.CalledProcessError(process.returncode, command)


def _runtime_metrics(
    started: float, roots: list[Path], peak_path: Path = Path("/sys/fs/cgroup/memory.peak")
) -> dict:
    """Measure logical scratch bytes and the container's cgroup peak when available."""
    try:
        peak = int(peak_path.read_text().strip())
        peak = peak if peak > 0 else None
    except (OSError, ValueError):
        peak = None
    size = 0
    selected: list[Path] = []

    def fail_walk(error: OSError) -> None:
        raise error

    try:
        for root in sorted({p.absolute() for p in roots}, key=lambda p: len(p.parts)):
            if any(root.is_relative_to(parent) for parent in selected):
                continue
            _safe_path(root)
            if not root.is_dir():
                raise OSError("Scratch directory unavailable")
            selected.append(root)
            for directory, _, filenames in os.walk(root, followlinks=False, onerror=fail_walk):
                for name in filenames:
                    path = Path(directory) / name
                    if not path.is_symlink():
                        size += path.stat().st_size
    except (OSError, ValueError):
        size = None
    return {
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "peak_memory_bytes": peak,
        "scratch_usage_bytes": size,
    }


def feature_demo_command(
    slides: Path, clip: Path, output: Path, *, voice_tracks: tuple[Path, Path] | None = None
) -> list[str]:
    """Join the two videos while preserving narration and the slide-only captions."""
    normalize = (
        "fps=30,scale=1280:720:force_original_aspect_ratio=decrease:force_divisible_by=2,"
        "pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p,setpts=PTS-STARTPTS"
    )
    filters = (
        f"[0:v]{normalize}[slides];[1:v]{normalize}[demo];[slides][demo]concat=n=2:v=1:a=0[video]"
    )
    inputs = []
    audio = ["-map", "0:a?", "-c:a", "copy"]
    if voice_tracks:
        slide_pcm, demo_pcm = voice_tracks
        inputs = ["-i", str(slide_pcm), "-i", str(demo_pcm)]
        filters += ";[2:a][3:a]concat=n=2:v=0:a=1[voice]"
        audio = ["-map", "[voice]", "-c:a", "aac", "-b:a", "128k"]
    return [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-i",
        str(slides),
        "-i",
        str(clip),
        *inputs,
        "-filter_complex",
        filters,
        "-map",
        "[video]",
        *audio,
        "-map",
        "0:s?",
        "-c:s",
        "copy",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(output),
    ]


def render_executive(
    inputs_path: Path,
    output_dir: Path,
    *,
    timeout: int | None = None,
    worker_demo: Path | None = None,
) -> dict:
    """Verify inputs, render within a deadline, and preserve independently usable outputs.

    Only a complete output with matching input identity and artifact hashes is reused.
    Partial output is retained for inspection; retry in a new empty directory.
    """
    started = time.monotonic()
    _safe_path(inputs_path)
    if inputs_path.stat().st_size > MAX_BYTES:
        raise ValueError("Invalid sealed input size")
    # Freeze first so validation and execution always consume the same bytes.
    raw = inputs_path.read_bytes()
    with tempfile.TemporaryDirectory(prefix="autopoc-render-") as directory:
        private = Path(directory)
        sealed = private / "render-inputs.zip"
        sealed.write_bytes(raw)
        validated = verify_inputs(sealed)
        narrated = validated["versions"]["template"] in (3, 4)
        maximum = 3000 if narrated else 600
        timeout = maximum if timeout is None else timeout
        if type(timeout) is not int or not 1 <= timeout <= maximum:
            raise ValueError(f"Renderer timeout must be between 1 and {maximum} seconds")
        identity = _sha(raw)
        _safe_path(output_dir)
        if output_dir.exists() and any(output_dir.iterdir()):
            cached = _reuse(output_dir, identity)
            if worker_demo and cached["artifacts"].get("demo", {}).get("sha256") != _sha(
                worker_demo.read_bytes()
            ):
                raise ValueError("Cached demo differs from published worker video")
            return cached
        if validated["versions"]["template"] not in (2, 3, 4):
            raise ValueError("Legacy inputs require their original pinned renderer image")
        output_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
        os.chmod(output_dir, 0o700)
        data = private / "inputs"
        data.mkdir(mode=0o700)
        with zipfile.ZipFile(sealed) as archive:
            for name in ("narrative.json", "scenes.json", "versions.json"):
                (data / name).write_bytes(archive.read(name))
            evidence_hash = _sha(archive.read("evidence.zip"))
            if validated["feature_demo_sha256"]:
                (data / CLIP_NAME).write_bytes(archive.read(CLIP_NAME))
                (data / "review.json").write_bytes(archive.read("review.json"))
            if validated["versions"]["schema"] == 3:
                from autopoc.executive_story import derive_checks

                # Only verified metadata and bytes frozen above enter the browser.
                _json(data / "checks.json", derive_checks(validated["evidence_index"]))
                _json(data / "visuals.json", validated["visuals"])
                visual_root = data / "visuals/assets"
                visual_root.mkdir(parents=True, mode=0o700)
                with zipfile.ZipFile(io.BytesIO(archive.read("visuals.zip"))) as visuals:
                    for asset in validated["visuals"]["assets"]:
                        name = f"{asset['id']}.png"
                        (visual_root / name).write_bytes(visuals.read(f"assets/{name}"))
        renderer = Path(os.environ.get("AUTOPOC_RENDERER_ROOT", "/opt/autopoc/renderer"))
        engine_output = private / "rendered"
        engine_output.mkdir(mode=0o700)
        speech = engine_output / "speech"
        speech_assets = Path(os.environ.get("AUTOPOC_SPEECH_ASSETS", "/opt/autopoc/speech-assets"))

        def stage(command: list[str], name: str) -> None:
            remaining = timeout - (time.monotonic() - started)
            if remaining <= 0:
                raise subprocess.TimeoutExpired(command, timeout)
            _run_renderer(command, timeout=remaining, log_path=output_dir / name)

        try:
            command = ["node", str(renderer / "render.mjs"), str(data), str(engine_output)]
            try:
                stage(command + (["--stage", "prepare"] if narrated else []), "renderer.log")
            except subprocess.CalledProcessError:
                # A failed PDF export does not invalidate the checked browser deck.
                prepared = engine_output / "presentation-manifest.json"
                state = json.loads(prepared.read_text()) if prepared.is_file() else {}
                artifacts = state.get("artifacts", {})
                if (
                    not narrated
                    or artifacts.get("deck", {}).get("status") != "validated"
                    or artifacts.get("pdf", {}).get("status") != "failed"
                ):
                    raise
            if narrated:
                # The prepare process has exited, including its closed Chromium browser.
                stage(
                    [
                        os.environ.get(
                            "AUTOPOC_SPEECH_PYTHON", "/opt/autopoc/speech-venv/bin/python"
                        ),
                        "-m",
                        "autopoc.executive_speech",
                        "--narrative",
                        str(data / "narrative.json"),
                        "--scenes",
                        str(data / "scenes.json"),
                        "--output-dir",
                        str(speech),
                        "--asset-root",
                        str(speech_assets),
                    ],
                    "speech.log",
                )
                # No model process remains resident while the recording browser runs.
                stage(
                    command + ["--stage", "record", "--timeline", str(speech / "timeline.json")],
                    "record.log",
                )
        except (OSError, subprocess.SubprocessError):
            pass  # Independently completed deck/PDF remain useful after speech/video failure.
        clip_result = None
        if validated["feature_demo_sha256"]:
            clip_result = {"status": "failed", "sha256": validated["feature_demo_sha256"]}
            demo_speech = private / "demo-speech"
            if validated.get("feature_demo_narration"):
                # The narrated cut is published on its own, so it must not depend
                # on the slide video rendering or on appending the clip to it.
                try:
                    standalone = output_dir / "feature-demo.mp4"
                    if worker_demo is not None:
                        shutil.copyfile(worker_demo, standalone)
                    else:
                        stage(
                            [
                                os.environ.get(
                                    "AUTOPOC_SPEECH_PYTHON", "/opt/autopoc/speech-venv/bin/python"
                                ),
                                "-m",
                                "autopoc.demo_voiceover",
                                "--clip",
                                str(data / CLIP_NAME),
                                "--review",
                                str(data / "review.json"),
                                "--assets",
                                str(speech_assets),
                                "--output",
                                str(demo_speech),
                            ],
                            "feature-demo-speech.log",
                        )
                        shutil.copyfile(demo_speech / standalone.name, standalone)
                    clip_result["voiceover"] = {
                        "voice": "af_heart",
                        "cues": len(validated["feature_demo_narration"]),
                        "path": standalone.name,
                        "sha256": _sha(standalone.read_bytes()),
                    }
                except (OSError, ValueError, subprocess.SubprocessError):
                    pass  # The slide video and its outputs remain independently useful.
            slides_video = engine_output / "executive-summary.mp4"
            narration_ready = clip_result.get("voiceover") or not validated.get(
                "feature_demo_narration"
            )
            if slides_video.is_file() and narration_ready:
                try:
                    voice_tracks = None
                    if clip_result.get("voiceover"):
                        voice_tracks = (
                            engine_output / "padded-narration.wav",
                            worker_demo or demo_speech / "narration.wav",
                        )
                    else:
                        _verify_clip(data / CLIP_NAME, MAX_DEMO_SECONDS + 5)
                    joined = private / "with-feature-demo.mp4"
                    stage(
                        feature_demo_command(
                            slides_video,
                            worker_demo or data / CLIP_NAME,
                            joined,
                            voice_tracks=voice_tracks,
                        ),
                        "feature-demo.log",
                    )
                    stage(
                        ["ffmpeg", "-v", "error", "-xerror", "-i", str(joined), "-f", "null", "-"],
                        "feature-demo-validation.log",
                    )
                    joined.replace(slides_video)
                    clip_result["status"] = "appended"
                except (OSError, ValueError, subprocess.SubprocessError, KeyError):
                    pass  # A valid slide video remains independently useful.
        engine_manifest = engine_output / "presentation-manifest.json"
        state = json.loads(engine_manifest.read_text()) if engine_manifest.is_file() else {}
        recovery = {
            "schema_version": 1,
            "run_id": validated["run_id"],
            "input_sha256": identity,
            "evidence_sha256": evidence_hash,
            "renderer_image": validated["versions"]["image"],
            "template_version": validated["versions"]["template"],
            "command": "autopoc-tools executive-render --inputs render-inputs.zip --output-dir output",
        }
        manifest = {
            "schema_version": 1,
            "run_id": validated["run_id"],
            "input_sha256": identity,
            "evidence_sha256": evidence_hash,
            "source_hashes": validated["evidence_index"]["files"],
            "versions": validated["versions"],
            "scenes": state.get("scenes", []),
            **(
                {"narration": state.get("narration", {"engine": "kokoro", "voice": "af_heart"})}
                if narrated
                else {}
            ),
            "status": "partial",
            "artifacts": {},
        }

        if clip_result:
            manifest["feature_demo"] = clip_result

        def artifact(key: str, name: str, content: bytes) -> None:
            if narrated and len(content) > {"source": 512 * 1024**2, "video": 1024**3}.get(
                key, 256 * 1024**2
            ):
                manifest["artifacts"][key] = {
                    "status": "failed",
                    "error": "Artifact exceeds format size limit",
                }
                return
            (output_dir / name).write_bytes(content)
            manifest["artifacts"][key] = {
                "status": "generated_unpublished",
                "path": name,
                "sha256": _sha(content),
                "size": len(content),
            }

        source = engine_output / "source"
        source_files = {
            "render-inputs.zip": raw,
            "recovery.json": json.dumps(recovery, indent=2).encode(),
        }
        # ponytail: fixed trusted template allowlist; extend only with reviewed renderer assets.
        for name in (
            "slides.md",
            "package.json",
            "package-lock.json",
            "style.css",
            "transcript.txt",
            "checks.json",
            "visuals.json",
        ):
            path = source / name
            _safe_path(path)
            if path.is_file():
                source_files[name] = path.read_bytes()
        for name in ("components", "vendor", "assets", "public"):
            source_files.update({f"{name}/{k}": v for k, v in _tree(source / name).items()})
        source_files.update(
            {
                name: (data / name).read_bytes()
                for name in ("narrative.json", "scenes.json", "versions.json")
            }
        )
        if validated["versions"]["schema"] == 3:
            for name in ("checks.json", "visuals.json"):
                source_files[name] = (data / name).read_bytes()
            # Keep inspectable reviewed assets even when preparation could not start.
            for asset in validated["visuals"]["assets"]:
                name = f"{asset['id']}.png"
                source_files[f"public/visuals/{name}"] = (
                    data / "visuals/assets" / name
                ).read_bytes()
        for name in (
            "render.mjs",
            "branding.mjs",
            "scene-validation.mjs",
            "storyboard.mjs",
            "check-timing.mjs",
            "audio.mjs",
            "requirements.lock",
            "pyproject.toml",
            "README.md",
        ):
            path = renderer / name
            if path.is_file():
                source_files[name] = path.read_bytes()
        if narrated:
            for name in ("timeline.json", "transcript.txt", "captions.vtt"):
                path = speech / name
                _safe_path(path)
                if path.is_file():
                    # The spoken transcript is a different format from the deck's
                    # own source/transcript.txt collected above. Keeping the bare
                    # name would drop the one the deck actually shipped.
                    key = "narration/transcript.txt" if name == "transcript.txt" else name
                    source_files[key] = path.read_bytes()
            source_files.update(
                {f"narration/{k}": v for k, v in _tree(speech / "narration").items()}
            )
            # Retain identity and notices, never the 327MB model or voice tensors.
            for name in ("manifest.json",):
                path = speech_assets / name
                _safe_path(path)
                if path.is_file():
                    source_files[f"speech-assets/{name}"] = path.read_bytes()
            source_files.update(
                {
                    f"speech-assets/licenses/{k}": v
                    for k, v in _tree(speech_assets / "licenses").items()
                }
            )
            # The lexicon changed what was spoken, so recovery must be able to
            # show which pronunciations the timeline identity refers to. Importing
            # the speech module validates the lexicon at import time; speech itself
            # runs out of process precisely so a bad lexicon cannot discard the
            # deck and PDF, so this import must not either.
            try:
                from autopoc.executive_speech import LEXICON_PATH
            except ValueError:
                pass  # Recovery omits a lexicon the narration subprocess also rejected.
            else:
                if LEXICON_PATH.is_file():
                    source_files["speech-assets/kokoro_lexicon.json"] = LEXICON_PATH.read_bytes()
        (output_dir / "render-inputs.zip").write_bytes(raw)
        _json(output_dir / "recovery.json", recovery)
        _zip(output_dir / "executable-source.zip", source_files)
        artifact(
            "source", "executable-source.zip", (output_dir / "executable-source.zip").read_bytes()
        )
        static = _tree(source / "dist")
        if (
            "index.html" in static
            and state.get("artifacts", {}).get("deck", {}).get("status") == "validated"
        ):
            for name in ("checks.json", "visuals.json"):
                if name in source_files:
                    static[name] = source_files[name]
            _zip(output_dir / "static-site.zip", static)
            artifact("deck", "static-site.zip", (output_dir / "static-site.zip").read_bytes())
        else:
            manifest["artifacts"]["deck"] = {"status": "failed"}
        for key, suffix in (("pdf", "pdf"), ("video", "mp4")):
            path = engine_output / f"executive-summary.{suffix}"
            _safe_path(path)
            if (
                path.is_file()
                and state.get("artifacts", {}).get(key, {}).get("status") == "validated"
            ):
                artifact(key, path.name, path.read_bytes())
            else:
                manifest["artifacts"][key] = {"status": "failed"}
        if validated.get("feature_demo_narration"):
            # Reviewed demo narration makes the standalone narrated cut an expected output.
            standalone = output_dir / "feature-demo.mp4"
            if clip_result and clip_result.get("voiceover") and standalone.is_file():
                artifact("demo", standalone.name, standalone.read_bytes())
            else:
                manifest["artifacts"]["demo"] = {"status": "failed"}
        narrative = validated["narrative"]
        summary = [
            f"# {narrative['project_name']} executive summary",
            f"Run: {validated['run_id']}",
            "Report: archived report.md in render-inputs.zip → evidence.zip.",
        ]
        if clip_result:
            summary.append(
                "The final video chapter shows the recorded use case on OpenShift."
                if clip_result["status"] == "appended"
                else "The use-case clip could not be added to the executive video."
            )
        if narrated:
            claims = {claim["id"]: claim for claim in narrative["claims"]}
            for slide in narrative["slides"]:
                summary.append(f"\n## {slide['title']}\n")
                summary.extend(
                    f"- {claims[id]['text']} (Evidence: {', '.join(claims[id]['sources'])})"
                    for id in slide["bullet_claim_ids"]
                )
            if narrative["coverage_gaps"]:
                summary.append("\n## Evidence gaps\n")
                summary.extend(f"- {gap}" for gap in narrative["coverage_gaps"])
            if narrative["conflicts"]:
                summary.append("\n## Conflicting evidence\n")
                summary.extend(f"- {conflict['text']}" for conflict in narrative["conflicts"])
        else:
            for topic, title in TOPIC_TITLES.items():
                summary.append(f"\n## {title}\n")
                summary.extend(
                    f"- {claim['text']} (Evidence: {', '.join(claim['sources'])})"
                    for claim in narrative[topic]
                )
            summary.append("\n## Limitations\n")
            summary.extend(f"- {text}" for text in narrative["limitations"])
        for key, metadata in manifest["artifacts"].items():
            if metadata["status"] == "failed":
                summary.append(
                    f"- {key.title()} generation failed; available outputs are retained."
                )
            else:
                summary.append(f"- [{key.title()}]({metadata['path']}) — generated, unpublished.")
        summary.append(
            (
                "- Heart narration uses the exact reviewed script; animation timing is illustrative. No live tests were replayed."
                if narrated
                else "- Silent video; animation timing is illustrative. No live tests were replayed."
            )
        )
        artifact("summary", "executive-summary.md", ("\n\n".join(summary) + "\n").encode())
        if all(a["status"] == "generated_unpublished" for a in manifest["artifacts"].values()):
            manifest["status"] = "generated_unpublished"
        roots = [private, output_dir]
        roots.extend(
            Path(os.environ[name]) for name in ("TMPDIR", "XDG_CACHE_HOME") if name in os.environ
        )
        manifest["runtime"] = _runtime_metrics(started, roots)
        _json(output_dir / "presentation-manifest.json", manifest)
        return manifest


def cmd_executive_render(args: argparse.Namespace) -> None:
    """Run the standalone offline renderer; publication is managed separately."""
    if args.inputs:
        if not args.output_dir:
            raise ValueError("Local rendering requires --output-dir")
        result = render_executive(
            Path(args.inputs),
            Path(args.output_dir),
            **(
                {"timeout": args.timeout_seconds}
                if getattr(args, "timeout_seconds", None) is not None
                else {}
            ),
        )
    else:
        from autopoc.executive_cluster import render_remote

        result = render_remote(args)
    print(json.dumps(result, indent=2))
    if result.get("status") in {"partial", "failed"}:
        raise SystemExit(1)


def register_cli(subparsers) -> None:
    """Register with the existing argparse tool dispatcher."""
    parser = subparsers.add_parser("executive-render", help="Render a verified sealed input ZIP")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--inputs")
    mode.add_argument("--input-id")
    parser.add_argument("--output-dir")
    parser.add_argument("--timeout-seconds", type=int, default=None)
    parser.add_argument("--input-sha256")
    parser.add_argument("--recovery-id")
    parser.add_argument("--recovery-sha256")
    parser.set_defaults(func=cmd_executive_render)
