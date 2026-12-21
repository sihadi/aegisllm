"""Outils MLflow communs : adresse du serveur et tags obligatoires (section 9.2)."""

from __future__ import annotations

import hashlib
import os
import subprocess  # nosec B404 : appel fixe à git, sans entrée utilisateur
import sys
from pathlib import Path

EXPERIMENT = "aegis-input-classifier"
REGISTERED_MODEL = "aegis-input-classifier"


def utf8_console() -> None:
    """UTF-8 sur stdout/stderr : la console Windows (cp1252) plante sur les emojis de MLflow."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")


def tracking_uri() -> str:
    """MLFLOW_TRACKING_URI de l'environnement (http://localhost:5000 sur l'hôte), sinon config."""
    if uri := os.environ.get("MLFLOW_TRACKING_URI"):
        return uri
    from aegis.config import get_settings

    return get_settings().mlflow_tracking_uri


def git_commit() -> str:
    # Dans les images Docker, sans dépôt Git : commit passé à la construction (GIT_COMMIT).
    if commit := os.environ.get("GIT_COMMIT"):
        return commit
    try:
        out = subprocess.run(  # nosec B603
            ["git", "rev-parse", "HEAD"],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
        )
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "inconnu"


def dvc_data_version(lock: Path = Path("dvc.lock")) -> str:
    """Hash SHA-256 (12 caractères) de dvc.lock : identifie la version exacte des données."""
    if not lock.exists():
        return "inconnu"
    # Fins de ligne normalisées : DVC écrit du CRLF sous Windows, Git stocke du LF.
    return hashlib.sha256(lock.read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:12]


def mandatory_tags(model_family: str, etape: str) -> dict[str, str]:
    return {
        "git_commit": git_commit(),
        "dvc_data_version": dvc_data_version(),
        "etape": etape,
        "model_family": model_family,
    }
