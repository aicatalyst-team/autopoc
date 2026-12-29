---
name: demo-review
description: Review how well a finished demo communicates the corresponding AutoPoC report to an OpenShift AI stakeholder. Run automatically after both artifacts are available, or on demand for a private edited cut.
---

# Review a demo

Run the feedback loop automatically for every new demo, including local rerenders. The worker and recorder do this during finalization. When generating a local cut outside the worker, render to private scratch and make this the final step of the same job:

```bash
autopoc-tools demo-export --source "$DRAFT" --output "$FINAL_DEMO" --report "$REPORT"
```

Use the report from this execution. Deliver only the returned video and read its `demo_review` receipt. Report unresolved capture needs and any incomplete stage. Never substitute a previous cut's verdict.

For a read-only assessment of an existing video, use:

```bash
autopoc-tools demo-review --report "$REPORT" --video "$FINAL_DEMO" --output-dir "$PRIVATE_REVIEW_DIR"
```

Report publication, final renderer reconciliation and standalone recorder completion invoke this reviewer. For recovery use `autopoc-tools demo-review --state "$WORK_DIR/poc-state.yaml"`. Allow up to 30 minutes for local CPU transcription and vision calls when invoking the Bash tool. Read the JSON receipt. The adjacent `review.md` is for the editor. A complete review gives a verdict, first-person viewer account, timestamps, report headings and suggested edits. An incomplete review lists the failed stage. Retry after the missing input, model or tool becomes available. A completed review is reused for the same inputs, model and reviewer version.

The worker image includes FFmpeg and English whisper.cpp. A local installation can set `AUTOPOC_WHISPER_CLI` and `AUTOPOC_WHISPER_MODEL` to its executable and compatible English GGML weights. Vision uses the local OpenAI-compatible Service from the worker configuration (`LLM_BASE_URL`, `LLM_MODEL`, optional `LLM_API_KEY`). Override with `AUTOPOC_REVIEW_BASE_URL` and `AUTOPOC_REVIEW_MODEL` for a local model or loopback port-forward. The endpoint must accept images and structured JSON responses. Red Hat EnMaaS is an opt-in alternative. Set `AUTOPOC_REVIEW_PROVIDER=enmaas` and supply `AUTOPOC_ENMAAS_API_KEY` through the job secret or local process environment. This sends the sampled frames, transcript, and report to the fixed enterprise gateway at `https://api.enmaas.devshift.net`. The default enterprise model is `claude-opus-5-5`. The audio file stays local. [Red Hat EnMaaS service documentation](https://source.redhat.com/departments/products_and_global_engineering/workload_management/enmaas)

For an editable local MP4 or WebM, run the generator with the same inputs using `autopoc-tools demo-refine --report "$REPORT" --video "$FINAL_DEMO" --output-dir "$PRIVATE_REVIEW_DIR"`. It feeds each review back to the editor and independently checks up to two candidate cuts. An accepted revision replaces the supplied video. The receipt points to the final review and, when editing was attempted, a private feedback journal containing the applied plan, outstanding shots and each selection decision. The pipeline and standalone recorder use this path before upload. Use `demo-review` for a read-only assessment of published media.

The viewing pass receives frame samples and speech recognized from the soundtrack. It has no tools or access to the report.

If the reviewer missed a brief result, check the recording between its
sample times before adding a correction or requesting a fresh capture.
If a finding needs a new action or visible result, carry the private shot
list into the next requested run through the live feature demo instructions.
A report card can clarify scope. It cannot supply missing live evidence.

Keep both review files and private media outside the fork. Surface editing feedback to the operator. Publication, test outcomes and teardown proceed independently.
