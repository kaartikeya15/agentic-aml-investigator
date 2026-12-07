"""Shared helpers for the data pipeline."""

import zlib
from pathlib import Path
from typing import Any

import numpy as np
import yaml

REPO_ROOT = Path(__file__).resolve().parents[5]

Config = dict[str, Any]


def load_yaml(path: Path) -> Config:
    config: Config = yaml.safe_load(path.read_text())
    return config


def layer_rng(seed: int, layer: str) -> np.random.Generator:
    """An independent random stream per layer, so changing one leaves others alone."""
    return np.random.default_rng([seed, zlib.crc32(layer.encode())])
