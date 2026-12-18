
"""Destination adapter base class and registry."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ..model import Document


class DestinationError(Exception):
    """Raised when delivery fails or destination options are invalid."""


@dataclass
class DeliveryResult:
    destination: str
    action: str  # created | updated | written | dry-run | preview
    target: str
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"destination": self.destination, "action": self.action, "target": self.target, **self.detail}


class BaseDestination(ABC):
    """A destination adapter delivers a rendered Document somewhere.

    format is the rendering the destination prefers: html, markdown, or notion.
    """

    name: str = ""
    description: str = ""
    format: str = "html"

    def __init__(self, **options: Any) -> None:
        self.options = options

    @abstractmethod
    def deliver(self, doc: Document, title: str, *, dry_run: bool = False, style: Any = None) -> DeliveryResult:
        ...


_DESTINATIONS: dict[str, type[BaseDestination]] = {}


def register_destination(name: str, cls: type[BaseDestination] | None = None, *, replace: bool = False):
    """Register a destination adapter. Usable directly or as a class decorator."""
    def deco(c: type[BaseDestination]) -> type[BaseDestination]:
        key = name.lower()
        if key in _DESTINATIONS and not replace:
            raise ValueError(f"destination adapter {name!r} is already registered")
        c.name = c.name or key
        _DESTINATIONS[key] = c
        return c

    return deco(cls) if cls is not None else deco


def _load() -> None:
    from . import apple_notes, file_dest, notion  # noqa: F401


def get_destination(name: str, **options: Any) -> BaseDestination:
    _load()
    try:
        cls = _DESTINATIONS[name.lower()]
    except KeyError:
        raise DestinationError(
            f"unknown destination adapter {name!r}; available: {', '.join(list_destinations())}") from None
    return cls(**options)


def list_destinations() -> list[str]:
    _load()
    return sorted(_DESTINATIONS)


def destination_descriptions() -> dict[str, str]:
    _load()
    return {k: _DESTINATIONS[k].description for k in sorted(_DESTINATIONS)}
