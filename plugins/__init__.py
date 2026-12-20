"""Plugin registry for Reducer Course-Design Workbench v1.1."""
from __future__ import annotations

from plugins.base import EngineeringPlugin, PluginRegistry
from plugins.gearbox.plugin import GearboxPlugin


def create_default_plugin_registry() -> PluginRegistry:
    """Create a PluginRegistry pre-populated with GearboxPlugin."""
    registry = PluginRegistry()
    registry.register(GearboxPlugin())
    return registry


plugin_registry: PluginRegistry = create_default_plugin_registry()

__all__ = [
    "EngineeringPlugin",
    "PluginRegistry",
    "create_default_plugin_registry",
    "plugin_registry",
]
