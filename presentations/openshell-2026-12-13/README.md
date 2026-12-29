# OpenShell deployment walkthrough

The December 13 edit opens with the project's purpose, explains the deployment in four animated Slidev scenes, then follows the recorded sandbox lifecycle through creation, execution and deletion. The closing card uses slide 14 of the Red Hat standard presentation template.

## Build the four deployment slides

From the repository root, use Bash and the Node.js version specified in `renderer/package.json`. The setup deck shares the renderer's pinned Slidev dependencies, TopoLoop runtime, theme and brand assets.

```bash
repo=$PWD
example=$repo/presentations/openshell-2026-12-13
work=$(mktemp -d)
deck=$work/setup/deck
mkdir -p "$deck"/{vendor,public/brand}
cp -R "$example/setup/deck/." "$deck"
cp "$repo"/renderer/package{,-lock}.json "$deck"
cp "$repo/renderer/components/redhat-theme.ts" "$deck/components"
cp -R "$repo/renderer/vendor/topoloop" "$deck/vendor"
cp -R "$repo"/renderer/assets/redhat/{fonts,logos} "$deck/public/brand"
(cd "$deck" && npm ci && npm run build)
```

## Recreate the video

The terminal in/out points refer to the original `feature-demo.webm` with SHA-256 `d80f1447d0ee8c28864edeee0cd04525c23e446455b99fdaa8d2cde680c3fa48`. Set `OPENSHELL_CAPTURE` and `REDHAT_TEMPLATE_ODP` to absolute paths to that recording and the template. Use a Python environment with Pillow, Playwright and its Chromium browser installed, and FFmpeg with libx264 and ffprobe on PATH. Set `AUTOPOC_SPEECH_ASSETS` to the verified Kokoro asset directory and `AUTOPOC_SPEECH_PYTHON` to the Python executable for that speech environment.

Run the following in the same shell after building the slides. Both stages write their intermediate files into the private work directory.

```bash
export PYTHONPATH="$repo/src${PYTHONPATH:+:$PYTHONPATH}"
export OPENSHELL_EDIT_DIR="$work/walkthrough"
for stage in walkthrough setup; do
    mkdir -p "$work/$stage/voice"
    cp "$example/$stage/scenes.json" "$work/$stage"
    (cd "$work/$stage" && "$AUTOPOC_SPEECH_PYTHON" "$example/voice.py") || exit 1
done
(
    set -e
    cd "$OPENSHELL_EDIT_DIR"
    python "$example/walkthrough/cards.py"
    python "$example/walkthrough/assemble.py"
    python "$example/walkthrough/verify.py"
) && (
    set -e
    cd "$work/setup"
    python "$example/setup/capture.py" 1 2 3 4
    python "$example/setup/finish.py"
)
```

The final step writes `openshell-deployment-walkthrough-<hash>.mp4` in `$work/setup`. It checks the chapter boundaries, setup animation and narration, full decode, and final Q&A frame.
