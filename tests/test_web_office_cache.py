"""The 3D office is built on the Qt thread on every state push: it must not
read files there (user-reported freeze entering the 3D view)."""

import threading
import types

from agent_takkub import web_office
from agent_takkub.web_office_actions import OfficeCommands


def test_build_office_loads_team_off_the_calling_thread_and_caches(monkeypatch):
    done = threading.Event()
    threads = []

    def positions(project):
        threads.append(threading.current_thread())
        done.set()
        return [{"role": "lead"}]

    monkeypatch.setattr(web_office, "positions", positions)
    monkeypatch.setattr(web_office, "_load_ledger", lambda project: web_office._EMPTY_LEDGER)
    monkeypatch.setattr(web_office, "_cache", {})
    monkeypatch.setattr(web_office, "_inflight", set())
    tab = types.SimpleNamespace(project_name="p", lead_pane=None, teammate_panes={})

    def build():
        return web_office.build_office(types.SimpleNamespace(), tab, {}, {})["positions"]

    build()
    assert done.wait(5)
    while web_office._inflight:
        done.wait(0.01)
    assert build() == [{"role": "lead"}]
    assert len(threads) == 1
    assert threads[0] is not threading.current_thread()

    web_office.invalidate()
    done.clear()
    assert build() == [{"role": "lead"}]  # old list while re-reading
    assert done.wait(5)


def test_office_commands_meant_for_another_project_are_refused(monkeypatch):
    sent, saved, toasts = [], [], []
    pane = types.SimpleNamespace(session=types.SimpleNamespace(is_alive=True))
    orch = types.SimpleNamespace(send=lambda *a, **k: (sent.append(k["project"]), (True, ""))[1])
    host = OfficeCommands()
    host._mw = types.SimpleNamespace(_active_project_name=lambda: "b", orch=orch)
    host._pane = lambda role: pane
    host.toast = toasts.append
    host._apply_slot = lambda: None
    monkeypatch.setattr(web_office, "save_look", lambda project, look: saved.append(project))
    monkeypatch.setattr(web_office, "look_of", lambda project: web_office.clean_look({}))

    for stale in ({"project": "a"}, {}):
        host.cmd_officeSay({"role": "lead", "text": "hi", **stale})
        host.cmd_officeLook(stale)
        host.cmd_officePipCorner({"corner": 1, **stale})
    assert sent == [] and saved == [] and len(toasts) == 2

    host.cmd_officeSay({"role": "lead", "text": "hi", "project": "b"})
    host.cmd_officeLook({"project": "b"})
    assert sent == ["b"] and saved == ["b"]
