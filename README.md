# AutoPoC

[![CI](https://github.com/aicatalyst-team/autopoc/actions/workflows/ci.yml/badge.svg)](https://github.com/aicatalyst-team/autopoc/actions/workflows/ci.yml)

**Automated proof-of-concept deployments on OpenShift AI / Open Data Hub.**

Given a GitHub repo URL, AutoPoC analyzes the project, generates a PoC plan, containerizes it with UBI-based images, deploys to Kubernetes, runs test scenarios, and produces a report -- all without human intervention.

Built as an [OpenCode](https://opencode.ai) agent with specialized skills and powered by [Claude](https://www.anthropic.com/claude).

## How It Works

```bash
scripts/run-autopoc.sh myproject https://github.com/org/repo
```

AutoPoC runs as an OpenCode agent following a 11-phase skill-driven pipeline:

```
intake --> evaluate --> fork --> poc_plan --> containerize --> build --> deploy --> apply --> poc_execute --> poc_report --> blog
```

| Phase | What it does |
|-------|-------------|
| **Intake** | Clones repo, builds structural digest, identifies components |
| **Evaluate** | Scores project fitness for OpenShift AI using strategic evaluation |
| **Fork** | Forks to GitHub or GitLab for tracking |
| **PoC Plan** | Classifies project type, defines infrastructure needs and test scenarios |
| **Containerize** | Generates UBI-based Dockerfiles with proper build context |
| **Build** | Builds with Podman, pushes to Quay registry |
| **Deploy** | Generates Kubernetes manifests (Deployment, Service, Route) |
| **Apply** | Applies manifests, verifies pods, extracts accessible routes |
| **PoC Execute** | Runs test scenarios against the deployed application |
| **PoC Report** | Generates comprehensive markdown report with results |
| **Blog** | Creates a developer blog post about the PoC (optional) |

The agent uses progressive state tracking in YAML files and includes retry logic for build and deployment failures.

## Quickstart

### Prerequisites

- Access to a Kubernetes/OpenShift cluster for deployment
- [OpenCode](https://opencode.ai) installed and configured
- Container registry access (Quay.io recommended)
- GitHub/GitLab access for forking repositories
- Google Cloud Vertex AI or Anthropic API access for LLM

### Install

```bash
git clone https://github.com/aicatalyst-team/autopoc.git
cd autopoc
# Python tools are installed as part of the container image
```

### Configure

Set up the necessary environment variables for the deployment:

```bash
# Copy and edit the K8s secret template
cp deploy/secrets.yaml.example deploy/secrets.yaml
# Edit deploy/secrets.yaml with your credentials
```

Required configuration:
- **LLM**: Anthropic, Vertex AI or Red Hat EnMaaS
- **Registry**: `QUAY_ORG`, `QUAY_TOKEN` for Quay.io
- **Forking**: `GITLAB_URL`, `GITLAB_TOKEN`, `GITLAB_GROUP` or GitHub credentials
- **Cluster**: OpenShift cluster access for deployments

### Use Red Hat EnMaaS on OpenShift

In the target project, set `AUTOPOC_ENMAAS_API_KEY`, `AUTOPOC_REVIEW_PROVIDER=enmaas` and `AUTOPOC_REVIEW_MODEL=claude-opus-5-5` in the `autopoc-credentials` Secret. Create the optional OpenCode provider configuration for the worker and recorder.

```bash
oc create configmap autopoc-enmaas --from-file=opencode.json=deploy/overlays/example/enmaas.json
```

The example selects Claude Opus 5.5 for OpenCode. The reviewer uses the model in the Secret. The API key stays in the Secret and the provider configuration references it by environment variable.

### Run

```bash
# Single project PoC
scripts/run-autopoc.sh myproject https://github.com/org/repo

# Process candidates from Google Sheet
scripts/run-sheet.sh sheet-id-here path/to/service-account.json

# Check status of running PoC
kubectl get pods -l app=autopoc
kubectl logs -f pod/autopoc-myproject-xxxxx
```

## Live use-case recording

After a passing OpenShift test run, AutoPoC records a video of up to five
minutes presenting the project's major use cases through its CLI or browser
UI, for product managers, CTO office stakeholders and business unit managers.
The use cases, capabilities and benefits come from AutoPoC's evaluation of the
project. On-screen cards frame the problem, each use case's benefit and the
strategy fit. Each chapter requires a completed step before the recorder marks
it as demonstrated. After review, the worker can add timed narration and link the
standalone video in the PoC report. New demo recordings have no step overlays
or subtitle track. The executive renderer can append the published demo after the
captioned slides and reuse its Drive link.

Use a vision-capable worker model and the configured private artifact folder
for unattended review and publication. See the [recorder workflow and OpenShell
example](.opencode/skills/run-poc/references/feature-demo.md).

### Review a finished demo

AutoPoC compares each generated CLI or UI demo with its run’s PoC report before uploading the video. The generator receives the verdict and timestamped findings, makes up to two editing passes, and submits each candidate to a fresh viewing pass. A verified improvement replaces the draft at the same filename. The standalone recorder uses the same workflow. If the reviewer is unavailable or an edit fails to improve the demo, the last verified cut or the original capture remains available for publication. Renderer reconciliation can also inspect a subsequently rendered file.

For standalone recording, `scripts/record-demo.sh PROJECT` resolves the report from the configured project's artifact branch if it contains a single run. With multiple runs, use `--run-id ID`. For any fork provider, you can supply an existing Secret containing the matching `poc-report.md` with `--report-secret NAME`. The Job logs the verdict or an incomplete reason. Pass `--work-pvc NAME` to retain the video and private editing feedback after the Job exits.

The worker waits for the matching report if it records first. Report publication also finalizes a pending demo if the agent skipped the link command. When the report already exists, narration triggers the review directly. The draft flag keeps the reviewed video local until the report is linked.

For a local recut, finish the render job with `autopoc-tools demo-export --source "$DRAFT" --output "$VIDEO" --report "$REPORT"`. The exporter runs the same review and editing loop, then atomically delivers the selected cut. It defaults to `poc-report.md` beside the destination. Its private receipt is in `demo-reviews/<video filename>/export.json`. No separate reviewer command is needed.

For an on-demand assessment or a separate editing pass, use the corresponding command.

```bash
autopoc-tools demo-review --report poc-report.md --video final-demo.mp4 --output-dir private-reviews
autopoc-tools demo-refine --report poc-report.md --video editable-demo.mp4 --output-dir private-reviews
```

The refinement receipt links to a private journal with the proposed edits, their acceptance and any shots that require new capture. Open `review.md` beside the returned review JSON path to see the viewer's account, evidence at specific times and suggested edits. The review uses English speech recognition from the actual soundtrack and a local or on-cluster vision model by default. An opt-in Red Hat EnMaaS provider supports Claude Opus. See the [demo reviewer skill](.opencode/skills/demo-review/SKILL.md) for configuration.

## Available Skills

The AutoPoC OpenCode agent provides these specialized skills:

| Skill | Description |
|-------|-------------|
| **run-poc** | Complete 11-phase PoC pipeline for a single GitHub repository |
| **run-sheet** | Batch process PoC candidates from Google Sheets |
| **blog-create** | Generate developer blog posts from PoC results |
| **demo-review** | Assess the finished demo against the PoC report |

Each skill provides comprehensive instructions for OpenCode to follow, including error handling and retry logic.

## Architecture

AutoPoC is built as an OpenCode agent with skill-driven architecture:

```mermaid
graph TD;
    A[OpenCode Agent] --> B[Load run-poc skill];
    B --> C[11-Phase Pipeline];
    C --> D[intake];
    D --> E[evaluate];
    E --> F[fork];
    F --> G[poc_plan];
    G --> H[containerize];
    H --> I[build];
    I --> J[deploy];
    J --> K[apply];
    K --> L[poc_execute];
    L --> M[poc_report];
    M --> N[blog];

    I -->|retry| H;
    J -->|retry| H;
    K -->|retry| J;
```

**Key Architecture Principles:**
- **Single Agent**: OpenCode is the sole agent, following detailed skill instructions
- **Progressive State**: Each phase updates a YAML state file for tracking and recovery
- **Skill-Driven**: Complex logic encoded in skill instructions rather than code
- **Containerized Execution**: Runs in Kubernetes pods for scalability and isolation
- **Retry Logic**: Built-in error handling and retry mechanisms per phase

Key design decisions are documented as [Architecture Decision Records](docs/adr/).

## Development

```bash
make install        # Install Python tools in editable mode
make test           # Unit tests with coverage
make lint           # Lint with ruff
make typecheck      # Type-check with pyright
make fmt            # Auto-format
make image          # Build container image
make lock           # Regenerate requirements.lock
```

## Debugging

- **Pod logs**: `kubectl logs -f pod/autopoc-<project>-xxxxx` for real-time execution logs
- **State tracking**: Check `poc-state.yaml` in the working directory for current phase status
- **OpenCode tracing**: Set appropriate environment variables for LLM call tracing
- **Skill validation**: Run `pytest tests/test_skill_files.py` to validate skill structure

## Documentation

- [Configuration reference](docs/configuration.md) -- environment variables and secrets
- [Architecture details](docs/architecture.md) -- skill-based architecture
- [Presentation session handoff and automation plan](docs/report-presentation-plan.md) -- Omnigent sample, tools, evidence, and post-report integration roadmap
- [Architecture Decision Records](docs/adr/) -- design decisions and rationale
- [OpenCode skills](.opencode/skills/) -- detailed skill instructions and reference files
- [LLM proxy setup](docs/llm-proxy.md) -- OGX proxy for PoC projects
- [Local E2E testing](docs/e2e-testing.md) -- local testing setup

## License

[MIT](LICENSE)
