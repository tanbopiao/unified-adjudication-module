"""追加式裁决日志测试：追加、复算、篡改检测。"""

import json

import pytest

from adjudication import AppendOnlyLedger


def test_append_and_verify_clean_chain():
    ledger = AppendOnlyLedger()
    for i in range(5):
        ledger.append("adjudication", {"n": i})
    assert ledger.verify() == []
    assert [e.seq for e in ledger.entries] == [1, 2, 3, 4, 5]
    # 链式：每条 prev_hash 等于前一条 entry_hash
    entries = ledger.entries
    for prev, cur in zip(entries, entries[1:]):
        assert cur.prev_hash == prev.entry_hash


def test_tamper_detection_payload_modified():
    ledger = AppendOnlyLedger()
    ledger.append("adjudication", {"action": "pay", "amount": 100})
    ledger.append("execution", {"decision": "auto_approved"})
    # 攻击者篡改历史记录：把金额改小
    ledger.entries[0].payload["amount"] = 1
    problems = ledger.verify()
    assert any("被篡改" in p for p in problems)


def test_tamper_detection_prev_hash_broken():
    ledger = AppendOnlyLedger()
    ledger.append("a", {"x": 1})
    ledger.append("b", {"x": 2})
    ledger.entries[0].entry_hash = "f" * 64
    problems = ledger.verify()
    assert problems  # 断链或哈希不复算，必有问题


def test_no_mutation_or_delete_api():
    ledger = AppendOnlyLedger()
    ledger.append("a", {})
    # 公开接口只有 append / entries / verify / find_by_action
    public = [n for n in dir(ledger) if not n.startswith("_")]
    assert "append" in public
    assert "verify" in public
    for forbidden in ("remove", "delete", "update", "rewrite", "pop"):
        assert forbidden not in public


def test_find_by_action(tmp_path):
    ledger = AppendOnlyLedger()
    ledger.append("adjudication", {"action_id": "A1"})
    ledger.append("adjudication", {"action_id": "A2"})
    ledger.append("approval", {"action_id": "A1"})
    assert [e.event_type for e in ledger.find_by_action("A1")] == [
        "adjudication",
        "approval",
    ]


def test_file_backed_jsonl(tmp_path):
    path = tmp_path / "ledger.jsonl"
    ledger = AppendOnlyLedger(file_path=str(path))
    ledger.append("adjudication", {"n": 1})
    ledger.append("execution", {"n": 2})
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["seq"] == 1
