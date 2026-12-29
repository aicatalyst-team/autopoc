# AutoPoC — OpenCode-based PoC pipeline container
#
# OpenCode is the orchestration harness; Python tools provide API clients
# and utilities. kubectl, oc, podman, vale, and git are available as CLI tools.
#
# Build:  podman build -t autopoc-opencode:latest .
# Run:    podman run --rm --env-file .env autopoc-opencode:latest \
#           run --dangerously-skip-permissions "Run PoC for my-project from https://github.com/org/repo"
#
# Required env vars at runtime — see deploy/overlays/example/secret.yaml.example

# Build once. The worker serves the local Slidev bundle without npm or network access.
FROM docker.io/library/node:22.22.2-bookworm-slim AS opening
WORKDIR /deck
COPY renderer/package*.json ./
RUN PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 npm ci --no-audit --no-fund
COPY renderer/walkthrough/ walkthrough/
COPY renderer/components/redhat-theme.ts components/
COPY renderer/vendor/topoloop/ vendor/topoloop/
COPY renderer/assets/redhat/ assets/redhat/
COPY renderer/build-walkthrough.sh ./
RUN bash build-walkthrough.sh

# Same digest-pinned binaries and notices as the executive renderer.
FROM docker.io/mwader/static-ffmpeg@sha256:d9b22f65c2049d73bf8ae556bb4c5c7d45e9fb85939d87951ed98f22b0f19105 AS ffmpeg
FROM ghcr.io/astral-sh/uv:0.9.5 AS uv
FROM registry.access.redhat.com/ubi9/ubi:latest AS whisper
RUN dnf install -y cmake gcc-c++ make && dnf clean all
WORKDIR /build
ARG WHISPER_COMMIT=4979e04f5dcaccb36057e059bbaed8a2f5288315
COPY scripts/build-whisper.sh /build-whisper.sh
RUN bash /build-whisper.sh

FROM registry.access.redhat.com/ubi9/python-312:latest
COPY --from=whisper /build/build/bin/whisper-cli /usr/local/bin/
COPY --from=whisper /build/ggml-base.en.bin /opt/autopoc-whisper/
COPY --from=whisper /build/LICENSE /usr/share/licenses/autopoc-whisper/

LABEL io.k8s.description="AutoPoC — OpenCode-driven PoC pipeline for OpenShift AI" \
      io.openshift.tags="autopoc,opencode,ai-agent" \
      maintainer="aicatalyst-team"

USER 0

# Apply security patches and remove unnecessary packages
RUN dnf update -y --security && dnf install -y \
    nss nspr atk at-spi2-atk cups-libs libdrm libXcomposite libXdamage libXrandr \
    libXi libXtst libXScrnSaver mesa-libgbm pango alsa-lib gtk3 dbus-libs \
    liberation-mono-fonts google-droid-sans-fonts fontconfig && \
    dnf remove -y vim-minimal vim-filesystem rsync && \
    dnf clean all && \
    rm -rf /var/cache/dnf

# ---------------------------------------------------------------------------
# System tools: kubectl, oc, vale, opencode
# ---------------------------------------------------------------------------

# Install kubectl
ARG KUBECTL_VERSION=v1.36.0
RUN curl -fsSL "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl" \
    -o /usr/local/bin/kubectl && chmod +x /usr/local/bin/kubectl

# Install oc (OpenShift CLI)
ARG OC_VERSION=4.21.11
RUN curl -fsSL "https://mirror.openshift.com/pub/openshift-v4/clients/ocp/${OC_VERSION}/openshift-client-linux.tar.gz" \
    | tar xzf - -C /usr/local/bin oc && chmod +x /usr/local/bin/oc

# Install vale (prose linter)
ARG VALE_VERSION=3.14.2
RUN curl -fsSL "https://github.com/errata-ai/vale/releases/download/v${VALE_VERSION}/vale_${VALE_VERSION}_Linux_64-bit.tar.gz" \
    | tar xzf - -C /usr/local/bin vale && chmod +x /usr/local/bin/vale

# Install OpenCode (pinned version for reproducible builds)
ARG OPENCODE_VERSION=v1.15.10
RUN curl -fsSL "https://github.com/anomalyco/opencode/releases/download/${OPENCODE_VERSION}/opencode-linux-x64.tar.gz" \
    | tar xzf - -C /usr/local/bin && chmod +x /usr/local/bin/opencode

# Install GitHub CLI (for gh repo fork)
ARG GH_VERSION=2.74.0
RUN curl -fsSL "https://github.com/cli/cli/releases/download/v${GH_VERSION}/gh_${GH_VERSION}_linux_amd64.tar.gz" \
    | tar xzf - --strip-components=1 -C /usr/local && chmod +x /usr/local/bin/gh

# ---------------------------------------------------------------------------
# Python tools (standalone scripts used by OpenCode via bash)
# ---------------------------------------------------------------------------

# Copy dependency lockfile for layer caching
COPY requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir -r /tmp/requirements.lock && rm /tmp/requirements.lock

# Offline Chromium and video validation for the live use-case step.
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/autopoc/browsers
RUN python -m playwright install chromium ffmpeg && chmod -R a+rX /opt/autopoc/browsers
COPY --from=ffmpeg /ffmpeg /ffprobe /usr/local/bin/
COPY renderer/assets/ffmpeg/ /usr/share/licenses/autopoc-ffmpeg/
# Red Hat template fonts and logo for the live demo's title, divider and closing cards.
COPY renderer/assets/redhat/ /opt/autopoc-brand/
COPY --from=opening /deck/walkthrough-dist/ /opt/autopoc/renderer/walkthrough-dist/
ENV AUTOPOC_BRAND_ASSETS=/opt/autopoc-brand

# Offline Heart narration for the live use-case video: the renderer's pinned
# Kokoro stack, kept outside /opt/autopoc so the skill repository stays small.
COPY --from=uv /uv /usr/local/bin/uv
COPY renderer/pyproject.toml renderer/requirements.lock /opt/autopoc-speech/
COPY renderer/assets/kokoro/ /opt/autopoc-speech/kokoro/
COPY scripts/prepare-kokoro-assets.py /opt/autopoc-speech/prepare-kokoro-assets.py
ENV AUTOPOC_SPEECH_PYTHON=/opt/autopoc-speech/venv/bin/python \
    AUTOPOC_SPEECH_ASSETS=/opt/autopoc-speech/assets
# A root-owned uv cache under $HOME would stop OpenCode creating ~/.cache at runtime.
RUN export UV_CACHE_DIR=/tmp/uv-cache && \
    uv venv --python /usr/bin/python3.12 /opt/autopoc-speech/venv && \
    uv pip install --python /opt/autopoc-speech/venv/bin/python \
      --require-hashes --index-strategy unsafe-best-match -r /opt/autopoc-speech/requirements.lock && \
    /opt/autopoc-speech/venv/bin/python /opt/autopoc-speech/prepare-kokoro-assets.py \
      --manifest /opt/autopoc-speech/kokoro/manifest.json \
      --output-dir /opt/autopoc-speech/assets --include-package-licenses && \
    rm -rf /tmp/uv-cache && chmod -R a+rX /opt/autopoc-speech

# Copy project source (tools, config, prompts, templates)
COPY src/ /opt/autopoc/src/
COPY data/ /opt/autopoc/data/
COPY scripts/autopoc-tools /usr/local/bin/autopoc-tools
RUN chmod 755 /usr/local/bin/autopoc-tools

# Copy OpenCode skills and configuration
COPY .opencode/skills/ /opt/autopoc/.opencode/skills/
COPY opencode.json /opt/autopoc/opencode.json
COPY AGENTS.md /opt/autopoc/AGENTS.md

# Vale prose linting config and styles. Vale otherwise discovers .vale.ini by
# walking up from the working directory, which fails for content on the run PVC
# outside /opt/autopoc; pin it so linting works from any directory.
COPY .vale.ini /opt/autopoc/.vale.ini
COPY .vale/styles/ /opt/autopoc/.vale/styles/
ENV VALE_CONFIG_PATH=/opt/autopoc/.vale.ini

# Initialize a git repo so OpenCode discovers project-local skills.
# Must happen after all COPY commands that write to /opt/autopoc.
RUN git init /opt/autopoc && \
    git -C /opt/autopoc add -A && \
    git -C /opt/autopoc -c user.email=build@autopoc -c user.name=build commit -m "init" --quiet

# ---------------------------------------------------------------------------
# Workspace and permissions
# ---------------------------------------------------------------------------

# Create workspace directory writable by default user
RUN mkdir -p /workspace && chown 1001:0 /workspace && chmod 775 /workspace

# OpenCode stores session data and config here
RUN mkdir -p /opt/app-root/src/.local/share/opencode && \
    mkdir -p /opt/app-root/src/.config/opencode && \
    chown -R 1001:0 /opt/app-root/src/.local /opt/app-root/src/.config && \
    chmod -R 775 /opt/app-root/src/.local /opt/app-root/src/.config

# Debug entrypoint
COPY scripts/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

# Ensure project files are accessible (after git init so .git is included)
RUN chgrp -R 0 /opt/autopoc && chmod -R g=u /opt/autopoc

# Switch to non-root user
USER 1001

# Set git identity for artifact commits inside the container
RUN git config --global user.email "autopoc@autopoc.local" && \
    git config --global user.name "AutoPoC Agent"

WORKDIR /opt/autopoc

# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

ENV PYTHONPATH=/opt/autopoc/src
ENV AUTOPOC_DATA_DIR=/opt/autopoc/data
ENV AUTOPOC_WORK_DIR=/workspace

# OpenCode runs in non-interactive mode with all permissions auto-approved
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["run", "--dangerously-skip-permissions", "Show available skills and current status"]
