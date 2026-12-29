"""Run late report reconciliation in an independent worker-image Job."""

import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path
from urllib.parse import quote, urlsplit

from autopoc.artifacts import _git, _identifier
from autopoc.executive_cluster import _drive, _kubectl, load_checkpoint, reconcile_outputs


def repository_url(remote: str) -> tuple[str, str]:
    ssh = re.fullmatch(r"git@([A-Za-z0-9.-]+):([\w./-]+)", remote)
    if ssh:
        remote = f"https://{ssh[1]}/{ssh[2]}"
    parsed = urlsplit(remote)
    host = parsed.hostname
    if parsed.scheme != "https" or not host or parsed.query or parsed.fragment:
        raise ValueError("Collector requires an HTTPS GitHub or GitLab repository")
    authority = parsed.netloc.rsplit("@", 1)[-1]
    if authority == "github.com":
        key = "GITHUB_TOKEN"
    elif authority == urlsplit(os.environ.get("GITLAB_URL", "")).netloc:
        key = "GITLAB_TOKEN"
    else:
        raise ValueError("Collector origin differs from the configured Git provider")
    if not re.fullmatch(r"/[\w.-]+(?:/[\w.-]+)+", parsed.path):
        raise ValueError("Invalid collector repository path")
    return f"https://{authority}{parsed.path}", key


def schedule(repo: Path, checkpoint: dict, namespace: str, google_secret: str, image: str | None):
    url, token_key = repository_url(_git(repo, "remote", "get-url", "origin").stdout.strip())
    run = checkpoint["run_id"]
    identity = hashlib.sha256(f"{url}/{run}/{checkpoint['revision']}".encode()).hexdigest()[:24]
    name = f"autopoc-reconcile-{identity}"
    get = ["get", "job", name, "-n", namespace, "--ignore-not-found=true", "-o", "json"]
    if not image:
        namespace_file = Path("/var/run/secrets/kubernetes.io/serviceaccount/namespace")
        if not namespace_file.is_file():
            raise ValueError("Supply --collector-image when dispatching outside a worker pod")
        pod = _kubectl(
            [
                "get",
                "pod",
                os.environ["HOSTNAME"],
                "-n",
                namespace_file.read_text().strip(),
                "-o",
                "json",
            ]
        )
        image = next(c["image"] for c in pod["spec"]["containers"] if c["name"] == "autopoc")

    def secret(key):
        return {
            "name": key,
            "valueFrom": {"secretKeyRef": {"name": "autopoc-credentials", "key": key}},
        }

    env = [
        secret(token_key),
        {"name": "AUTOPOC_SHEET_CREDENTIALS", "value": "/credentials/credentials.json"},
    ]
    if token_key == "GITLAB_TOKEN":
        env.append(secret("GITLAB_URL"))
    container = {
        "name": "collector",
        "image": image,
        "command": ["autopoc-tools"],
        "args": [
            "executive-collect",
            "--repository",
            url,
            "--run-id",
            run,
            "--revision",
            checkpoint["revision"],
        ],
        "env": env,
        "resources": {
            "requests": {"cpu": "100m", "memory": "256Mi"},
            "limits": {"cpu": "1", "memory": "2Gi"},
        },
        "volumeMounts": [{"name": "google", "mountPath": "/credentials", "readOnly": True}],
    }
    manifest = {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {"name": name, "namespace": namespace},
        "spec": {
            "backoffLimit": 3,
            "activeDeadlineSeconds": 7200,
            "ttlSecondsAfterFinished": 86400,
            "template": {
                "spec": {
                    "serviceAccountName": "autopoc-executive-collector",
                    "restartPolicy": "Never",
                    "containers": [container],
                    "volumes": [{"name": "google", "secret": {"secretName": google_secret}}],
                }
            },
        },
    }

    existing = _kubectl(get)
    if not existing:
        try:
            existing = _kubectl(["create", "-f", "-", "-o", "json"], json.dumps(manifest))
        except RuntimeError:
            existing = _kubectl(get)
            if not existing:
                raise
    if (
        existing["spec"]["template"]["spec"]["containers"][0]["args"] != container["args"]
        or existing.get("status", {}).get("failed")
        and any(
            c["type"] == "Failed" and c["status"] == "True"
            for c in existing["status"].get("conditions", [])
        )
    ):
        raise ValueError("Existing collector failed or targets different render inputs")


def collect(repo: Path, run: str, revision: str, drive) -> dict:
    """Wait for the terminal renderer state, then publish from durable receipts."""
    deadline = time.monotonic() + 6600
    while time.monotonic() < deadline:
        cp = load_checkpoint(repo, run)
        if not cp or cp["revision"] != revision:
            raise ValueError("Collector checkpoint identity changed")
        if cp.get("status") == "complete" and cp.get("report_links") == "persisted":
            return cp
        job = cp.get("job", {})
        if job.get("uid"):
            observed = _kubectl(["get", "job", job["name"], "-n", job["namespace"], "-o", "json"])
            if observed["metadata"]["uid"] != job["uid"]:
                raise ValueError("Renderer Job identity changed")
            if observed.get("status", {}).get("succeeded") or observed.get("status", {}).get(
                "failed"
            ):
                return reconcile_outputs(repo, run, None, drive, resume_renderer=False)
        time.sleep(15)
    raise RuntimeError("Collector exceeded its renderer wait budget")


def run_collector(args) -> dict:
    _identifier(args.run_id)
    url, key = repository_url(args.repository)
    username = "x-access-token" if key == "GITHUB_TOKEN" else "oauth2"
    remote = url.replace("https://", f"https://{username}:{quote(os.environ[key], safe='')}@", 1)
    with tempfile.TemporaryDirectory(prefix="autopoc-collector-") as directory:
        repo = Path(directory)
        _git(repo, "init", "--quiet")
        _git(repo, "remote", "add", "origin", remote)
        return collect(repo, args.run_id, args.revision, _drive())
