# 16. Record live feature demos after OpenShift tests

## Status

Accepted for implementation. OpenShift rollout awaits updated worker and renderer images.

## Context

Executive videos render reviewed reports and test evidence after the workload has finished. A project feature can be demonstrated only while the tested deployment is available. The standalone recorder currently shows topology and sanity checks.

## Decision

After all recorded tests pass on OpenShift, the PoC worker authors and runs one bounded CLI or UI scenario. The worker verifies the feature outcome and the recording, then publishes the reviewed clip to the configured artifact folder. The canonical report includes the durable link before teardown. Capture and publication have their own outcomes and leave the original test verdict intact.

The video presents the project's major use cases and benefits to product managers, CTO office stakeholders and business unit managers; it is not a test report. The worker writes a storyboard of up to six use cases from AutoPoC's evaluation. Each chapter uses one of the evaluation's capability labels and names the active strategy criterion it supports, and capture rejects anything else. The opening card shows the evaluation's strategy fit. The recorder writes verified step labels and timing to a private timeline for narration. The demo shows the live workflow without step overlays or a subtitle track. Recordings can run up to five minutes, so sealed render inputs allow 64 MiB. With reviewed narration, dispatch reuses the verified worker MP4 and its Drive ID when the run, capture, cues and destination match. Otherwise the renderer produces the standalone cut as an optional `demo` output; checkpoints allocate that slot only for such inputs, so other renders still complete with five outputs. Reconcile links the narrated cut in the report's executive links and live recording section.

The optional executive renderer receives the exact reviewed clip in its hashed input archive. It appends the clip after the slides and retains the original slide narration and captions. Input archives without a clip keep the existing render path. An append failure preserves the slide video and records that the clip was omitted.

## Alternatives considered

- Record with the executive renderer. This would give the offline renderer access to the live workload and make its timing depend on cluster teardown.
- Record only with the standalone topology recorder. This would require rediscovering the run and coordinating publication separately from the canonical report.

## Consequences

The PoC worker image includes Chromium and video validation tools. Review the footage before publishing it or sealing it into a presentation package. The capture timeout limits how long teardown waits. Configure the artifact folder for a durable link. Deploy a compatible renderer digest to use the optional clip in executive output.
