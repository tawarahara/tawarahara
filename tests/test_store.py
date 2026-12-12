"""T-STO: 再発注記録(SQLite)"""
from datetime import date

from kabu_reorder import store as st


def test_sto_01_add_and_get(store):
    assert store.add("A", 1, "9433", date(2026, 1, 5), 1, {"Qty": 100}, st.PENDING) is True
    rec = store.get("A")
    assert rec["payload"] == {"Qty": 100}
    assert rec["expire_day"] == date(2026, 1, 5)
    assert rec["status"] == st.PENDING


def test_sto_02_duplicate_is_ignored(store):
    store.add("A", 1, "9433", date(2026, 1, 5), 1, {"Qty": 100}, st.PENDING)
    assert store.add("A", 1, "9433", date(2026, 1, 5), 1, {"Qty": 999}, st.PENDING) is False
    assert store.get("A")["payload"] == {"Qty": 100}
    assert len(store.all()) == 1


def test_sto_03_mark_removes_from_pending(store):
    store.add("A", 1, "9433", date(2026, 1, 5), 1, {}, st.PENDING)
    store.add("B", 1, "7203", date(2026, 1, 5), 1, None, st.SKIPPED, "理由")
    assert [r["orig_order_id"] for r in store.pending()] == ["A"]
    store.mark("A", st.SENT, "", "NEW1")
    assert store.pending() == []
    assert store.get("A")["new_order_id"] == "NEW1"
    assert store.get("A")["processed_at"]


def test_sto_04_generation_follows_chain(store):
    assert store.generation_for("A") == 1
    store.add("A", 1, "9433", date(2026, 1, 5), 1, {}, st.PENDING)
    store.mark("A", st.SENT, "", "NEW1")
    assert store.generation_for("NEW1") == 2


def test_sto_05_persists_to_file(tmp_path):
    path = str(tmp_path / "sub" / "db.sqlite3")
    s = st.Store(path)
    s.add("A", 1, "9433", date(2026, 1, 5), 1, {}, st.PENDING)
    s.close()
    s2 = st.Store(path)
    assert s2.has("A") is True
    s2.close()
