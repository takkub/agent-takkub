"""Desktop toast text: what the owner reads in the corner of the screen."""

from agent_takkub import desktop_toast as dt


def test_report_boilerplate_is_dropped():
    note = "[task 270a5db3] STATUS: done (ยังไม่ commit). แก้ปุ่มบันทึกแล้ว. รันเทสผ่าน"
    assert dt.summarize(note) == "แก้ปุ่มบันทึกแล้ว"
    assert dt.summarize("[backend done] STATUS: PARTIAL — ยังขาด macOS") == "ยังไม่ครบ: ยังขาด macOS"
    assert dt.summarize("CHANGED: a.py\nEVIDENCE: 3 passed") == "EVIDENCE: 3 passed"
    assert dt.summarize("") == "ไม่มีรายละเอียดในรายงาน"


def test_long_note_is_cut_at_a_word_boundary():
    out = dt.summarize("word " * 60)
    assert len(out) <= 140 and out.endswith("word…")


def test_done_toast_names_project_role_and_outcome():
    ok = dt.done_toast("shop", "backend", "เสร็จ", runtime="claude · sonnet")
    assert (ok.title, ok.body, ok.warning) == (
        "shop · Backend ทำงานเสร็จ",
        "เสร็จ\nclaude · sonnet",
        False,
    )
    bad = dt.done_toast("shop", "qa#2", "พัง", failed=True)
    assert bad.warning and bad.title.endswith("#2 ทำไม่สำเร็จ")


def test_windows_balloon_limits_hold():
    toast = dt.lead_unavailable_toast("p" * 90, "r " * 300, runtime="claude · opus")
    assert len(toast.title) <= 63 and toast.title.endswith(" · Lead ไม่ตอบสนอง")
    assert len(toast.body) <= 255 and toast.body.endswith("claude · opus")


def test_dev_and_prod_have_different_ids():
    assert dt.app_identity(True)[0] != dt.app_identity(False)[0]
    assert dt.app_identity(True)[1] == "agent-takkub [dev]"
