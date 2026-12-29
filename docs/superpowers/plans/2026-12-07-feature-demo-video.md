# Feature Demo Video Implementation Plan

**Goal** — Record one verified feature workflow after successful OpenShift tests and publish its link before teardown.

**Architecture** — The OpenCode worker authors the scenario and owns the deployment lifecycle. A bounded recorder runs the scenario while the workload is live and writes an independent result. The report publishes that result, and the existing offline renderer can append the reviewed clip to the slide video from sealed inputs.

**Tech stack** — OpenCode, Python, Playwright Chromium, FFmpeg and the existing private Drive publisher.

- [x] Test the successful OpenShift gate, incomplete and failed tests, stale execution references, and report link generation.
- [x] Test optional render input compatibility, clip integrity and append behavior for slide output with audio and subtitles.
- [x] Implement capture and publication commands, wire the post-test phase and document the OpenShell workflow.
- [x] Run Python and renderer suites, verify actual local CLI and UI captures, and update both trackers.
