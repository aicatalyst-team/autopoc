# State File Schema (`poc-state.yaml`)

The state file is a progressive YAML document that grows as pipeline phases complete. It serves as persistent memory across phases and enables coarse-grained resume.

## Location

```
$AUTOPOC_WORK_DIR/poc-state.yaml
```

Default: `/workspace/poc-state.yaml` (in pods) or `/tmp/autopoc/poc-state.yaml` (local).

## Schema

```yaml
# Core project identity
project:
  run_id: ""                  # Stable UUID hex generated once; retain on resume
  name: ""                    # Project name (from input)
  source_repo_url: ""         # Original GitHub URL
  started_at: ""              # ISO 8601 timestamp
  current_phase: ""           # Last completed or in-progress phase name

# Phase 1: Intake
intake:
  status: "pending"           # pending | in_progress | completed | failed
  local_clone_path: ""        # Absolute path to cloned repo
  repo_digest_path: ""        # Path to generated repo digest
  repo_summary: ""            # 2-3 sentences from the tested revision's README
  main_features: []           # 3-5 documented capabilities, separate from test results
  components:                 # Array of detected components
    - name: ""                # Component name
      language: ""            # Primary language (python, javascript, go, java, rust)
      build_system: ""        # Build tool (pip, npm, maven, cargo, go)
      entry_point: ""         # Main file or command
      port: null              # Network port (null if CLI/library)
      source_dir: "."         # Relative dir within repo
      existing_dockerfile: null  # Path to existing Dockerfile or null
      is_ml_workload: false   # Has ML/AI dependencies
  has_helm_chart: false
  has_kustomize: false
  has_compose: false
  existing_ci_cd: null        # github-actions | gitlab-ci | jenkins | null

# Phase 2: Evaluate (non-blocking)
evaluate:
  status: "pending"
  total_score: 0
  max_possible_score: 100
  relationship: ""            # direct | adjacent | ecosystem | distant
  strategy_areas: []          # e.g., ["model-inference", "agentic-ai"]
  capability_labels: []
  rationale: ""
  strengths: []
  risks: []
  evaluation_path: ""         # Path to rhoai-evaluation.md

# Phase 3: Fork
fork:
  status: "pending"
  fork_repo_url: ""           # URL of the fork
  fork_target: ""             # gitlab | github
  gitlab_repo_url: ""         # GitLab-specific URL (if applicable)

# Phase 4: PoC Plan
poc_plan:
  status: "pending"
  poc_type: ""                # model-serving | rag | web-app | llm-app | etc.
  poc_plan_path: ""           # Path to poc-plan.md
  poc_components: []          # Component names relevant for PoC
  scenarios:                  # Test scenarios
    - name: ""
      description: ""
      type: ""                # http | cli | exec
      endpoint: null          # HTTP endpoint path (for http type)
      input_data: null        # CLI command or HTTP body
      expected_behavior: ""
      timeout_seconds: 30
  infrastructure:
    needs_inference_server: false
    inference_server_type: null
    needs_vector_db: false
    vector_db_type: null
    needs_embedding_model: false
    embedding_model: null
    needs_gpu: false
    gpu_type: null
    needs_pvc: false
    pvc_size: null
    sidecar_containers: []
    extra_env_vars: {}
    resource_profile: "small"  # small | medium | large | gpu
    deployment_model: "deployment"  # deployment | job | cronjob
    listens_on_port: true
    long_running: true
    entrypoint_suggestion: null
    test_strategy: "http"      # http | cli | exec
    needs_llm_api: false
    llm_env_pattern: null      # openai | anthropic | langchain | custom | null

# Phase 5: Containerize
containerize:
  status: "pending"
  dockerfiles:                # One per component
    - component: ""           # Component name
      path: ""                # Path to Dockerfile.ubi
      base_image: ""          # UBI base image used

# Phase 6: Build
build:
  status: "pending"
  images:                     # Built container images
    - component: ""
      image: ""               # Full image reference (quay.io/org/name:tag)

# Phase 7: Deploy
deploy:
  status: "pending"
  manifests_dir: ""           # Path to kubernetes/ directory

# Phase 8: Apply
apply:
  status: "pending"
  namespace: ""               # K8s namespace (poc-<project_name>)
  deployed_resources: []      # e.g., ["deployment/api", "service/api"]
  routes: []                  # Service URLs
    # - name: ""
    #   url: ""

# Phase 9: PoC Execute
poc_execute:
  status: "pending"
  attempt_index_path: ""       # $WORK_DIR/attempt-index.json, all original executions/retries
  execution_id: ""             # Current test-script invocation
  capture_status: "pending"    # pending | in_progress | completed | incomplete
  test_exit_code: null         # Original test process code (124 = wrapper timeout)
  stdout_path: ""              # Private original structured stdout; not public evidence
  stderr_path: ""              # Private diagnostics; never merge into stdout
  test_script_path: ""        # Path to poc_test.py
  results:                    # Test results
    - scenario_name: ""
      status: ""              # pass | fail | error | skip
      output: ""
      error_message: null
      duration_seconds: 0

# Live feature demo (after Phase 9; independent of test verdict)
feature_demo:
  status: "pending"           # in_progress | failed | captured | published
  run_id: ""                  # Owner of the recording
  execution_id: ""            # Passing test invocation before the demo
  kind: ""                    # cli | ui
  title: ""
  chapters:                   # Storyboard use cases shown on camera, in order
    - id: ""
      title: ""
      capability: ""          # One of evaluate.capability_labels
      criterion: ""           # Active strategy evaluation criterion it supports
      value: ""               # What the use case brings to OpenShift or the business
  path: ""                    # Private local WebM; never a report URL
  timeline: ""                # Private card, chapter-bound step and command times
  capture_log: ""             # Private log for this attempt
  previous_attempts: []       # Failed capture records retained on explicit retry
  sha256: ""
  url: ""                     # Only after verified publication
  reviewed_sha256: ""         # Visually approved capture
  defer_publication: false    # Generator is waiting for the report before uploading
  final_cut:                  # Single selected deliverable
    path: ""
    sha256: ""
    voiced: false
    status: ""                # generated | published
    review: {}                # Final review receipt, including any feedback journal
  narrated:                   # Voice-over of the reviewed clip
    status: ""                # generated | failed | published
    reason: ""                # Why narration failed, e.g. cues too long
    cues: []                  # Reviewed timed cues used to generate this exact cut
    path: ""                  # Private local MP4
    sha256: ""
    url: ""                   # Only after verified publication

# Private advisory comprehension review of the final demo and canonical report
demo_review:
  status: ""                  # complete | incomplete
  path: ""                    # Private, content-addressed review.json
  verdict: ""                 # clear | needs edits | misleading, when complete
  reason: ""                  # Failure stage, when incomplete
  refinement: ""              # already clear | improved | no verified improvement
  feedback: ""                # Private edit decisions and requested footage, when present

# Phase 10: PoC Report
poc_report:
  status: "pending"
  report_path: ""             # Path to poc-report.md
  canonical_report_path: ""    # Staged pre-link copy outside Git checkout
  canonical_report_sha256: ""  # Hash before any generated executive links

# Evidence extension: independent of PoC phase cursor and test outcomes
evidence:
  status: "pending"            # pending | collected | incomplete | failed
  bundle_path: ""              # Local archive, not durable publication
  archive_sha256: ""
  eligible_for_render: false
  coverage_gaps: []

# Executive extension, reconciled independently on every resume
executive_summary:
  schema_version: 1
  status: "pending"            # pending | input_upload_pending | inputs_published | render_submitted | outputs_published | partial | complete | failed
  run_id: ""
  revision: ""
  input_sha256: ""
  input_id: ""                 # Reserved/verified Drive object identity
  recovery_id: ""
  recovery_sha256: ""
  git_inputs: {}               # Immutable sealed ZIP backup commit/path
  launch: {}                   # Namespace and credentials-Secret name, saved before dispatch
  job: {}                      # Deterministic name, UID and independent status
  artifacts: {}                # Per-artifact SHA-256, size, Drive ID and actual link
  report_links: "not_available" # pending | persisted | not_available

# Phase 11: Blog Post (conditional)
blog_post:
  status: "pending"           # pending | completed | skipped
  blog_path: ""
  seo_path: ""
  preview_path: ""

# Retry tracking
retries:
  build_retries: 0
  max_build_retries: 3
  deploy_retries: 0
  max_deploy_retries: 3
  container_fix_retries: 0
  max_container_fix_retries: 2
  experiment_tag_counter: 0

# Error history
errors: []
  # - phase: ""
  #   message: ""
  #   action: ""              # retry | fix-dockerfile | fix-manifest | fail
  #   timestamp: ""
```

## Update Rules

1. **Set status to "in_progress"** when starting a phase.
2. **Set status to "completed"** when a phase succeeds.
3. **Set status to "failed"** when a phase fails unrecoverably.
4. **Update `project.current_phase`** to the current phase name.
5. **Append errors** to the `errors` array (don't overwrite previous errors).
6. **Increment retry counters** before looping back to a previous phase.
7. **Reset inner retry counters** when entering the container fix outer loop:
   - When going back to Phase 5 from Phase 8 or 9: reset `build_retries` and `deploy_retries` to 0.

## Resume Logic

When resuming from a state file:
0. Reuse `project.run_id`; inspect independent evidence/extension status before
   advancing the phase cursor. If a canonical report and attempt index exist,
   collect any missing evidence bundle even if report/blog phases already
   completed. Do not rerun PoC tests to fill evidence gaps. A local bundle is
   not durable storage; presentation publication/reconciliation is a separate
   extension and must not be reported complete merely because collection passed.
1. Find the last phase with `status: "completed"`.
2. Start execution from the next phase.
3. If a phase has `status: "in_progress"`, re-run it from the beginning.
4. If a phase has `status: "failed"`, check if retries are available and route accordingly.
