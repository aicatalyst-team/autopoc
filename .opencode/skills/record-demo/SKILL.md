---
name: record-demo
description: Record a demo video of a completed PoC deployment on OpenShift. Captures a side-by-side view of the OpenShift Console topology and a terminal running sanity tests. Uses Playwright headless with record_video_dir, ffmpeg hstack compositing, and ttyd in a container. Uploads to Google Drive. Use this skill when asked to "record a demo", "create a demo video", or "capture a demo" for an existing PoC project.
---

# Record-Demo Skill

Record a short demo video for a completed PoC deployment. The video captures a
side-by-side view of the OpenShift Console (Topology view) and a web terminal
running the PoC sanity tests.

## Prerequisites

- A completed PoC deployment still active on the cluster (pods running,
  services accessible) in namespace `poc-<project-name>`.
- Required environment variables are set (see Phase 1).

## Invocation

This skill is triggered by the `record-demo` launcher script:

```bash
scripts/record-demo.sh <project-name>
```

Or directly via OpenCode:

```
Record demo video for <project-name>
```

The skill expects `AUTOPOC_PROJECT_NAME` to be set in the environment.

---

## Phase 1: Validate ✦ MANDATORY

**Goal:** Confirm all prerequisites are met before generating the recording
script.

### Steps

1. **Determine the PoC namespace:**
   The namespace is `poc-<project-name>`, derived from `AUTOPOC_PROJECT_NAME`.

2. **Discover the deployment from the live cluster:**
   There is no `poc-state.yaml` available — it was ephemeral in the original
   PoC Job pod. Instead, gather all context from the live cluster:
   ```bash
   # List running pods
   kubectl get pods -n poc-<project-name> --no-headers

   # List services with ports
   kubectl get svc -n poc-<project-name> -o jsonpath='{range .items[*]}{.metadata.name}:{.spec.ports[0].port}{"\n"}{end}'

   # List deployments with images
   kubectl get deployments -n poc-<project-name> -o jsonpath='{range .items[*]}{.metadata.name} -> {.spec.template.spec.containers[0].image}{"\n"}{end}'

   # List routes (if any)
   kubectl get routes -n poc-<project-name> --no-headers
   ```
   - FAIL if no pods are running.
   - Log the pod names, services, ports, and images.

3. **Health-check the services:**
   For each service with a port, try hitting `/health`:
   ```python
   for svc_name, port in services:
       url = f"http://{svc_name}.poc-<project-name>.svc:{port}/health"
       # GET request with 5s timeout
   ```
   Log which services are healthy. This information feeds into the test
   script generation in Phase 2.

4. Use the current project's deployment, components and observed test scenarios to choose what to demonstrate. The recorder launcher resolves the matching report separately for the independent reviewer.

5. **Verify required environment variables:**
   - `OPENSHIFT_CONSOLE_URL` — console URL (injected by `record-demo.sh`).
   - `OPENSHIFT_CONSOLE_USERNAME` — for console login.
   - `OPENSHIFT_CONSOLE_PASSWORD` — for console login.
   - `OPENSHIFT_IDP_NAME` — identity provider name (default: `keycloak`).
   - FAIL if console credentials or console URL are missing.

6. **Grant the console user view access to the PoC namespace:**
   The console user needs `view` access to see the Topology view.
   This is done per-recording since each PoC uses a different namespace.
   ```bash
   oc adm policy add-role-to-user view "$OPENSHIFT_CONSOLE_USERNAME" -n poc-<project-name>
   ```
   This uses the pod's ServiceAccount (autopoc-runner) which has permission
   to create RoleBindings.

7. **Verify console is reachable:**
   ```bash
   curl -sSk -o /dev/null -w '%{http_code}' "$OPENSHIFT_CONSOLE_URL"
   ```
   Expect a redirect (302) or success (200).

### Failure Behavior

If validation fails (no pods running, missing credentials), do NOT proceed
to Phase 2. Report the error and exit.

---

## Phase 2: Script ✦ MANDATORY

**Goal:** Generate a Playwright Python script that automates the recording.

### Context for Script Generation

Load the reference template from `references/recording-script-template.md`.
This template provides the complete structure. You **customize** the following
project-specific parts based on the cluster discovery from Phase 1:

- **Console URL and namespace** for the Topology view.
- **Login credentials** and IDP name.
- **Terminal commands** — write a shell test script based on the discovered
  services and ports. Use health-check endpoints, test the service-specific
  APIs (e.g., POST /filter for filter services). If a `poc_test.py` was
  found on the GitHub `autopoc-artifacts` branch, base the commands on that.
- **Wait conditions** — what patterns to look for in terminal output to know
  tests are done. Use a sentinel like `echo DEMO_DONE` at the end.
- **Timing** — how long to pause on the topology view, how long tests take.

### Script Generation Rules

1. **Read** `references/recording-script-template.md` for the script structure.
2. **Read** `references/auth-providers.md` for the login implementation.
3. **Generate** a complete Python script at
   `$AUTOPOC_WORK_DIR/<project>/demo/record.py`.
4. The script MUST be **self-contained** — no imports from the autopoc package.
   It should only depend on:
   - `playwright` (Python package, pre-installed in the container).
   - Python stdlib (`subprocess`, `time`, `os`, `signal`, `json`, `pathlib`).
5. The script MUST handle cleanup (kill ttyd) even on failure.
   No Xvfb or ffmpeg processes to manage during recording — Playwright records
   each context natively via `record_video_dir`, and ffmpeg runs only once as
   a post-processing step.
6. The script MUST exit with code 0 on success, non-zero on failure.

### What the Script Does

The generated script follows this sequence:

```
1. Start ttyd on port 7681 (writable mode, bash shell)
2. Wait 2s for ttyd to initialize
3. Launch Chromium via Playwright in headless mode (no display needed)
4. Create two browser contexts with record_video_dir:
   - Context 1 (left pane):  viewport 960x1080, records to left.webm
   - Context 2 (right pane): viewport 960x1080, records to right.webm
5. Context 1: Navigate to console → login → dismiss banners → topology view
   - After login, dismiss any "Welcome to OpenShift" tour/popover banners
   - Navigate to topology, dismiss banners again if they reappear
   - Wait for topology to render
   - Pause 5s to show the topology
6. Context 2: Navigate to ttyd (http://localhost:7681)
   - Wait for terminal prompt
   - Type and execute the test commands
   - Wait for tests to complete
7. Pause 5s to show final state (both contexts still recording)
8. Close both contexts (this finalizes the WebM recordings)
9. Close the browser
10. Kill ttyd
11. Composite left.webm + right.webm and prepend the voiced Red Hat credit in the same ffmpeg pass → demo.webm (1920x1080)
12. Output the video path
```

### Red Hat opening credit

Start every new demo with the supplied full-screen "Created by AutoPoC"
credit. Use `/opt/autopoc/src/autopoc/demo-credit.png` in the recorder image
or the corresponding file under `src/autopoc` when running locally. Use the
template's FFmpeg filter to prepend it after composing the two panes.

Check the first seconds for one complete Red Hat logo and team credit before
the live view. Use the matching `demo-credit.opus` alongside the PNG for the Heart
voice-over. It includes the lead-in. Start the 400 ms wipe at 7.6 seconds.
Check the audio and preserve the entire voiced credit during review edits.

### Output

- Recording script: `$AUTOPOC_WORK_DIR/<project>/demo/record.py`
- Test script (if generated): `$AUTOPOC_WORK_DIR/<project>/demo/poc_test.sh`

---

## Phase 3: Record ✦ MANDATORY

**Goal:** Execute the Playwright script to produce the demo video.

### Steps

1. **Create the output directory:**
   ```bash
   mkdir -p $AUTOPOC_WORK_DIR/<project>/demo
   ```

2. **Install Playwright browsers** (if not already installed):
   ```bash
   playwright install chromium
   ```
   Note: In the container image, browsers are pre-installed. This step is a
   safety net.

3. **Execute the recording script:**
   ```bash
   python $AUTOPOC_WORK_DIR/<project>/demo/record.py
   ```
   - No `DISPLAY` variable needed — Playwright runs in headless mode.
   - Timeout: **10 minutes** maximum. If the script hasn't finished, kill it.

4. **Verify the output:**
   - Check that `demo.webm` exists at the expected path.
   - Check file size is reasonable (> 100KB, < 500MB).
   - Optionally probe with ffmpeg:
     ```bash
     ffprobe -v quiet -print_format json -show_format demo.webm
     ```

5. **Log the output** — report the video path, file size, and duration.

### Failure Handling

If the recording script fails:
1. Check stderr/stdout for error messages.
2. Common failures:
   - **Console login failed**: Check credentials, IDP name, console URL.
     If the OAuth redirect is stuck, the script should fall back to
     terminal-only recording mode.
   - **Topology didn't load**: Namespace might be wrong, or no resources in the
     namespace. Verify with `kubectl get all -n <namespace>`.
   - **ttyd connection failed**: ttyd might not have started. Check if port 7681
     is listening.
   - **ffmpeg hstack failed**: Check that both per-context WebM files were
     created. Verify libvpx codec is available.
   - **Timeout**: Tests took too long. Consider reducing test scope or
     increasing the timeout.
3. Do NOT retry automatically — the user should review the error and re-run.

---

## Review and revise the recording

When `AUTOPOC_RECORDER_AUTOREVIEW=1`, the launcher owns refinement and final upload. Finish the recording, report its location, and return. Skip the agent's upload below. For direct skill invocation, run `python -m autopoc.recorder_review` before upload. The independent review gives the generator timestamped edits. Accepted changes replace `demo.webm` before delivery. Read the receipt for the verdict and outstanding capture needs.

## Phase 4: Upload ✦ NON-BLOCKING

**Goal:** Upload the recorded video to Google Drive.

> **CRITICAL: You MUST use the CLI tool below. Do NOT write inline Google
> Drive API code.** The CLI tool handles Shared Drive compatibility
> (`supportsAllDrives=True`) and folder targeting. Without these, the upload
> will fail with "Service Accounts do not have storage quota." because
> service accounts cannot own files in personal Drive — they can only
> write to Shared Drives via the tool's `--folder-id` parameter.

### Steps

1. **Check prerequisites:**
   - The demo video file exists at `$AUTOPOC_WORK_DIR/<project>/demo/demo.webm`.
   - `AUTOPOC_SHEET_CREDENTIALS` env var points to the Google SA credentials
     JSON (typically `/etc/autopoc/google-sa/credentials.json`).
   - `GOOGLE_DOCS_FOLDER_ID` env var is set (the target Shared Drive folder).
   - If either is missing, skip upload and report "not uploaded".

2. **Upload using the CLI tool (mandatory — do not use inline code):**
   ```bash
   python -m autopoc.cli_tools google-drive-upload \
     "$AUTOPOC_WORK_DIR/<project>/demo/demo.webm" \
     --file-name "[AutoPoC] <project_name> Demo Video" \
     --credentials "$AUTOPOC_SHEET_CREDENTIALS" \
     --folder-id "$GOOGLE_DOCS_FOLDER_ID"
   ```
   This outputs JSON on success:
   ```json
   {"success": true, "file_id": "...", "web_view_link": "...", "file_name": "...", "size_bytes": ...}
   ```

3. **Parse the JSON output** for `web_view_link` and report it as the Drive URL.

### Failure Handling

If upload fails:
- Log the error but do NOT fail the pipeline.
- The video is still available locally.

---

## Phase 5: Report ✦ MANDATORY

**Goal:** Write a final summary of the recording.

### Steps

1. **Write a summary** to stdout:
   ```
   === Demo Video Recording Complete ===
   Project:    <project_name>
   Video:      <video_path>
   Duration:   <duration>s
   Resolution: 1920x1080
   Format:     WebM
   Drive URL:  <drive_url or "not uploaded">
   ```

---

## Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `AUTOPOC_PROJECT_NAME` | Yes | — | Project name |
| `AUTOPOC_WORK_DIR` | No | `/tmp/autopoc` | Working directory |
| `OPENSHIFT_CONSOLE_URL` | Yes | — | Console URL (injected by `record-demo.sh`) |
| `OPENSHIFT_CONSOLE_USERNAME` | Yes | — | Console login username |
| `OPENSHIFT_CONSOLE_PASSWORD` | Yes | — | Console login password |
| `OPENSHIFT_IDP_NAME` | No | `keycloak` | IDP button name on OAuth page |
| `AUTOPOC_SHEET_CREDENTIALS` | No | — | Path to Google SA credentials |
| `GOOGLE_DOCS_FOLDER_ID` | No | — | Google Drive folder for upload |

`OPENSHIFT_API_URL` and `OPENSHIFT_TOKEN` are NOT needed when running as a
pod. kubectl/oc use the mounted ServiceAccount token automatically.
`OPENSHIFT_CONSOLE_URL` is derived by `record-demo.sh` from the caller's
`oc` session and injected into the Job manifest.

---

## Fallback: Sequential Recording

If the side-by-side compositing produces unexpected results (e.g., mismatched
durations between the two context recordings), fall back to a **sequential**
recording using a single browser context with `record_video_dir`:

1. On the fresh recording page, use `page.set_content` with the credit PNG as a base64 data URL in a full-viewport image on white with `object-fit: contain`. Wait for image decode and hold for 7600 ms. Then record the OpenShift Console topology view (full viewport, ~15s).
2. Navigate the same page to the ttyd terminal.
3. Run the tests and record until completion.

This produces a single video with a natural page navigation transition. Mux the supplied credit audio onto this silent recording with
`ffmpeg -i raw.webm -i /opt/autopoc/src/autopoc/demo-credit.opus -map 0:v -map 1:a -c:v copy -c:a copy demo.webm`. Modify the generated script to use a single
browser context instead of two.

The LLM should note this option in the generated script as a commented-out
alternative path.
