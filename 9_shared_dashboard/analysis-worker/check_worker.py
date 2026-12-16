"""Check the analysis PC's local setup without claiming or publishing reviews."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from pipeline import Pipeline, inference_device


def configured_device(value):
    requested = inference_device({"BIBI_DEVICE": value})
    import torch

    if requested == "cpu":
        return requested
    if torch.cuda.is_available():
        return "cuda"
    if requested == "cuda":
        raise RuntimeError("CUDA is configured but unavailable. Check the NVIDIA driver and installed PyTorch build.")
    return "cpu"


def check(config):
    repo = Path(config["repo_path"]).resolve()
    cache = Path(config["cache_dir"]).resolve()
    if cache == repo or repo in cache.parents or cache in repo.parents:
        raise ValueError("The analysis cache must be outside the BiBi checkout.")
    pipeline = Pipeline(repo_path=repo, cache_dir=cache / "pipeline", progress=None)
    pipeline._preflight()
    device = configured_device(config.get("device", "auto"))
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile(dir=cache) as probe:
        probe.write(b"BiBi")
    return {"status": "ready", "checkpoint_id": pipeline.model_id, "device": device}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    # The PowerShell launcher checks Windows DPAPI separately. This process receives no token.
    os.environ.pop("BIBI_WORKER_TOKEN", None)
    try:
        config = json.loads(args.config.read_text(encoding="utf-8-sig"))
        print(json.dumps(check(config)))
    except (OSError, subprocess.SubprocessError, ImportError, KeyError, TypeError, ValueError, RuntimeError) as error:
        print(f"Local analysis check failed. {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
