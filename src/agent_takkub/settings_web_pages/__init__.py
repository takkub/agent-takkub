"""Settings pages for the web Settings window (settings_web.py).

A page module exposes three things and nothing else — the HTML is a display
layer, every value is read from / written to the *existing* Qt SettingsWindow
(the "model", never shown) so the original handlers run and there is a single
save path:

    schema(model) -> list[card]   cards of fields (id/type/label/hint/options)
    get_values(model) -> dict     field id -> current value
    apply(model, changes) -> None drive the model's widgets for each changed id

Field types the page renders: segmented, select, toggle, checks, readonly.
"""

from __future__ import annotations

from types import ModuleType

# (page id, label, section, module name or None while not ported yet)
PAGES: tuple[tuple[str, str, str, str | None], ...] = (
    ("general", "ทั่วไป", "General", "general"),
    ("roles", "Roles & ตำแหน่ง", "Workflow", "roles"),
    ("pipeline", "Pipeline", "Workflow", "pipeline"),
    ("tools", "Tools", "Tools", "tools"),
    ("skills", "Skills", "Tools", "skills"),
    ("knowledge", "Knowledge", "Tools", "knowledge"),
    ("accounts", "Accounts", "Account", "accounts"),
    ("usage", "Usage", "Account", "usage"),
)

# page id -> the SettingsWindow VIEW_* it stands for (resolved lazily to avoid
# importing the big module at package import time)
VIEW_OF = {
    "general": "VIEW_GENERAL",
    "roles": "VIEW_PROVIDERS_ROLES",
    "pipeline": "VIEW_PIPELINE_BUILDER",
    "tools": "VIEW_MCP_MATRIX",
    "skills": "VIEW_SKILL_CATALOG",
    "knowledge": "VIEW_KNOWLEDGE",
    "accounts": "VIEW_USERS",
    "usage": "VIEW_USAGE",
}


def module_for(page_id: str) -> ModuleType | None:
    for pid, _label, _section, mod in PAGES:
        if pid == page_id and mod:
            import importlib

            try:
                return importlib.import_module(f"{__name__}.{mod}")
            except ModuleNotFoundError as exc:
                if exc.name == f"{__name__}.{mod}":  # not written yet = not ported
                    return None
                raise
    return None
