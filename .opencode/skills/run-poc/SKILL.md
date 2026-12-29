---
name: run-poc
description: Run a full Proof-of-Concept pipeline for a GitHub repository on OpenShift AI. Clones the repo, analyzes it, forks to GitLab/GitHub, creates a PoC plan, containerizes with UBI images, builds and pushes to Quay, deploys to Kubernetes, runs validation tests, and generates a PoC report. Use this skill when asked to "run a PoC", "deploy a project to OpenShift", or given a GitHub URL to evaluate.
---

# run-poc

Automated Proof-of-Concept pipeline for deploying GitHub projects on OpenShift AI (Open Data Hub). Takes a repository URL and project name, then executes an 11-phase pipeline that ends with a validated deployment and comprehensive report.

## ⚠️ CRITICAL EXECUTION REQUIREMENTS

**THIS PIPELINE MUST RUN TO COMPLETION:**

1. **COMPLETE ALL 11 PHASES**: The pipeline has 11 sequential phases that must ALL be completed
2. **NO EARLY TERMINATION**: Do not stop, summarize, or describe "what would happen next" — execute every phase
3. **NO PHASE SKIPPING**: Each phase must be completed before proceeding to the next
4. **PROPER STATE TRACKING**: Update the poc-state.yaml file after each completed phase
5. **EXPLICIT FAILURE HANDLING**: If any phase fails, record the failure in state and exit with clear error message

**Acceptable completion states:**
- ✅ SUCCESS: All phases 1-11 completed with working deployment and generated report
- ❌ EXPLICIT FAILURE: Clear error at specific phase with failure reason recorded
- 🚫 UNACCEPTABLE: Stopping mid-pipeline to describe remaining phases

**THE RUN IS UNATTENDED.** Nobody can answer a question: ending your turn ends
the run. Never stop to ask for a decision. When a step is blocked by a missing
credential, permission or policy, record the blocker and its reason in state
and the report, skip only that step and what depends on it, and continue with
every remaining phase, including the blog.

## Before You Start

1. **Read the state file** if it exists: `$AUTOPOC_WORK_DIR/poc-state.yaml` (default work dir: `/workspace` in pods, `/tmp/autopoc` locally). If a state file exists with completed phases, resume from the last incomplete phase.
   If the canonical report and final standalone demo exist, run `autopoc-tools demo-review --state "$WORK_DIR/poc-state.yaml"` to recover their advisory review.
   First reconcile any independent executive checkpoint following
   `references/executive-summary.md`, even if report/blog already completed.

2. **Verify credentials** are available as environment variables:
   - LLM: `ANTHROPIC_API_KEY`, Vertex project and location, or the EnMaaS provider in `OPENCODE_CONFIG_CONTENT` with `AUTOPOC_ENMAAS_API_KEY`. Check only whether credentials are present.
   - Fork target: `GITLAB_URL` + `GITLAB_TOKEN` + `GITLAB_GROUP` (or `GITHUB_TOKEN` + `GITHUB_ORG`)
   - Registry: `QUAY_ORG` + `QUAY_TOKEN` + `QUAY_USERNAME`
   - Cluster: `OPENSHIFT_TOKEN` + `OPENSHIFT_API_URL` (optional if in-cluster)

3. **Set up the work directory**:
   ```bash
   WORK_DIR="${AUTOPOC_WORK_DIR:-/tmp/autopoc}"
   mkdir -p "$WORK_DIR/repos"
   ```

4. **Read the GitHub repository safety policy** before Phase 3:
   `references/github-repository.md`. It applies to every GitHub fork or fresh
   repository creation and defines the protected default branch plus the
   `autopoc` write branch.

## Pipeline Overview

```
Phase 1: Intake       -> Clone and analyze the repository          [MANDATORY]
Phase 2: Evaluate     -> Score RHOAI fitness                       [NON-BLOCKING]
Phase 3: Fork         -> Push to GitHub/GitLab                     [MANDATORY]
Phase 4: PoC Plan     -> Create plan with scenarios                [MANDATORY]
Phase 5: Containerize -> Write UBI-based Dockerfiles               [MANDATORY]
Phase 6: Build        -> Build + push images to Quay               [MANDATORY]
Phase 7: Deploy       -> Generate Kubernetes manifests             [MANDATORY]
Phase 8: Apply        -> kubectl apply + verify pods               [MANDATORY]
Phase 9: PoC Execute  -> Write and run test scripts                [MANDATORY]
After Phase 9: Live Feature Demo -> Record the major use cases after passing OpenShift tests [NON-BLOCKING]
Phase 10: PoC Report  -> Generate markdown report                  [NON-BLOCKING]
Phase 11: Blog Post   -> Generate developer blog (if tests pass)   [NON-BLOCKING]
```

### Phase Classification

**MANDATORY phases MUST succeed before continuing.** If a mandatory phase fails and retries are exhausted, **STOP the pipeline immediately.** Do NOT simulate, skip, or pretend the phase succeeded. Write the error to `poc-state.yaml` and exit.

**NON-BLOCKING phases** may fail without stopping the pipeline. If they fail, note the failure in state and continue to the next phase.

### Retry loops
- **Build retry**: Phase 6 fails -> back to Phase 5 (fix Dockerfile) -> Phase 6 again
- **Deploy retry**: Phase 8 fails with manifest issue -> back to Phase 7 (fix manifests) -> Phase 8
- **Container fix**: Phase 8 or 9 detects container issue -> back to Phase 5 (full rebuild cycle)

Read `references/retry-strategy.md` for the complete retry logic.

## State File

Maintain a progressive YAML state file at `$WORK_DIR/poc-state.yaml`. Read `references/state-schema.md` for the complete schema.

Before the first phase, generate `project.run_id` once using `uuid.uuid4().hex`
and persist it in state. On resume, reuse the saved identifier; never generate
another run ID or substitute the four-digit Job suffix. Validate IDs as 1–128
ASCII letters, digits, underscores or hyphens, beginning with a letter or digit.
Set `RUN_ID` from this saved value. Create a private staging directory outside
the source checkout:

```bash
STAGING_DIR="$WORK_DIR/evidence/$RUN_ID/staging"
mkdir -p "$STAGING_DIR"
chmod 700 "$STAGING_DIR"
```

Immediately copy generated evaluation, plan and report documents to this staging
area before any checkout/branch change. Publish only sanitized and validated
copies. All plan/test/report/blog writers use `artifact-publish`: it creates a
separate temporary Git repository from the current remote `autopoc-artifacts`
head (or an orphan branch when absent), appends immutable content revisions at
`runs/<run_id>/<kind>/<revision>/`, updates per-kind head pointers, and performs
ordinary pushes with bounded conflict retries. Never reset, stash, switch or
force-push the source checkout to publish artifacts. Save returned revision,
path and commit in state. Publication failures remain explicit and never erase
previous artifacts or change test outcomes.

During intake/planning, build, apply and execution, also retain useful original
analysis, test definitions, build/apply logs, selected deployment exports and
captured trace excerpts under this private staging area. Do this when the phase
produces them, before pod/checkout cleanup; never rerun a test or fetch a new
trace to illustrate a completed PoC. Keep original file SHA-256 and run/capture
identity in a private `supplemental-index.json`; see
`references/executive-summary.md` for the descriptor and publication boundary.
Use `capture: original`, `later_observation` or `synthetic` accurately. Record
deliberate excerpt line ranges, and distinguish declared setup from observed
resources. Do not stage Secret exports or credentials as presentation evidence.


**Update the state file after completing each phase.** This is critical for:
- Tracking retry counters
- Providing context to later phases
- Enabling coarse resume if the pipeline is interrupted

## Phase 1: Intake

**Purpose**: Clone the repository and analyze its structure, components, and technologies.

### Steps

1. Clone the repository:
   ```bash
   git clone "$REPO_URL" "$WORK_DIR/repos/$PROJECT_NAME"
   ```

2. **Explore the repository** to understand its structure. Look at:
   - File tree (use `ls` or `find` to see the layout)
   - README.md (read it for project description, setup instructions, usage)
   - Build files (requirements.txt, package.json, go.mod, pyproject.toml, pom.xml, Cargo.toml)
   - Entry points (main.py, app.py, server.py, index.js, main.go, Dockerfile CMD/ENTRYPOINT)
   - Existing Dockerfiles and docker-compose.yml
   - CI/CD config (.github/workflows/, .gitlab-ci.yml)
   - Helm charts (Chart.yaml) or Kustomize (kustomization.yaml)

3. **Identify components**. Follow the analysis instructions in `references/intake.md`. For each component, determine:
   - name, language, build_system, entry_point, port
   - is_ml_workload (check for torch, tensorflow, transformers, etc.)
   - source_dir, existing_dockerfile

4. **Validate component paths**: For each component, verify `source_dir` exists on disk:
   ```bash
   ls "$WORK_DIR/repos/$PROJECT_NAME/$SOURCE_DIR"
   ```
   If it doesn't exist, look for the correct directory and adjust.

5. Update `poc-state.yaml` with the intake results.

### Exit condition
At least one component identified. If zero components found, set error and stop.

---

## Phase 2: Evaluate

**Purpose**: Score the project's fitness as an OpenShift AI proof-of-concept.

**This phase is NON-BLOCKING.** If evaluation fails, continue the pipeline.

### Steps

1. Read the strategy configuration files directly:
   - Active strategy: `cat $AUTOPOC_DATA_DIR/strategy_config.yaml` to get the strategy name
   - Strategy profile: `cat $AUTOPOC_DATA_DIR/strategies/<strategy-name>.yaml` for scoring dimensions
   - Strategy baseline: `cat $AUTOPOC_DATA_DIR/strategy-baseline.yaml` for strategy areas, capability labels, core products

2. **Score the project** against the strategy dimensions. Read the strategy YAML and the repo digest/summary from Phase 1. Score each dimension (audience_value, strategic_alignment, strategy_fit, platform_leverage, demo_potential) on a 0-20 scale.

3. Write the evaluation to `$WORK_DIR/repos/$PROJECT_NAME/.autopoc/rhoai-evaluation.md`.

4. Update `poc-state.yaml` with evaluation results. Write the sanitized evaluation
   document immediately to `$STAGING_DIR/evaluation.md` outside the checkout.
   Once the fork remote exists, publish it through `artifact-publish --kind evaluation`
   with `--file "evaluation.md=$STAGING_DIR/evaluation.md"`, the saved run ID and
   repository path. Record publication separately from the evaluation outcome.

### Exit condition
Evaluation written (or skipped on failure). Pipeline continues regardless.

---

## Phase 3: Fork

**Purpose**: Push the repository to the configured forge (GitHub or GitLab).

**This phase is MANDATORY.** If the fork fails, STOP the pipeline.

### Steps

1. Check fork target and prepare for smart fork handling:
   ```bash
   echo "Fork target: ${AUTOPOC_FORK_TARGET:-github}"
   ```

2. **If `AUTOPOC_FORK_TARGET` is `github` (default):**

   **Step 2a: Check if repository already exists**
   ```bash
   # Check if repository already exists
   EXISTING_REPO=$(gh repo view "$GITHUB_ORG/$PROJECT_NAME" --json name,description 2>/dev/null || echo "")
   ```

   **Step 2b: Handle existing repository**
   ```bash
   # Recompute this in the same shell as the branch-protection and push logic.
   EXISTING_REPO=$(gh repo view "$GITHUB_ORG/$PROJECT_NAME" --json name,description 2>/dev/null || echo "")

   protect_github_default_branch() {
     GITHUB_OWNER="${GITHUB_ORG:-$(gh api user --jq '.login')}"
     GITHUB_REPO="$GITHUB_OWNER/$PROJECT_NAME"
     GITHUB_DEFAULT_BRANCH=$(gh api "/repos/$GITHUB_REPO" --jq '.default_branch')
     GITHUB_DEFAULT_BRANCH_PATH="${GITHUB_DEFAULT_BRANCH//\//%2F}"
     : "${AUTOPOC_REQUIRED_STATUS_CHECKS_JSON:?Set AUTOPOC_REQUIRED_STATUS_CHECKS_JSON to a non-empty JSON array of required check names}"
     if ! python -c 'import json, sys; checks = json.loads(sys.argv[1]); assert isinstance(checks, list) and checks and all(isinstance(check, str) and check for check in checks)' "$AUTOPOC_REQUIRED_STATUS_CHECKS_JSON"; then
       echo "ERROR: AUTOPOC_REQUIRED_STATUS_CHECKS_JSON must be a non-empty JSON array of check names"
       exit 1
     fi
     echo "Protecting GitHub default branch: $GITHUB_REPO:$GITHUB_DEFAULT_BRANCH"

     if ! gh api \
       --method PUT \
       -H "Accept: application/vnd.github+json" \
       -H "X-GitHub-Api-Version: 2022-11-28" \
       "/repos/$GITHUB_REPO/branches/$GITHUB_DEFAULT_BRANCH_PATH/protection" \
       --input - <<JSON
{
     "required_status_checks": {
       "strict": true,
       "contexts": $AUTOPOC_REQUIRED_STATUS_CHECKS_JSON
     },
     "enforce_admins": true,
     "required_pull_request_reviews": {
       "dismiss_stale_reviews": true,
       "require_code_owner_reviews": false,
       "required_approving_review_count": 1,
       "require_last_push_approval": true
     },
     "restrictions": null,
     "required_linear_history": false,
     "allow_force_pushes": false,
     "allow_deletions": false,
     "block_creations": false,
     "required_conversation_resolution": false
   }
   JSON
     then
       echo "ERROR: Could not protect $GITHUB_REPO:$GITHUB_DEFAULT_BRANCH"
       exit 1
     fi
   }

   if [ -n "$EXISTING_REPO" ]; then
     echo "Repository $GITHUB_ORG/$PROJECT_NAME already exists"

     # Check if it's an AutoPoC repository using topics
     REPO_TOPICS=$(gh api "/repos/$GITHUB_ORG/$PROJECT_NAME/topics" --jq '.names[]' 2>/dev/null || echo "")
     IS_AUTOPOC=$(echo "$REPO_TOPICS" | grep -q "autopoc" && echo "true" || echo "false")

     if [ "$IS_AUTOPOC" = "true" ]; then
       echo "Existing repository is AutoPoC-created. Force-syncing with source..."
       # Force sync the existing AutoPoC repository
       cd "$WORK_DIR/repos/$PROJECT_NAME"
       git remote add source "$REPO_URL" 2>/dev/null || git remote set-url source "$REPO_URL"
       git fetch source
       SOURCE_BRANCH=$(git ls-remote --symref source HEAD | awk '/^ref:/ {sub("refs/heads/", "", $2); print $2}')
       git reset --hard "source/${SOURCE_BRANCH:-main}"
       git remote rename origin upstream 2>/dev/null || true
       git remote add origin "https://${GITHUB_TOKEN}@github.com/${GITHUB_ORG}/${PROJECT_NAME}.git" \
         2>/dev/null || git remote set-url origin "https://${GITHUB_TOKEN}@github.com/${GITHUB_ORG}/${PROJECT_NAME}.git"
       # Protect the default branch before pushing any AutoPoC changes.
       protect_github_default_branch
       AUTOPOC_BRANCH="${AUTOPOC_BRANCH:-autopoc}"
       git checkout -B "$AUTOPOC_BRANCH"
       git push origin "$AUTOPOC_BRANCH" --force
       git push origin --tags --force
       echo "Force-sync completed"
     else
       echo "ERROR: Repository $GITHUB_ORG/$PROJECT_NAME exists but is not AutoPoC-created"
       echo "Cannot proceed without manual intervention"
       exit 1
     fi
   else
     # Create new fork
     echo "Creating new fork..."
     gh repo fork "$OWNER/$REPO" --org "$GITHUB_ORG" --clone=false

     # Set AutoPoC topics on the new fork
     AUTOPOC_TOPICS='["autopoc", "poc", "automated-deployment", "openshift"]'
     echo "Setting AutoPoC topics on $GITHUB_ORG/$PROJECT_NAME..."
     gh api "/repos/$GITHUB_ORG/$PROJECT_NAME/topics" --method PUT --raw-field names="$AUTOPOC_TOPICS" || echo "Warning: Failed to set topics"

     # Protect the default branch before pushing any AutoPoC changes.
     protect_github_default_branch

     # Configure remotes
     cd "$WORK_DIR/repos/$PROJECT_NAME"
     git remote rename origin upstream 2>/dev/null || true
     git remote add origin "https://${GITHUB_TOKEN}@github.com/${GITHUB_ORG}/${PROJECT_NAME}.git"
     AUTOPOC_BRANCH="${AUTOPOC_BRANCH:-autopoc}"
     git checkout -B "$AUTOPOC_BRANCH"
     git push origin "$AUTOPOC_BRANCH" --force
     git push origin --tags --force
     echo "New AutoPoC fork created and tagged"
   fi
   ```

3. **If `AUTOPOC_FORK_TARGET` is `gitlab`:**

   Create the project on GitLab via REST API:
   ```bash
   GROUP_ID=$(curl -s -H "PRIVATE-TOKEN: $GITLAB_TOKEN" \
     "$GITLAB_URL/api/v4/groups?search=$GITLAB_GROUP" | python3 -c "import sys,json; print(json.load(sys.stdin)[0]['id'])")

   curl -s -X POST -H "PRIVATE-TOKEN: $GITLAB_TOKEN" \
     "$GITLAB_URL/api/v4/projects" \
     -d "name=$PROJECT_NAME&namespace_id=$GROUP_ID&visibility=internal"

   cd "$WORK_DIR/repos/$PROJECT_NAME"
   git remote rename origin github 2>/dev/null || true
   git remote add origin "https://oauth2:${GITLAB_TOKEN}@${GITLAB_URL#https://}/${GITLAB_GROUP}/${PROJECT_NAME}.git" \
     2>/dev/null || git remote set-url origin "https://oauth2:${GITLAB_TOKEN}@${GITLAB_URL#https://}/${GITLAB_GROUP}/${PROJECT_NAME}.git"
   git push origin --all --force
   git push origin --tags --force
   ```

4. Update `poc-state.yaml` with fork URL, target, and `autopoc` write branch.

### Exit condition
Fork URL recorded in state.

---

## Phase 4: PoC Plan

**Purpose**: Create a PoC plan with test scenarios and infrastructure requirements.

### Steps

1. Read the repo digest, component list, and evaluation from state.

2. **Generate the PoC plan** following the detailed instructions in `references/poc-plan.md`. This includes:
   - Classifying the project type (model-serving, rag, web-app, llm-app, etc.)
   - Determining infrastructure requirements (GPU, PVC, sidecars, resource profile)
   - Determining deployment model (Deployment vs Job vs CronJob)
   - Detecting LLM API dependencies
   - Defining 2-5 test scenarios

3. Write `poc-plan.md` to the repo root.

4. Optionally run Vale linting:
   ```bash
   vale --output=JSON "$WORK_DIR/repos/$PROJECT_NAME/poc-plan.md" 2>/dev/null || true
   ```

5. Stage and publish the plan with the common append-only helper:
   ```bash
   cd "$WORK_DIR/repos/$PROJECT_NAME"
   cp "poc-plan.md" "$STAGING_DIR/poc-plan.md"
   python -m autopoc.cli_tools artifact-publish \
     --repo "$WORK_DIR/repos/$PROJECT_NAME" --run-id "$RUN_ID" --kind plan \
     --file "poc-plan.md=$STAGING_DIR/poc-plan.md"
   ```

6. Update `poc-state.yaml` with poc_type, scenarios, infrastructure, and
   poc_plan_path pointing at `$STAGING_DIR/poc-plan.md`.

### Exit condition
PoC plan written with at least one scenario defined.

---

## Phase 5: Containerize

**Purpose**: Create UBI-based Dockerfiles for each PoC component.

### Steps

1. **Clean up previous build failures** (if this is a retry):
   ```bash
   # Check if we're retrying (build_retries > 0 in state)
   BUILD_RETRIES=$(python3 -c "import yaml; state = yaml.safe_load(open('$WORK_DIR/poc-state.yaml')); print(state.get('retries', {}).get('build_retries', 0))" 2>/dev/null || echo "0")

   if [ "$BUILD_RETRIES" -gt 0 ]; then
     echo "Cleaning up previous build failure (retry #$BUILD_RETRIES)..."

     # Clean up based on build strategy
     BUILD_STRATEGY="${AUTOPOC_BUILD_STRATEGY:-podman}"
     if [ "$BUILD_STRATEGY" = "openshift" ]; then
       # Clean up OpenShift build resources
       BUILDS_NAMESPACE="${OPENSHIFT_NAMESPACE_PREFIX:-poc}-builds"
       echo "Cleaning OpenShift builds in namespace: $BUILDS_NAMESPACE"
       kubectl delete buildconfig,imagestream -l app="$PROJECT_NAME" -n "$BUILDS_NAMESPACE" --ignore-not-found=true
       kubectl delete pod -l openshift.io/build.name="$PROJECT_NAME" -n "$BUILDS_NAMESPACE" --ignore-not-found=true
     else
       # Clean up podman images (keep only most recent)
       echo "Cleaning local podman images for project: $PROJECT_NAME"
       IMAGES=$(podman images --filter "label=project=$PROJECT_NAME" --format "{{.ID}} {{.Created}} {{.Repository}}:{{.Tag}}" | sort -k2 -r)
       if [ -n "$IMAGES" ]; then
         echo "$IMAGES" | tail -n +2 | while read -r image_id created repo_tag; do
           echo "Removing old image: $repo_tag ($image_id)"
           podman rmi "$image_id" --force 2>/dev/null || true
         done
       fi
     fi

     # Clean up old build logs (keep only the most recent)
     if [ -d "$WORK_DIR/repos/$PROJECT_NAME" ]; then
       find "$WORK_DIR/repos/$PROJECT_NAME" -name "build-*.log" -type f | sort -V | head -n -1 | xargs rm -f 2>/dev/null || true
     fi

     echo "Build cleanup completed"
   fi
   ```

2. Read the PoC plan from state for infrastructure requirements and deployment model.

2. For each component that is part of the PoC (check `poc_plan.poc_components` if set, otherwise use all components):

   a. Read the component's existing Dockerfile (if any):
      ```bash
      cat "$WORK_DIR/repos/$PROJECT_NAME/$COMPONENT_DIR/Dockerfile" 2>/dev/null
      ```

   b. Read the component's dependency file (requirements.txt, package.json, etc.)

   c. **Generate `Dockerfile.ubi`** following the rules in `references/containerize.md` and `references/ubi-dockerfile-rules.md`. Key rules:
      - Use UBI base images (see mapping table in references)
      - Final USER must be 1001
      - Add `chgrp -R 0 /opt/app-root && chmod -R g=u /opt/app-root` before final USER
      - Use dnf for full UBI images, microdnf for ubi-minimal
      - No privileged ports (80 -> 8080, 443 -> 8443)
      - Use CPU-only ML package variants unless GPU is needed
      - Set correct CMD/ENTRYPOINT based on deployment_model

   d. Write the Dockerfile:
      ```bash
      # Write Dockerfile.ubi to the component's source directory
      ```

   e. Create `.dockerignore` if it doesn't exist.

3. If this is a **retry entry** (build error or container fix from state), read the error context and fix the Dockerfile accordingly.

4. Commit and push:
   ```bash
   cd "$WORK_DIR/repos/$PROJECT_NAME"
   if [ "${AUTOPOC_FORK_TARGET:-github}" = "github" ]; then
     AUTOPOC_BRANCH="${AUTOPOC_BRANCH:-autopoc}"
     git checkout "$AUTOPOC_BRANCH"
   fi
   git add -A
   git commit -m "Add UBI Dockerfiles for PoC"
   if [ "${AUTOPOC_FORK_TARGET:-github}" = "github" ]; then
     git push origin "$AUTOPOC_BRANCH" --force
   else
     git push origin HEAD --force
   fi
   ```

5. Update `poc-state.yaml` with Dockerfile paths.

### Exit condition
Every PoC component has a `Dockerfile.ubi` written and committed.

---

## Phase 6: Build

**Purpose**: Build container images and push to Quay registry.

### Build Strategy

Check the `BUILD_STRATEGY` environment variable to decide how to build:

- **`openshift`** (default in pods): Use `oc` to build on-cluster. The cluster does the build and pushes the image -- no local container runtime needed.
- **`podman`** (local/default if unset): Use `podman` to build locally, then push.

### Steps

1. (Optional) Quay repos are auto-created on push. If you want to pre-create:
   ```bash
   curl -s -X POST -H "Authorization: Bearer $QUAY_TOKEN" \
     "https://${QUAY_REGISTRY:-quay.io}/api/v1/repository" \
     -H "Content-Type: application/json" \
     -d '{"repository":"'"$PROJECT_NAME-$COMPONENT"'","namespace":"'"$QUAY_ORG"'","visibility":"public"}' \
     2>/dev/null || true
   ```

2. Determine the image tag:
   ```bash
   IMAGE_TAG="${QUAY_REGISTRY:-quay.io}/$QUAY_ORG/$PROJECT_NAME-$COMPONENT:latest"
   ```

3. **If `BUILD_STRATEGY` is `openshift`:**

   The builds namespace is derived from `OPENSHIFT_NAMESPACE_PREFIX` (defaults to `poc`):
   ```bash
   BUILDS_NS="${OPENSHIFT_NAMESPACE_PREFIX:-poc}-builds"
   ```

   a. Create the builds namespace and registry push secret:
      ```bash
      oc create namespace "$BUILDS_NS" --dry-run=client -o yaml | oc apply -f -

      oc create secret docker-registry autopoc-registry-push \
        --docker-server="${QUAY_REGISTRY:-quay.io}" \
        --docker-username="$QUAY_USERNAME" \
        --docker-password="$QUAY_TOKEN" \
        -n "$BUILDS_NS" --dry-run=client -o yaml | oc apply -f -
      ```

   b. Create a BuildConfig and start a binary build:
      ```bash
      # Create the BuildConfig (oc new-build creates it + an ImageStream)
      oc new-build --name="$PROJECT_NAME-$COMPONENT" \
        --binary --strategy=docker \
        --to-docker --to="$IMAGE_TAG" \
        --push-secret=autopoc-registry-push \
        -n "$BUILDS_NS" 2>&1 || true  # ignore "already exists" errors

      # Start binary build -- uploads local source, builds on cluster, pushes to registry
      oc start-build "$PROJECT_NAME-$COMPONENT" \
        --from-dir="$WORK_DIR/repos/$PROJECT_NAME/$COMPONENT_DIR" \
        --follow --wait \
        -n "$BUILDS_NS"
      ```

   c. Push is automatic -- the BuildConfig pushes to the registry as part of the build.

4. **If `BUILD_STRATEGY` is `podman` (or unset):**

   a. Log in to the registry:
      ```bash
      echo "$QUAY_TOKEN" | podman login "${QUAY_REGISTRY:-quay.io}" -u "$QUAY_USERNAME" --password-stdin
      ```

   b. Build the image:
      ```bash
      podman build -t "$IMAGE_TAG" -f Dockerfile.ubi "$WORK_DIR/repos/$PROJECT_NAME/$COMPONENT_DIR"
      ```

   c. Push the image:
      ```bash
      podman push "$IMAGE_TAG"
      ```

5. **On build failure:**
   - Read the error output
   - Check if it's a **permanent error** (authentication failure, network unreachable) -> FAIL
   - Check if retries are available (read `retries.build_retries` from state < `retries.max_build_retries`)
   - If retriable: increment `retries.build_retries`, record the error, go back to Phase 5
   - If retries exhausted: FAIL

6. Update `poc-state.yaml` with built images.

### Exit condition
All component images built and pushed successfully.

---

## Phase 7: Deploy

**Purpose**: Generate Kubernetes manifests for the deployment.

### Steps

1. **Clean up previous deployment failures** (if this is a retry):
   ```bash
   # Check if we're retrying (deploy_retries > 0 in state)
   DEPLOY_RETRIES=$(python3 -c "import yaml; state = yaml.safe_load(open('$WORK_DIR/poc-state.yaml')); print(state.get('retries', {}).get('deploy_retries', 0))" 2>/dev/null || echo "0")

   if [ "$DEPLOY_RETRIES" -gt 0 ]; then
     echo "Cleaning up previous deployment failure (retry #$DEPLOY_RETRIES)..."

     # Target namespace for the deployment
     DEPLOY_NAMESPACE="poc-$PROJECT_NAME"

     # Capture failure state before cleanup for debugging
     echo "Capturing failure state before cleanup..."
     kubectl get pods,deployments,services,configmaps,secrets -n "$DEPLOY_NAMESPACE" -o wide > "$WORK_DIR/failure-state-$DEPLOY_RETRIES.log" 2>/dev/null || true
     kubectl get events -n "$DEPLOY_NAMESPACE" --sort-by='.lastTimestamp' > "$WORK_DIR/failure-events-$DEPLOY_RETRIES.log" 2>/dev/null || true

     # Get pod logs before cleanup (for debugging)
     kubectl get pods -n "$DEPLOY_NAMESPACE" --no-headers 2>/dev/null | while read -r pod_name ready status restarts age; do
       if [ -n "$pod_name" ] && [ "$pod_name" != "No" ]; then
         echo "Capturing logs for pod: $pod_name"
         kubectl logs "$pod_name" -n "$DEPLOY_NAMESPACE" --all-containers=true > "$WORK_DIR/pod-logs-$pod_name-$DEPLOY_RETRIES.log" 2>/dev/null || true
       fi
     done

     # Clean up all deployment resources except namespace
     echo "Cleaning up deployment resources in namespace: $DEPLOY_NAMESPACE"
     kubectl delete deployments,services,configmaps,secrets,jobs,pods --all -n "$DEPLOY_NAMESPACE" --ignore-not-found=true --timeout=60s

     # Wait for cleanup to complete
     echo "Waiting for resource cleanup to complete..."
     sleep 10

     # Verify namespace is clean
     REMAINING_RESOURCES=$(kubectl get all -n "$DEPLOY_NAMESPACE" --no-headers 2>/dev/null | wc -l)
     if [ "$REMAINING_RESOURCES" -gt 0 ]; then
       echo "Warning: $REMAINING_RESOURCES resources still remain in namespace"
       kubectl get all -n "$DEPLOY_NAMESPACE"
     else
       echo "Namespace successfully cleaned"
     fi

     echo "Deployment cleanup completed. Failure state preserved in $WORK_DIR/failure-*.log files"
   fi
   ```

2. Read built images, PoC plan infrastructure, and scenarios from state.

2. **Generate Kubernetes manifests** following `references/deploy.md`. Create files in `$WORK_DIR/repos/$PROJECT_NAME/kubernetes/`:
   - `namespace.yaml` (always first)
   - For each component based on deployment_model:
     - `deployment` + `listens_on_port`: Deployment + Service
     - `deployment` + no port: Deployment only (no Service)
     - `job`: One Job per test scenario
   - `secret.yaml` for sensitive env vars (API keys, tokens)
   - `pvc.yaml` if persistent storage needed

3. Handle **LLM proxy** if `infrastructure.needs_llm_api` is true:
   ```bash
   python -m autopoc.cli_tools llm-proxy '{"OPENAI_API_KEY": "required", "OPENAI_BASE_URL": ""}'
   ```
   Use the resolved env vars in the manifests.

4. Commit and push manifests:
   ```bash
   cd "$WORK_DIR/repos/$PROJECT_NAME"
   if [ "${AUTOPOC_FORK_TARGET:-github}" = "github" ]; then
     AUTOPOC_BRANCH="${AUTOPOC_BRANCH:-autopoc}"
     git checkout "$AUTOPOC_BRANCH"
   fi
   git add kubernetes/
   git commit -m "Add Kubernetes manifests"
   if [ "${AUTOPOC_FORK_TARGET:-github}" = "github" ]; then
     git push origin "$AUTOPOC_BRANCH" --force
   else
     git push origin HEAD --force
   fi
   ```

5. If this is a **retry entry** (apply error from state), read the previous error and fix the manifests accordingly.

6. Update `poc-state.yaml` with manifests directory path.

### Exit condition
All manifest files written and committed.

---

## Phase 8: Apply

**Purpose**: Apply manifests to the Kubernetes cluster and verify deployment.

### Steps

1. Create the namespace:
   ```bash
   kubectl create namespace "poc-$PROJECT_NAME" --dry-run=client -o yaml | kubectl apply -f -
   ```

2. Apply manifests in order:
   ```bash
   # Namespace first
   kubectl apply -f "$WORK_DIR/repos/$PROJECT_NAME/kubernetes/namespace.yaml"
   # Then PVCs, secrets, deployments, services
   kubectl apply -f "$WORK_DIR/repos/$PROJECT_NAME/kubernetes/" -n "poc-$PROJECT_NAME"
   ```

3. Wait for rollout:
   ```bash
   # For Deployments
   kubectl rollout status deployment/$COMPONENT -n "poc-$PROJECT_NAME" --timeout=300s
   # For Jobs
   kubectl wait --for=condition=complete job/$JOB_NAME -n "poc-$PROJECT_NAME" --timeout=120s
   ```

4. Verify pods are healthy:
   ```bash
   kubectl get pods -n "poc-$PROJECT_NAME"
   ```
   Wait 15 seconds, then check again for CrashLoopBackOff, ImagePullBackOff, etc.

5. Get service URLs:
   ```bash
   kubectl get svc -n "poc-$PROJECT_NAME" -o json
   ```

6. **On failure:** Classify the error per `references/error-triage.md`:
   - RBAC forbidden -> fix-manifest (back to Phase 7)
   - Namespace not found -> fix-manifest (back to Phase 7)
   - CrashLoopBackOff -> fix-dockerfile (back to Phase 5)
   - ImagePullBackOff -> fix-dockerfile (back to Phase 5)
   - Command not found in logs -> fix-dockerfile (back to Phase 5)
   - Other -> analyze logs, classify, route accordingly

   Check retry counters per `references/retry-strategy.md`.

7. Update `poc-state.yaml` with deployed resources, routes, and any errors.

### Exit condition
All pods healthy and service URLs recorded.

---

## Phase 9: PoC Execute

**Purpose**: Generate and run test scripts to validate the deployment.

### Steps

1. Read scenarios and routes from state.

2. **Write a Python test script** (`poc_test.py`) following `references/poc-execute.md`:
   - Use Python stdlib plus the installed `autopoc.capture.AttemptRecorder` helper
   - Implement each scenario from the PoC plan
   - Record each real HTTP/CLI/exec attempt before retrying (services may take time to start)
   - Output structured JSON results to stdout

3. Execute the test script:
   ```bash
   cd "$WORK_DIR/repos/$PROJECT_NAME"
   python -m autopoc.cli_tools capture-execution \
     --state "$WORK_DIR/poc-state.yaml" \
     --script "$WORK_DIR/repos/$PROJECT_NAME/poc_test.py" \
     --service-url "$SERVICE_URL"
   ```

4. Read the wrapper's JSON and `poc_execute` state even if it exits nonzero.
   It preserves private stdout/stderr separately and records the original test
   exit code, invocation identity and every structured retry in
   `$WORK_DIR/attempt-index.json`. Missing/inconsistent stdout or interrupted
   scenarios stay incomplete. Never reconstruct missing attempts from a final
   pass; keep earlier executions when routing to fixes or retrying.

5. If tests fail, debug with kubectl:
   ```bash
   kubectl get pods -n "poc-$PROJECT_NAME"
   kubectl logs deployment/$COMPONENT -n "poc-$PROJECT_NAME" --tail=50
   ```

6. **Detect container-level issues** in test failures:
   - "command not found" -> container fix (back to Phase 5)
   - "ModuleNotFoundError" -> container fix (back to Phase 5)
   - "CrashLoopBackOff" -> container fix (back to Phase 5)
   - "exec format error" -> container fix (back to Phase 5)
   Check `retries.container_fix_retries` < `retries.max_container_fix_retries`.

7. Stage and publish test artifacts with the common append-only helper:
   ```bash
   cd "$WORK_DIR/repos/$PROJECT_NAME"
   cp "poc_test.py" "$STAGING_DIR/poc_test.py"
   python -m autopoc.cli_tools artifact-publish \
     --repo "$WORK_DIR/repos/$PROJECT_NAME" --run-id "$RUN_ID" --kind tests \
     --file "poc_test.py=$STAGING_DIR/poc_test.py"
   ```

8. Retain the wrapper's results and capture metadata in `poc-state.yaml`.
   Finalize capture before retry/stop handling so failures remain in history.

### Exit condition
Test results recorded in state (pass or fail).

---

## After Phase 9: Live Feature Demo

Once the original tests pass on OpenShift, and while the tested deployment is
still available, execute `references/feature-demo.md` in this worker. Write a
storyboard with a Slidev introduction covering the project's purpose, main
features and reason for this PoC. Include a TopoLoop deployment diagram
based on the actual workload. Follow it with the evaluated use cases. Use the
feature scenario and the recorder to exercise either the project's CLI or its
UI. After review, publish the clip and its narrated version.
Wait for the bounded recording, narration and publication results before
continuing. On resume, check the current execution's demo state before
recording again. Failed deployments, failed tests, incomplete test capture and
skipped scenarios are ineligible. Capture and publication have their own
status and do not change the original test verdict. Leave the deployment
available until the report containing the demo outcome is published.

---

## Phase 10: PoC Report

**Purpose**: Generate a comprehensive markdown report summarizing the entire pipeline run.

### Steps

1. Read all state data (all phases).

2. **Generate the report** following `references/poc-report.md`. Include:
   - Executive summary
   - Project analysis with component table
   - PoC objectives
   - Pipeline execution summary (each phase)
   - Test results table
   - Infrastructure deployed
   - Recommendations
   - ODH/OpenShift AI considerations
   - Appendix with links to artifacts

3. Write `poc-report.md` to the repo root.

4. **Add Mermaid diagrams** to the report. For sections that describe architectures, flows, or deployment topologies, add inline mermaid code blocks. Typical diagrams for a PoC report:

   - **Pipeline flow**: The phases that executed and their results
   - **Deployment topology**: Namespace, pods, services, PVCs, and how they connect
   - **Component architecture**: How the project's components interact (if multi-component)

   Use the Red Hat brand theme:
   ````markdown
   ```mermaid
   %%{init: {'theme': 'base', 'themeVariables': {'primaryColor': '#EE0000', 'primaryTextColor': '#fff', 'primaryBorderColor': '#A30000', 'lineColor': '#6A6E73', 'secondaryColor': '#F0F0F0', 'tertiaryColor': '#0066CC'}}}%%
   graph LR
       A[Phase 1: Intake] --> B[Phase 3: Fork]
       B --> C[Phase 5: Containerize]
       C --> D[Phase 6: Build]
       D --> E[Phase 8: Apply]
       E --> F[Phase 9: Test]
   ```
   ````

   Choose the right diagram type for the content:
   - `graph TD` or `graph LR` for architecture and flow diagrams
   - `sequenceDiagram` for request/response or interaction flows
   - `flowchart` for pipelines with decision points
   - `classDiagram` for component relationships

5. Run Vale linting (optional):
   ```bash
   vale --output=JSON "$WORK_DIR/repos/$PROJECT_NAME/poc-report.md" 2>/dev/null || true
   ```

6. Stage the report outside the checkout. Run `feature-demo-link` to return its findings to the generator, independently review the revised cut and link the one selected video. Allow time for local transcription and the editing passes. Then publish the canonical snapshot.
   ```bash
   cd "$WORK_DIR/repos/$PROJECT_NAME"
   cp "poc-report.md" "$STAGING_DIR/poc-report.md"
   python -m autopoc.cli_tools feature-demo-link \
     --state "$WORK_DIR/poc-state.yaml" --report "$STAGING_DIR/poc-report.md"
   python -m autopoc.cli_tools artifact-publish \
     --repo "$WORK_DIR/repos/$PROJECT_NAME" --run-id "$RUN_ID" --kind report --state "$WORK_DIR/poc-state.yaml" \
     --file "poc-report.md=$STAGING_DIR/poc-report.md"
   ```

7. Update `poc-state.yaml` with `report_path` pointing at the staged copy,
   `canonical_report_path`, and `canonical_report_sha256` (SHA-256 of its bytes).
   Save the returned artifact revision and commit. Never mutate this canonical
   pre-link report when adding executive links. Derive a new report file from it,
   replacing only a delimited generated-links block; publish that new file as a
   report revision with `--head report --head executive` to update both pointers
   atomically. The blog writer preserves all report revisions.

   Read the `demo_review` receipt returned by report publication. Publication
   invokes the same reviewer for CLI and UI recordings from the current run.
   Retry an incomplete review on resume when its inputs become available.
   Reconciliation reviews the final cut if the executive renderer produces one.

8. Collect and verify the original run evidence without rerunning tests:
   ```bash
   python -m autopoc.cli_tools evidence-create \
     --state "$WORK_DIR/poc-state.yaml" \
     --attempt-index "$WORK_DIR/attempt-index.json" \
     --output-dir "$WORK_DIR/evidence-bundles"
   ```
   Save returned bundle path, archive SHA-256, eligibility and gaps in the
   independent `evidence` block. Record sanitized collection errors there and
   continue to the optional blog without changing test outcomes. A missing or
   empty report is ineligible; an incomplete validation remains incomplete in
   the summary. Collection is local, not durable publication. On startup/resume,
   retry missing collection from staged inputs even after report/blog completion.
   Full executive rendering/publication uses the separate extension checkpoint;
   never claim a presentation or video exists from an evidence bundle alone.

9. **Generate the executive presentation and silent video** following
   `references/executive-summary.md` when a renderer digest and durable storage
   are configured. Generate/review four-topic narrative with the existing model,
   seal verified inputs, dispatch the separate renderer Job and reconcile real
   artifact links. This extension runs for usable failure reports too; blog
   eligibility and Google Docs success do not gate it. Record skipped/blocked,
   failed, partial or complete status independently and continue to phase 11.

### Exit condition
Report written and committed.

---

 ## Phase 11: Blog Post (Conditional)

 **Purpose**: Generate a developer blog post about the PoC deployment.

 **Only execute this phase if a majority of test scenarios passed.**

 ### Steps

 1. Count pass/fail from `poc_execute.results` in state.
 2. If majority passed: invoke the `blog-create` skill with the PoC context.
 3. The blog-create skill handles the content generation (draft, review loop, finalize).
 4. **Run Vale linting on final blog post:**
    ```bash
    vale --output=JSON "$WORK_DIR/repos/$PROJECT_NAME/.autopoc/blog/final.md" 2>/dev/null || true
    ```
    Do not `cd` into the workspace first. Vale finds `.vale.ini` by walking up
    from the working directory, and `$WORK_DIR` is the run PVC, which never
    reaches the image's `/opt/autopoc`. That is what produced the E100
    "missing .vale.ini" in the 9 November OpenShell run while plan and report
    linting, which pass absolute paths from the image working directory,
    both succeeded.
 5. **MANDATORY — Upload to Google Docs (if GOOGLE_DOCS_FOLDER_ID is set):**
    Do NOT skip this step. After committing the blog to the artifacts branch,
    run the upload command before moving on to sheet write-back or the next PoC.
    ```bash
    python -m autopoc.cli_tools google-docs-upload \
      "$WORK_DIR/repos/$PROJECT_NAME/.autopoc/blog/final.md" \
      --project-name "$PROJECT_NAME"
    ```
    If `GOOGLE_DOCS_FOLDER_ID` is not set, log a warning and continue.

 ### Exit condition
 Blog post written, linted, and uploaded to Google Docs (or upload skipped only if `GOOGLE_DOCS_FOLDER_ID` is not set). Phase is skipped entirely only if tests didn't pass.

---

## Error Handling

**CRITICAL: Never simulate, fake, or pretend a failed phase succeeded.**

If a MANDATORY phase fails:
1. Record the error in `poc-state.yaml` (errors array + phase status = "failed")
2. **STOP the pipeline immediately.** Do not proceed to the next phase.
3. Report what failed and why in your final output.

If a NON-BLOCKING phase fails (Evaluate, PoC Report, Blog Post):
1. Record the failure in state
2. Continue to the next phase

### Phase classification reminder

| Phase | Classification |
|-------|---------------|
| 1. Intake | MANDATORY |
| 2. Evaluate | NON-BLOCKING |
| 3. Fork | MANDATORY |
| 4. PoC Plan | MANDATORY |
| 5. Containerize | MANDATORY |
| 6. Build | MANDATORY |
| 7. Deploy | MANDATORY |
| 8. Apply | MANDATORY |
| 9. PoC Execute | MANDATORY |
| 10. PoC Report | NON-BLOCKING |
| 11. Blog Post | NON-BLOCKING |

### General rules

- Always check exit codes after bash commands.
- Capture stderr alongside stdout for debugging: `command 2>&1`
- For kubectl commands, always specify the namespace explicitly.
- If a command times out, record the timeout in the error and decide whether to retry.

## Important Reminders

- **Update poc-state.yaml after every phase.** This is your persistent memory.
- **Always use absolute paths** for file operations and kubectl commands.
- **Never leave USER root** as the final Dockerfile directive.
- **Check retry counters before looping back** to a previous phase.
- **Git operations**: always push with `--force` to handle retry scenarios where commits are rewritten.
- **Never hallucinate success.** If a build fails, it failed. If an image doesn't exist, don't deploy it. If a pod is crashing, don't pretend tests passed.
