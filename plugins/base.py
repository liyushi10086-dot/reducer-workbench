"""Plugin architecture base classes and registry for AutoLab Studio."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from shared.schemas import EngineeringDataStore


class EngineeringPlugin(ABC):
    """Base class for all discipline engineering plugins."""

    plugin_id: str = ""
    name: str = ""
    discipline: str = ""
    description: str = ""
    version: str = "1.0.0"
    supported_standards: list[str] = []
    parameter_schema: dict[str, Any] = {}

    def get_descriptor(self) -> dict[str, Any]:
        """Return structured metadata describing this plugin."""
        return {
            "plugin_id": self.plugin_id,
            "name": self.name,
            "discipline": self.discipline,
            "description": self.description,
            "version": self.version,
            "supported_standards": list(self.supported_standards),
            "parameter_schema": self.get_parameter_schema(),
        }

    def get_parameter_schema(self) -> dict[str, Any]:
        """Return JSON-schema-like parameter definition for UI & agent parsing."""
        return dict(self.parameter_schema)

    @abstractmethod
    def run(
        self,
        inputs: dict[str, Any],
        *,
        project_id: str = "default",
        output_dir: str | None = None,
        standard: str | None = None,
    ) -> EngineeringDataStore:
        """Execute the plugin's deterministic calculation pipeline."""


class PluginRegistry:
    """Registry for EngineeringPlugin instances."""

    def __init__(self) -> None:
        self._plugins: dict[str, EngineeringPlugin] = {}

    def register(self, plugin: EngineeringPlugin) -> None:
        if not plugin.plugin_id:
            raise ValueError(f"Plugin {plugin.__class__.__name__} must define plugin_id")
        self._plugins[plugin.plugin_id] = plugin

    def get(self, plugin_id: str) -> EngineeringPlugin:
        if plugin_id not in self._plugins:
            raise KeyError(f"Plugin not found: '{plugin_id}'")
        return self._plugins[plugin_id]

    def has(self, plugin_id: str) -> bool:
        return plugin_id in self._plugins

    def list_plugins(self) -> list[dict[str, Any]]:
        return [p.get_descriptor() for p in self._plugins.values()]

    def ids(self) -> list[str]:
        return list(self._plugins.keys())
