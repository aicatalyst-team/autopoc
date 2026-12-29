# 17. Review stakeholder comprehension from the final demo

## Status

Accepted.

## Context

The existing recorder checks the original capture before publication. A later edit can omit setup, obscure a terminal result or change the conclusion. Editors need to know what a stakeholder can learn from the delivered cut.

## Decision

Extract frames and speech locally. Run inference locally or on-cluster by default. An operator may select Red Hat EnMaaS to send review inputs to the enterprise Claude endpoint. Use FFmpeg samples and offline whisper.cpp transcription of its soundtrack. Give the vision model an isolated viewing pass, save the account, then compare it with the canonical report in a fresh request. Save both perspectives and timestamped edits in private, content-addressed artifacts. The reviewer runs on demand and when both pipeline outputs arrive.

For mutable generator outputs, give the verdict, observations and timestamped findings to the video generator. It can extend a captured frame, add a card quoting report evidence, or replace a misleading passage. When the source has audio and the worker speech assets are available, it voices new cards locally. Record requests for missing footage. Independently review each candidate and accept an improvement only when it corrects a finding without new material regressions. Stop after two passes. Atomically replace the draft at its existing filename, discard temporary renders, and publish the selected cut once. Historical publications remain bound to their recorded bytes.

## Alternatives

Providing the report or authored narration to the initial viewer would let the reviewer infer explanations absent from the video. A cloud video service would move private evidence beyond the selected processing boundary.

## Consequences

The worker ships an English speech model and needs a configured vision endpoint. Media sampling can miss short events. The verdict estimates stakeholder comprehension and is advisory.
