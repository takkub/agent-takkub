"""Skills page — skill catalog (list + detail), role x skill matrix, autoskills
scan/install, new-skill form, delete.

Display layer only. The matrix is read from / written to the model's
``_skill_toggles`` (ToggleSwitch per role x skill) and persisted by the model's
own footer transaction (``_on_save_apply_clicked``), hence ``STAGED = True``.
Catalog create / delete write through immediately in the Qt window too, so they
are ``act`` handlers that call the model's own methods
(``_on_create_skill_clicked`` / ``skill_scan.delete_skill`` +
``_reload_skill_catalog``).

Autoskills: the model's own scan handler pops modal QMessageBox / confirm
dialogs, which cannot be used behind a web page, so the page starts the SAME
worker classes the model uses (``_AutoskillsPreviewThread`` /
``_AutoskillsInstallThread`` via ``_start_detached``) and keeps only plain data
(no widget references) in ``_AS``; the page polls with the ``refresh`` act.
"""

from __future__ import annotations

from typing import Any

STAGED = True

# autoskills state, plain data only (never a widget): idle | scanning | preview |
# installing | done | error
_AS: dict[str, Any] = {
    "state": "idle",
    "stack": [],
    "candidates": [],
    "message": "",
    "reload": False,
}


def _sw():
    from .. import settings_window as sw

    return sw


def _ensure(m) -> None:
    m._ensure_view_built(_sw().VIEW_SKILL_CATALOG)


def _skill_rows(m) -> list[dict[str, Any]]:
    from .. import roles as roles_mod
    from .. import skill_scan, token_estimate

    roots = m._writable_skill_roots()
    extra = m._central_skill_dirs()
    out = []
    for s in m._catalog_skills:
        try:
            cost = s.tokens or token_estimate.estimate_file_tokens(s.path)
            refs = m._roles_referencing_skill(s.name)
            labels = [(roles_mod.by_name(r).label if roles_mod.by_name(r) else r) for r in refs]
            deletable = bool(skill_scan.is_writable_skill(s.path, roots, extra_dirs=extra))
        except Exception:
            cost, labels, deletable = 0, [], False
        out.append(
            {
                "name": s.name,
                "desc": s.description or "",
                "tokens": token_estimate.format_tokens(cost),
                "roles": labels,
                "path": str(s.path),
                "deletable": deletable,
            }
        )
    return out


def _roles(m) -> list[dict[str, str]]:
    from .. import roles as roles_mod

    out = []
    for role in m._skill_toggles:
        r = roles_mod.by_name(role)
        out.append({"id": role, "label": r.label if r else role.capitalize()})
    return out


def _matrix_costs(m) -> dict[str, str]:
    from .. import token_estimate

    return {
        s.name: token_estimate.format_tokens(
            s.tokens or token_estimate.estimate_file_tokens(s.path)
        )
        for s in m._catalog_skills
    }


def schema(m) -> list[dict[str, Any]]:
    try:
        _ensure(m)
        field: dict[str, Any] = {
            "id": "skills_ui",
            "type": "skills_ui",
            "label": "Skills",
            "project": m._project or "",
            "writable": bool(m._writable_skill_roots()),
            "skills": _skill_rows(m),
            "roles": _roles(m),
            "matrix_skills": sorted({k for items in m._skill_toggles.values() for k in items}),
            "costs": _matrix_costs(m),
            "global_hint": f"เขียนไว้ที่ {_global_home()} — ทุกโปรเจคเห็นอัตโนมัติ",
            "create_status": m._ns_status.text(),
            "autoskills": dict(_AS),
        }
    except Exception as exc:  # a failing read is shown, not raised
        return [
            {
                "title": "Skills",
                "fields": [
                    {
                        "id": "skills_error",
                        "type": "readonly",
                        "label": "อ่านรายการ skill ไม่สำเร็จ",
                        "value": str(exc)[:300],
                    }
                ],
            }
        ]
    return [
        {
            "title": "Skills · Catalog · Matrix · Auto-detect",
            "hint": "skill ใน .claude/skills/ และตำแหน่งที่ได้รับ skill แต่ละตัว — "
            "Matrix: ติ๊ก = spawn ครั้งหน้า role นั้นเห็น skill นี้ใน context "
            "(claude = นัดให้อ่าน · codex/gemini/opencode/cursor = ฝังเป็น instruction ใน AGENTS.md)",
            "fields": [field],
        }
    ]


def _global_home() -> str:
    try:
        from .. import config

        return str(config.GLOBAL_SKILLS_HOME)
    except Exception:
        return "global skills"


def get_values(m) -> dict[str, Any]:
    _ensure(m)
    matrix = {
        role: sorted(name for name, t in items.items() if t.isChecked())
        for role, items in m._skill_toggles.items()
    }
    return {"matrix": matrix}


def apply(m, ch: dict[str, Any]) -> None:
    if "matrix" not in ch:
        return
    _ensure(m)
    want = ch["matrix"] or {}
    for role, items in m._skill_toggles.items():
        on = set(want.get(role, []))
        for name, toggle in items.items():
            toggle.setChecked(name in on)
    m._dirty_views.add(_sw().VIEW_SKILL_CATALOG)


# ── autoskills (own state, model's own worker classes) ─────────────────
def _on_preview(result) -> None:
    if not getattr(result, "ok", False):
        _AS.update(state="error", message=getattr(result, "error", "") or "สแกนไม่สำเร็จ")
        return
    if not result.skills:
        if result.no_skills_for_stack:
            stack = f" — stack ที่ตรวจพบ: {', '.join(result.stack)}" if result.stack else ""
            _AS.update(state="done", message="ไม่พบ skill ที่เข้ากับ stack ของโปรเจคนี้" + stack)
        else:
            raw = (result.raw_output or "").strip() or "(ไม่มี output)"
            _AS.update(
                state="error",
                message="แปลผลลัพธ์จาก autoskills ไม่สำเร็จ (รูปแบบ output อาจเปลี่ยน) — "
                "output ดิบ: " + raw[:1500],
            )
        return
    _AS.update(
        state="preview",
        stack=list(result.stack),
        message="",
        candidates=[
            {"name": c.name, "source": c.source, "notes": c.notes, "checked": not c.notes}
            for c in result.skills
        ],
    )


def _on_install(result) -> None:
    lines = []
    if result.written:
        lines.append("ติดตั้งแล้ว: " + ", ".join(result.written))
    if result.skipped:
        lines.append("ข้าม: " + ", ".join(result.skipped))
    if result.overwritten:
        lines.append("เขียนทับ skill เดิม: " + ", ".join(result.overwritten))
    if result.overwrite_failed:
        lines.append("เขียนทับและกู้คืนไม่สำเร็จ (data loss จริง): " + ", ".join(result.overwrite_failed))
    if result.error:
        lines.append("error: " + result.error)
    bad = (not result.ok) or bool(result.overwrite_failed)
    _AS.update(
        state="error" if bad else "done",
        message="\n".join(lines) or "ไม่มีอะไรเปลี่ยนแปลง",
        candidates=[],
        reload=True,
    )


def _as_scan(m) -> None:
    if _AS["state"] in ("scanning", "installing"):
        return
    roots = m._writable_skill_roots()
    if not roots:
        _AS.update(state="error", message="ไม่มี active project ให้สแกน")
        return
    sw = _sw()
    _AS.update(state="scanning", message="กำลังสแกน stack…", candidates=[], stack=[])
    th = sw._AutoskillsPreviewThread(roots[0])
    th.resultReady.connect(_on_preview)
    sw._start_detached(th, sw._AUTOSKILLS_THREADS)


def _as_install(m, names: list[str]) -> None:
    allowed = {c["name"] for c in _AS["candidates"]}
    names = [n for n in names if n in allowed]
    roots = m._writable_skill_roots()
    if not names or not roots or _AS["state"] != "preview":
        return
    sw = _sw()
    _AS.update(state="installing", message="กำลังติดตั้ง…")
    th = sw._AutoskillsInstallThread(roots[0], names)
    th.resultReady.connect(_on_install)
    sw._start_detached(th, sw._AUTOSKILLS_THREADS)


def _delete(m, name: str) -> None:
    from .. import skill_scan

    skill = next((s for s in m._catalog_skills if s.name == name), None)
    if skill is None:
        return
    # same guard that shows the Qt delete button: only skills under the active
    # project's roots / central stores, never bundled cockpit skills
    if not skill_scan.is_writable_skill(
        skill.path, m._writable_skill_roots(), extra_dirs=m._central_skill_dirs()
    ):
        return
    if skill_scan.delete_skill(skill.path):
        m._reload_skill_catalog()
    else:
        m._ns_status.setText(f"! ลบ skill '{name}' ไม่สำเร็จ")


def act(m, name: str, args: dict[str, Any]) -> None:
    _ensure(m)
    if name == "refresh":
        if _AS["reload"]:
            _AS["reload"] = False
            m._reload_skill_catalog()
    elif name == "create":
        m._ns_name.setText(str(args.get("name", "")))
        m._ns_desc.setText(str(args.get("desc", "")))
        m._ns_instructions.setPlainText(str(args.get("instructions", "")))
        m._ns_global.setChecked(bool(args.get("is_global")))
        m._on_create_skill_clicked()  # the model's handler (validates, writes, reloads)
    elif name == "delete":
        _delete(m, str(args.get("name", "")))
    elif name == "as_scan":
        _as_scan(m)
    elif name == "as_install":
        _as_install(m, [str(n) for n in args.get("names", [])])
    elif name == "as_dismiss":
        if _AS["state"] not in ("scanning", "installing"):
            _AS.update(state="idle", message="", candidates=[], stack=[])
