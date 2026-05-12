"""Typed read/write helpers for structured state files."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError

from nexusforge.errors import StateCorruptionError
from nexusforge.persistence.atomic import atomic_write_yaml


def read_model[M: BaseModel](path: Path, model: type[M]) -> M:
    """Read a YAML file and parse it into *model*.

    Args:
        path: Path to the YAML state file.
        model: Pydantic model class to deserialize into.

    Returns:
        Parsed model instance.

    Raises:
        StateCorruptionError: If the file is missing, malformed YAML, or
            fails pydantic validation.
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise StateCorruptionError(f"State file not found: {path}") from exc
    except OSError as exc:
        raise StateCorruptionError(f"Cannot read state file {path}: {exc}") from exc

    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise StateCorruptionError(f"Malformed YAML in {path}: {exc}") from exc

    if data is None:
        raise StateCorruptionError(f"State file is empty: {path}")

    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise StateCorruptionError(
            f"Schema validation failed for {path}: {exc}"
        ) from exc


def write_model(path: Path, instance: BaseModel) -> None:
    """Serialize *instance* to YAML and atomically write to *path*.

    Args:
        path: Destination state file path.
        instance: Pydantic model instance to serialize.
    """
    data = instance.model_dump(mode="json")
    atomic_write_yaml(path, data)


def read_model_list[M: BaseModel](path: Path, model: type[M]) -> list[M]:
    """Read a YAML file containing a top-level list and parse each item.

    Args:
        path: Path to the YAML state file.
        model: Pydantic model class for each list item.

    Returns:
        List of parsed model instances (empty list if file has empty list).

    Raises:
        StateCorruptionError: On I/O, YAML, or validation errors.
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise StateCorruptionError(f"State file not found: {path}") from exc
    except OSError as exc:
        raise StateCorruptionError(f"Cannot read state file {path}: {exc}") from exc

    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise StateCorruptionError(f"Malformed YAML in {path}: {exc}") from exc

    if data is None:
        return []

    if not isinstance(data, list):
        raise StateCorruptionError(
            f"Expected a YAML list in {path}, got {type(data).__name__}"
        )

    result: list[M] = []
    for i, item in enumerate(data):
        try:
            result.append(model.model_validate(item))
        except ValidationError as exc:
            raise StateCorruptionError(
                f"Schema validation failed for item {i} in {path}: {exc}"
            ) from exc
    return result


def write_model_list(path: Path, instances: list[BaseModel]) -> None:
    """Serialize a list of pydantic models to YAML and atomically write to *path*.

    Args:
        path: Destination state file path.
        instances: List of pydantic model instances.
    """
    data = [inst.model_dump(mode="json") for inst in instances]
    atomic_write_yaml(path, data)
