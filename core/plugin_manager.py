"""Modular plugin architecture: BaseModule interface, AppContext, and ModuleRegistry."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from fastapi import APIRouter

from core.config import AppConfig
from core.database import DatabaseManager
from core.security import SecurityManager


@dataclass
class AppContext:
    """Shared core services injected into every registered module."""

    config: AppConfig
    db: DatabaseManager
    security: SecurityManager
    services: dict[str, Any] = field(default_factory=dict)
    event_hooks: dict[str, list[Callable[..., None]]] = field(default_factory=dict)

    def register_service(self, name: str, instance: Any) -> None:
        """Expose a module service so other modules can collaborate loosely."""
        self.services[name] = instance

    def get_service(self, name: str) -> Any:
        """Retrieve a registered cross-module service."""
        return self.services.get(name)

    def emit_event(self, event_name: str, payload: Any = None) -> None:
        """Trigger subscribers for internal local events (e.g., 'schedule_updated')."""
        for cb in self.event_hooks.get(event_name, []):
            try:
                cb(payload)
            except Exception:
                # Keep core resilient if a listener throws
                pass

    def subscribe_event(self, event_name: str, callback: Callable[..., None]) -> None:
        """Subscribe a callback to an internal event."""
        self.event_hooks.setdefault(event_name, []).append(callback)


class BaseModule(ABC):
    """Abstract base class that all feature modules in `modules/` must implement."""

    name: str = "base"
    version: str = "1.0.0"
    description: str = ""

    @abstractmethod
    def on_register(self, ctx: AppContext) -> None:
        """Initialize module state and register services into AppContext."""

    def get_router(self) -> Optional[APIRouter]:
        """Return an optional FastAPI APIRouter mounted by core.server."""
        return None

    def start_background(self) -> None:
        """Start optional background workers (hotkeys, tray, notification loop)."""

    def stop_background(self) -> None:
        """Gracefully stop background workers on shutdown."""

    def health(self) -> dict[str, Any]:
        """Return module health metadata."""
        return {"name": self.name, "version": self.version, "status": "ok"}


class ModuleRegistry:
    """Discovers, registers, and manages lifecycle of feature modules."""

    def __init__(self, context: AppContext) -> None:
        self.context = context
        self._modules: list[BaseModule] = []

    def register(self, module: BaseModule) -> None:
        """Register a module and attach its services."""
        if any(m.name == module.name for m in self._modules):
            raise ValueError(f"Duplicate module registration: {module.name}")
        module.on_register(self.context)
        self._modules.append(module)

    @property
    def modules(self) -> list[BaseModule]:
        return list(self._modules)

    def start_all_backgrounds(self) -> None:
        for mod in self._modules:
            mod.start_background()

    def stop_all_backgrounds(self) -> None:
        for mod in reversed(self._modules):
            try:
                mod.stop_background()
            except Exception:
                pass
