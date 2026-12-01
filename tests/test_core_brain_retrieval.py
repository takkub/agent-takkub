"""core.brain.retrieval — RetrievalEngine ranking: bm25 + scope match +
recency + confidence + importance, deterministic given a fixed `now`
(epic #309, Phase 7b)."""

from __future__ import annotations

import pytest

from agent_takkub.core.brain.retrieval import RetrievalEngine
from agent_takkub.core.brain.store import BrainStore
from agent_takkub.core.models.memory import (
    Confidence,
    MemoryKind,
    MemoryRecord,
    Scope,
    Trust,
)

_NOW = 1_755_000_000.0
_DAY = 86400.0


@pytest.fixture
def store(tmp_path, monkeypatch):
    import agent_takkub.config as config

    monkeypatch.setattr(config, "RUNTIME_DIR", tmp_path)
    return BrainStore("demo")


def _rec(**kwargs) -> MemoryRecord:
    defaults = dict(
        id=kwargs.pop("id", "r"),
        kind=MemoryKind.PROJECT,
        content="x",
        created_at=_NOW,
    )
    defaults.update(kwargs)
    return MemoryRecord(**defaults)


def test_recall_on_empty_store_returns_nothing(store):
    engine = RetrievalEngine(store)
    assert engine.recall("anything", scope=Scope.PROJECT, now=_NOW) == []


def test_bm25_relevant_record_outranks_irrelevant_one(store):
    store.append_event(
        _rec(id="a", content="backend uses codex as its default provider", created_at=_NOW)
    )
    store.append_event(_rec(id="b", content="database migrations run via alembic", created_at=_NOW))
    engine = RetrievalEngine(store)
    ranked = engine.recall("codex provider", scope=Scope.PROJECT, now=_NOW)
    assert next(r.id for r in ranked) == "a"


def test_scope_match_breaks_a_bm25_tie(store):
    # Both records match the query identically, so scope match is the only
    # signal left that can separate them.
    store.append_event(_rec(id="a", content="same wording here", scope=Scope.AGENT))
    store.append_event(_rec(id="b", content="same wording here", scope=Scope.PROJECT))
    engine = RetrievalEngine(store)
    ranked = engine.recall("same wording here", scope=Scope.PROJECT, now=_NOW)
    assert [r.id for r in ranked] == ["b", "a"]


def test_record_with_no_query_overlap_is_not_returned(store):
    """#333: the non-query signals (scope+recency+confidence+trust) sum to
    1.4, above `_W_BM25` at full scale, so a record that matches nothing used
    to be returned anyway — recent+trusted beat relevant."""
    store.append_event(
        _rec(
            id="fresh",
            content="unrelated text one",
            scope=Scope.PROJECT,
            trust=Trust.COCKPIT_MEASURED,
            confidence=Confidence.HIGH,
        )
    )
    engine = RetrievalEngine(store)
    assert engine.recall("zzz-no-match", scope=Scope.PROJECT, now=_NOW) == []


def test_match_on_a_single_query_token_is_below_the_coverage_floor(store):
    """The measured failure mode: on a small store one rare token carries a
    high idf, so a record whose ONLY overlap with an 8-token query was the
    word "the" scored higher than a genuine multi-term match."""
    store.append_event(_rec(id="stopword", content="resolved the merge conflict"))
    store.append_event(_rec(id="real", content="add pagination to the users table endpoint"))
    engine = RetrievalEngine(store)
    ranked = engine.recall(
        "add pagination to the users table api endpoint", scope=Scope.PROJECT, now=_NOW
    )
    assert [r.id for r in ranked] == ["real"]


def test_blank_query_ranks_nothing(store):
    store.append_event(_rec(id="a", content="some content here"))
    engine = RetrievalEngine(store)
    assert engine.recall("   ", scope=Scope.PROJECT, now=_NOW) == []


def test_broader_query_coverage_outranks_a_higher_raw_bm25_score(store):
    """Ranking is coverage-weighted: matching more of what was asked beats
    matching one term very strongly (the old `bm25 / max(bm25)` rescaled the
    best raw hit to 1.0 however narrow it was)."""
    store.append_event(_rec(id="narrow", content="alembic alembic alembic alembic"))
    store.append_event(_rec(id="broad", content="alembic database migrations for the backend"))
    engine = RetrievalEngine(store)
    ranked = engine.recall("alembic database migrations backend", scope=Scope.PROJECT, now=_NOW)
    assert next(r.id for r in ranked) == "broad"


def test_recency_prefers_the_newer_record_on_a_bm25_tie(store):
    store.append_event(_rec(id="old", content="same wording here", created_at=_NOW - 60 * _DAY))
    store.append_event(_rec(id="new", content="same wording here", created_at=_NOW - 1 * _DAY))
    engine = RetrievalEngine(store)
    ranked = engine.recall("wording", scope=Scope.PROJECT, now=_NOW)
    assert [r.id for r in ranked] == ["new", "old"]


def test_higher_trust_and_confidence_outranks_lower_on_a_bm25_tie(store):
    store.append_event(
        _rec(
            id="weak",
            content="shared wording token",
            trust=Trust.EXTERNAL_UNTRUSTED,
            confidence=Confidence.LOW,
        )
    )
    store.append_event(
        _rec(
            id="strong",
            content="shared wording token",
            trust=Trust.COCKPIT_MEASURED,
            confidence=Confidence.HIGH,
        )
    )
    engine = RetrievalEngine(store)
    ranked = engine.recall("wording", scope=Scope.PROJECT, now=_NOW)
    assert [r.id for r in ranked] == ["strong", "weak"]


def test_budget_tokens_trims_but_always_keeps_the_top_hit(store):
    long_content = "matching keyword " + ("filler word " * 200)
    store.append_event(_rec(id="a", content=long_content))
    store.append_event(_rec(id="b", content="matching keyword short"))
    engine = RetrievalEngine(store)
    ranked = engine.recall("matching keyword", scope=Scope.PROJECT, budget_tokens=1, now=_NOW)
    assert len(ranked) == 1


def test_zero_budget_returns_nothing(store):
    store.append_event(_rec(id="a", content="matching keyword"))
    engine = RetrievalEngine(store)
    assert engine.recall("matching", scope=Scope.PROJECT, budget_tokens=0, now=_NOW) == []


def test_recall_is_deterministic_across_repeated_calls(store):
    for i in range(5):
        store.append_event(_rec(id=f"r{i}", content=f"fact number {i} about the project"))
    engine = RetrievalEngine(store)
    first = [r.id for r in engine.recall("project fact", scope=Scope.PROJECT, now=_NOW)]
    second = [r.id for r in engine.recall("project fact", scope=Scope.PROJECT, now=_NOW)]
    assert first == second


# ---- #1074: a long multi-topic task is not a search query -------------------

_LONG_TASK = """[scope: normal] งาน backend รอบนี้มี 3 เรื่อง ทำตามลำดับ แล้วรายงาน STATUS / CHANGED / EVIDENCE / REMAINING
ทดสอบของจริงว่าสิ่งที่แก้ทำงานถูก รันจริง เปิดดูจริง เรียกฟังก์ชันจริง ไม่ต้องเขียนไฟล์เทสใหม่ ถ้าไฟล์ที่แตะมีเทสอยู่แล้วให้รัน targeted เฉพาะไฟล์นั้น
1. ผู้ใช้ถูกเด้งออกจากระบบกลางงาน: the auth session timeout fires after 15 minutes because the refresh token rotation is skipped when the access token is still valid
2. หน้ารายงานค้างตอนคนใช้เยอะ: database connection pool exhausted under load, pgbouncer pool size 20 with prisma opening one connection per request
3. พนักงานระดับ supervisor ต้องอนุมัติถอนเงินเกิน 50000 บาทได้ แต่ตอนนี้ permission rule ปฏิเสธ withdraw approval เพราะ role guard เช็คแค่ admin
ข้อห้าม: ห้าม commit ห้าม push ห้ามแตะ frontend ห้ามรัน full suite ตอนเครื่องไม่ว่าง
เกณฑ์รับงาน: existing tests pass, report changed behavior and remaining limitations, attach reproducible commands
"""

_GIANT = " ".join(
    f"STATUS เสร็จ รอบ {i} ทดสอบของจริง รันจริง รายงาน CHANGED EVIDENCE REMAINING ห้าม commit ห้าม push "
    f"ระบบ ผู้ใช้ หน้า รายงาน พนักงาน ถอนเงิน เครื่อง ไฟล์ เทส existing tests pass report changed behavior "
    f"the after because when is with one per request under load size role admin deploy build image tag{i}"
    for i in range(40)
)


def _long_task_store(store) -> None:
    store.append_event(
        _rec(
            id="auth",
            content="backend done — STATUS: เสร็จ ผู้ใช้ถูกเด้งออกจากระบบกลางงาน: the auth session "
            "timeout fires after 15 minutes because the refresh token rotation is skipped when "
            "the access token is still valid. แก้ให้ rotation ทำงานทุกครั้งที่ refresh แล้ว "
            "ทดสอบด้วยบัญชีจริง ไม่เด้งออกอีกใน 40 นาที",
        )
    )
    store.append_event(
        _rec(
            id="pool",
            content="devops done — STATUS: เสร็จ หน้ารายงานค้างตอนคนใช้เยอะ: database connection "
            "pool exhausted under load, pgbouncer pool size 20 with prisma opening one connection "
            "per request. ปรับ connection_limit เป็น 5 ต่อ instance แล้ววัดซ้ำ ไม่ค้างที่ 200 "
            "concurrent",
        )
    )
    store.append_event(
        _rec(
            id="perm",
            content="backend done — STATUS: เสร็จ พนักงานระดับ supervisor ต้องอนุมัติถอนเงินเกิน "
            "50000 บาทได้ permission rule ปฏิเสธ withdraw approval เพราะ role guard เช็คแค่ "
            "admin. เพิ่ม supervisor ใน guard แล้วทดสอบอนุมัติ 60000 บาทผ่าน",
        )
    )
    store.append_event(
        _rec(
            id="unrelated",
            content="designer done — STATUS: เสร็จ sticker pack thumbnails are rendered at 240px "
            "with a transparent background for the LINE store listing; ตรวจขอบภาพแล้วไม่มีรอยหยัก "
            "ส่งไฟล์ png ครบ 40 ชิ้นพร้อม tab icon และ main image",
            trust=Trust.COCKPIT_MEASURED,
            confidence=Confidence.HIGH,
        )
    )
    store.append_event(_rec(id="giant", content=_GIANT))


def test_long_multi_topic_task_recalls_the_short_records_it_mentions(store):
    """#1074: against a few-hundred-token task, "fraction of the QUERY a
    record contains" can only be reached by the longest records, so a short
    record stating exactly what the task mentions was never eligible."""
    _long_task_store(store)
    ranked = RetrievalEngine(store).recall(_LONG_TASK, scope=Scope.PROJECT, now=_NOW)
    assert {"auth", "pool", "perm"} <= {r.id for r in ranked}


def test_long_task_does_not_return_the_longest_record_for_its_boilerplate(store):
    """#1074, measured on two production stores: the same 2-4 giant reports
    (2-3k tokens) came back for 109 of 150 tasks because they contain every
    common word a task is written with."""
    _long_task_store(store)
    ids = [r.id for r in RetrievalEngine(store).recall(_LONG_TASK, scope=Scope.PROJECT, now=_NOW)]
    assert "giant" not in ids
    assert "unrelated" not in ids


def test_long_task_about_nothing_in_the_store_recalls_nothing(store):
    """#333 must hold for long queries too: recent + high-trust is not
    relevance."""
    _long_task_store(store)
    task = _LONG_TASK.split("\n1. ")[0] + "\n" + _LONG_TASK.split("ข้อห้าม")[1]
    task += "\nออกแบบโลโก้ใหม่ให้ร้านกาแฟ สีน้ำตาลอ่อน ตัวอักษรโค้งมน ส่งไฟล์ svg และ png ขนาด 512" * 2
    assert RetrievalEngine(store).recall(task, scope=Scope.PROJECT, now=_NOW) == []


def test_single_topic_query_keeps_the_short_query_ranking(store):
    """The long-query measure starts above `_LONG_QUERY_TOKENS`; below it the
    #333 coverage floor and ranking are unchanged."""
    _long_task_store(store)
    ranked = RetrievalEngine(store).recall(
        "database connection pool exhausted", scope=Scope.PROJECT, now=_NOW
    )
    assert next(r.id for r in ranked) == "pool"
    assert "unrelated" not in {r.id for r in ranked}
