# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Download the local models pinned in infra/models.lock.yaml into models/."""

import hashlib
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    lock = yaml.safe_load((ROOT / "infra/models.lock.yaml").read_text())["local"]
    for name in sys.argv[1:] or lock:
        m = lock[name]
        target = ROOT / "models" / m["file"]
        if target.exists():
            print(f"{name}: already downloaded")
            continue
        target.parent.mkdir(exist_ok=True)
        partial = target.with_suffix(".part")
        url = f"https://huggingface.co/{m['repo']}/resolve/{m['revision']}/{m['file']}"
        # -C - resumes an interrupted download.
        command = ["curl", "-fL", "--retry", "5", "-C", "-", "-sS", "-o", partial, url]
        subprocess.run(command, check=True)
        with partial.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        if digest != m["sha256"]:
            partial.unlink()
            raise SystemExit(f"{name}: checksum mismatch, file removed")
        partial.rename(target)
        print(f"{name}: downloaded and verified", flush=True)


if __name__ == "__main__":
    main()
