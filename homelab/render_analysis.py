"""Produce the separate, portless TrueNAS analysis app definition."""
import argparse
import base64
import io
import json
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parent


def render(ollama_url, gpu_uuid):
    bundle = io.BytesIO()
    with tarfile.open(fileobj=bundle, mode="w:gz") as tar:
        for name in ("analyze", "vision", "detector", "policy"):
            path = ROOT / "app" / (name + ".py")
            tar.add(path, arcname="app/" + path.name)
    encoded = base64.b64encode(bundle.getvalue()).decode("ascii")
    dockerfile = (ROOT / "analysis.Dockerfile").read_text().replace(
        "COPY app ./app", f"RUN echo {encoded} | base64 -d | tar xz")
    base = "/mnt/apps/birdhouse/"
    return {"services": {"analysis": {
        "build": {"context": base + "models", "dockerfile_inline": dockerfile},
        "pull_policy": "build",
        "environment": {"OLLAMA_URL": ollama_url, "BIRDHOUSE_GPU_UUID": gpu_uuid,
                        "NVIDIA_DRIVER_CAPABILITIES": "utility"},
        "deploy": {"resources": {"reservations": {"devices": [
            {"driver": "nvidia", "device_ids": [gpu_uuid], "capabilities": ["gpu"]}
        ]}}},
        "restart": "unless-stopped", "cpus": 2, "mem_limit": "2g",
        "read_only": True, "tmpfs": ["/tmp:size=128m"], "cap_drop": ["ALL"],
        "security_opt": ["no-new-privileges:true"],
        "volumes": [
            {"type": "bind", "source": base + "media-staging/clips", "target": "/clips",
             "read_only": True, "bind": {"create_host_path": False}},
            {"type": "bind", "source": base + "cache", "target": "/cache",
             "bind": {"create_host_path": False}},
        ],
    }}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ollama-url", required=True, help="Private Ollama base URL reachable from the analysis container")
    parser.add_argument("--gpu-uuid", required=True, help="Live NVIDIA UUID for utilization and memory monitoring")
    args = parser.parse_args()
    print(json.dumps(render(args.ollama_url, args.gpu_uuid)))
