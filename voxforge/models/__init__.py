"""Offline model registry (VF-026): what a model needs, what is on disk, what may run."""

from voxforge.models.registry import (
    BLOCKED,
    INVALID,
    READY_FOR_MODEL_TEST,
    REAL_MODEL_PASS,
    STATUS_LABELS,
    WAITING_MODEL,
    WAITING_RUNTIME,
    ModelError,
    ModelRegistry,
    default_registry,
    validate_manifest,
)

__all__ = [
    "BLOCKED", "INVALID", "READY_FOR_MODEL_TEST", "REAL_MODEL_PASS", "STATUS_LABELS", "WAITING_MODEL",
    "WAITING_RUNTIME", "ModelError", "ModelRegistry", "default_registry", "validate_manifest",
]
