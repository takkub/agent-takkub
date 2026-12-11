"""Context Sources (issue #372, `15_CONTEXT_SOURCE_ARCHITECTURE.md`) —
`ContextSource` implementations `core.brain.context_builder` draws from:
`brain_source`, `conversation_source`, `resource_source` (curated Obsidian
docs).
"""

from __future__ import annotations

from .base import ContextItem, ContextSource

__all__ = ["ContextItem", "ContextSource"]
