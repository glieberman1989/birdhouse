"""Build a private TrueNAS custom Compose document without changing the NAS."""
import argparse
import base64
import io
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile


ROOT = Path(__file__).resolve().parent


def inline_dockerfile():
    # TrueNAS has no checkout. Include only the application and dependency list.
    bundle = io.BytesIO()
    with tarfile.open(fileobj=bundle, mode="w:gz") as tar:
        for path in [ROOT / "requirements.txt", ROOT / "app/events.html", *sorted((ROOT / "app").glob("*.py"))]:
            tar.add(path, arcname=str(path.relative_to(ROOT)))
    encoded = base64.b64encode(bundle.getvalue()).decode("ascii")
    dockerfile = (ROOT / "Dockerfile").read_text()
    return (dockerfile.replace("COPY requirements.txt .", f"RUN echo {encoded} | base64 -d | tar xz")
            .replace("COPY app ./app", "").replace("COPY tests ./tests", ""))


def render(env_file, compose):
    # Make the interpolation file and the service env_file identical.
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        for name in ("compose.yaml", "compose.nas.yaml"):
            (directory / name).write_bytes((ROOT / name).read_bytes())
        (directory / ".env").write_bytes(env_file.read_bytes())
        cmd = compose + ["-f", "compose.yaml", "-f", "compose.nas.yaml", "config", "--format", "json"]
        config = json.loads(subprocess.check_output(cmd, cwd=directory, env={
            k: v for k, v in os.environ.items() if k in ("PATH", "HOME")
        }))
    services = config["services"]
    api = services["api"]
    settings = api["environment"]
    secrets = [settings[k] for k in (
        "POSTGRES_PASSWORD", "BIRDHOUSE_DEVICE_TOKEN", "BIRDHOUSE_DASHBOARD_PASSWORD"
    )]
    if len(set(secrets)) != 3 or not all(re.fullmatch("[a-fA-F0-9]{64}", x) for x in secrets):
        raise ValueError("Provide three distinct 32-byte hex secrets in the private env file")
    if services["db"]["environment"]["POSTGRES_PASSWORD"] != secrets[0]:
        raise ValueError("Database credentials disagree")
    port, = api["ports"]
    address = ipaddress.IPv4Address(port["host_ip"])
    if not (address.is_loopback or address in ipaddress.ip_network("100.64.0.0/10")):
        raise ValueError("Use loopback or a Tailscale address")
    api["ports"] = [f"{address}:{port['published']}:8000"]
    api["healthcheck"]["interval"] = "10s"
    dockerfile = inline_dockerfile()
    for name, service in services.items():
        for key in ("networks", "entrypoint", "build"):
            service.pop(key, None)
        if service.get("command") is None:
            service.pop("command", None)
        service["mem_limit"] = "1g"
        if name == "db":
            service["healthcheck"]["test"] = ["CMD-SHELL", 'pg_isready -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"']
            continue
        service["build"] = {"context": "/mnt/apps/birdhouse/models", "dockerfile_inline": dockerfile}
        service["pull_policy"] = "build"
        service["cpus"] = 2
        keys = {"DATABASE_URL", "STORAGE_ROOT", "TMPDIR"}
        if name == "api":
            keys.update({"BIRDHOUSE_DASHBOARD_PASSWORD", "BIRDHOUSE_DASHBOARD_USER",
                         "BIRDHOUSE_PLAYBACK_CACHE", "BIRDHOUSE_DEVICE_ID", "BIRDHOUSE_DEVICE_TOKEN", "BIRDHOUSE_MAX_UPLOAD_BYTES"})
        else:
            keys.add("BIRDHOUSE_NOTIFICATION_WEBHOOK")
        service["environment"] = {k: v for k, v in service["environment"].items() if k in keys}
    return {"services": services}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("env_file", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--compose", help="standalone Docker Compose executable")
    args = parser.parse_args()
    os.umask(0o077)
    document = render(args.env_file, [args.compose] if args.compose else ["docker", "compose"])
    with args.output.open("x") as output:
        json.dump(document, output)
