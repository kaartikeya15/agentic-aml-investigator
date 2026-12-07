# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Serve one local model from infra/models.lock.yaml with llama.cpp on port 8080."""

import os
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    lock = yaml.safe_load((ROOT / "infra/models.lock.yaml").read_text())["local"]
    name = sys.argv[1] if len(sys.argv) > 1 else next(iter(lock))
    model = ROOT / "models" / lock[name]["file"]
    if not model.exists():
        raise SystemExit(f"{name} isn't downloaded yet: run make models")
    command = ["llama-server", "-m", str(model), "--alias", "local"]
    command += ["--host", "127.0.0.1", "--port", "8080", "--jinja", "-ngl", "99"]
    # Three slots of 8k tokens, one per parallel analyst.
    command += ["--ctx-size", "24576", "--parallel", "3"]
    # By default llama.cpp keeps up to 8 GB of old prompts in RAM, and 32 checkpoints
    # per slot. A laptop needs that memory for other things.
    command += ["--cache-ram", "256", "--ctx-checkpoints", "4"]
    os.execvp(command[0], command)


if __name__ == "__main__":
    main()
