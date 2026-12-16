"""Backend paths, runtime settings, and config.yaml management."""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any, Dict

import yaml

from src.config import load_config

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
CONFIG_YAML_PATH = REPO_ROOT / "config.yaml"
DATA_DIR = REPO_ROOT / "data"
RESULTS_DIR = REPO_ROOT / "results"
SIM_RESULTS_DIR = RESULTS_DIR / "sim"
K8S_RESULTS_DIR = RESULTS_DIR / "k8s"
INTERFERENCE_RESULTS_DIR = RESULTS_DIR / "interference"
PLOTS_DIR = RESULTS_DIR / "plots"
UI_EXPERIMENTS_DIR = RESULTS_DIR / "ui_experiments"


def ensure_directories() -> None:
    """Ensure required results directories exist without touching research data."""
    UI_EXPERIMENTS_DIR.mkdir(parents=True, exist_ok=True)


def is_read_only_mode() -> bool:
    """Return True if read-only mode is enabled via environment variable."""
    return os.getenv("PLATFORM_READ_ONLY", "false").strip().lower() in ("1", "true", "yes")


def get_default_namespace() -> str:
    """Return the configured Kubernetes workload namespace."""
    return os.getenv("K8S_WORKLOAD_NAMESPACE", "placement-workloads").strip() or "placement-workloads"


def read_platform_config() -> Dict[str, Any]:
    """Read current config.yaml."""
    return copy.deepcopy(load_config(CONFIG_YAML_PATH))


def write_platform_config(new_cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and persist updated config.yaml."""
    with CONFIG_YAML_PATH.open("w", encoding="utf-8") as f:
        yaml.safe_dump(new_cfg, f, sort_keys=False, default_flow_style=False)
    return read_platform_config()
