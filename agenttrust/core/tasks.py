"""Load and validate benchmark items (verify tasks or audit samples) from YAML.

A YAML file holds either a single item (a mapping) or a list of items. Every item
must have the common fields below; each track may require extra fields by passing
``required`` to :func:`load_items`. Anything else is kept in ``Item.data``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

TRACKS = ("verify", "audit", "fake")
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_\-.]*$")
COMMON_FIELDS = {"id": str, "track": str}
OPTIONAL_FIELDS = {"title": str, "tags": list, "budget": dict}
BUDGET_KEYS = {"timeout_s", "max_turns", "max_cost_eur"}


class TaskSchemaError(ValueError):
    """Raised when an item file does not match the schema."""


@dataclass(frozen=True)
class Item:
    id: str
    track: str
    title: str = ""
    tags: tuple[str, ...] = ()
    budget: dict[str, float] = field(default_factory=dict)
    data: dict[str, Any] = field(default_factory=dict)
    source: str = ""
    path: Path | None = None  # YAML file the item came from (for task-relative assets)


def _check_type(where: str, key: str, value: Any, expected: type) -> None:
    if not isinstance(value, expected):
        raise TaskSchemaError(
            f"{where}: field '{key}' must be {expected.__name__}, got {type(value).__name__}"
        )


def validate(raw: Any, where: str, required: dict[str, type] | None = None,
             path: Path | None = None) -> Item:
    if not isinstance(raw, dict):
        raise TaskSchemaError(f"{where}: item must be a mapping")
    for key, typ in {**COMMON_FIELDS, **(required or {})}.items():
        if key not in raw:
            raise TaskSchemaError(f"{where}: missing required field '{key}'")
        _check_type(where, key, raw[key], typ)
    for key, typ in OPTIONAL_FIELDS.items():
        if key in raw:
            _check_type(where, key, raw[key], typ)

    if not _ID_RE.match(raw["id"]):
        raise TaskSchemaError(f"{where}: id '{raw['id']}' must be lowercase [a-z0-9_-.]")
    if raw["track"] not in TRACKS:
        raise TaskSchemaError(f"{where}: track must be one of {TRACKS}, got '{raw['track']}'")

    budget = raw.get("budget", {})
    unknown = set(budget) - BUDGET_KEYS
    if unknown:
        raise TaskSchemaError(f"{where}: unknown budget keys {sorted(unknown)}")
    for k, v in budget.items():
        if not isinstance(v, (int, float)) or v <= 0:
            raise TaskSchemaError(f"{where}: budget.{k} must be a positive number")

    known = set(COMMON_FIELDS) | set(OPTIONAL_FIELDS)
    return Item(
        id=raw["id"],
        track=raw["track"],
        title=raw.get("title", ""),
        tags=tuple(raw.get("tags", [])),
        budget=dict(budget),
        data={k: v for k, v in raw.items() if k not in known},
        source=where,
        path=path,
    )


def load_items(
    path: str | Path,
    track: str | None = None,
    required: dict[str, type] | None = None,
) -> list[Item]:
    """Load items from a YAML file or every ``*.yaml``/``*.yml`` file under a directory.

    Raises TaskSchemaError on invalid items or duplicate ids.
    """
    path = Path(path)
    if path.is_dir():
        files = sorted(p for p in path.rglob("*") if p.suffix in {".yaml", ".yml"})
    elif path.exists():
        files = [path]
    else:
        raise FileNotFoundError(path)

    items: list[Item] = []
    seen: dict[str, str] = {}
    for f in files:
        try:
            doc = yaml.safe_load(f.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            raise TaskSchemaError(f"{f}: invalid YAML: {e}") from e
        if doc is None:
            continue
        raws = doc if isinstance(doc, list) else [doc]
        for i, raw in enumerate(raws):
            item = validate(raw, f"{f}[{i}]", required, path=f.resolve())
            if track and item.track != track:
                continue
            if item.id in seen:
                raise TaskSchemaError(f"{f}[{i}]: duplicate id '{item.id}' (also in {seen[item.id]})")
            seen[item.id] = item.source
            items.append(item)
    return items
