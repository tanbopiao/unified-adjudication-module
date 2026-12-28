"""追加式裁决日志：哈希链留痕，可复算、可发现篡改。

设计约束：
- 裁决记录不可篡改：每条记录含前一条的哈希，改动任何历史条目都会断链；
- 只提供追加接口，不提供修改/删除接口；
- 事后可完整复算攻击链，为追责与规则回灌提供依据。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional


def _canonical(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)


@dataclass
class LedgerEntry:
    seq: int
    timestamp: str
    event_type: str          # adjudication / escalation / approval / execution
    payload: Dict[str, Any]
    prev_hash: str
    entry_hash: str = ""

    def compute_hash(self) -> str:
        body = _canonical(
            {
                "seq": self.seq,
                "timestamp": self.timestamp,
                "event_type": self.event_type,
                "payload": self.payload,
                "prev_hash": self.prev_hash,
            }
        )
        return hashlib.sha256(body.encode("utf-8")).hexdigest()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "seq": self.seq,
            "timestamp": self.timestamp,
            "event_type": self.event_type,
            "payload": self.payload,
            "prev_hash": self.prev_hash,
            "entry_hash": self.entry_hash,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "LedgerEntry":
        return cls(
            seq=data["seq"],
            timestamp=data["timestamp"],
            event_type=data["event_type"],
            payload=data["payload"],
            prev_hash=data["prev_hash"],
            entry_hash=data["entry_hash"],
        )


GENESIS_HASH = "0" * 64


class AppendOnlyLedger:
    """内存版哈希链账本；可选文件落盘（JSONL 追加写）。"""

    def __init__(self, file_path: Optional[str] = None) -> None:
        self._entries: List[LedgerEntry] = []
        self._file_path = file_path

    def append(self, event_type: str, payload: Dict[str, Any],
               timestamp: Optional[datetime] = None) -> LedgerEntry:
        prev_hash = self._entries[-1].entry_hash if self._entries else GENESIS_HASH
        entry = LedgerEntry(
            seq=len(self._entries) + 1,
            timestamp=(timestamp or datetime.now()).isoformat(),
            event_type=event_type,
            payload=payload,
            prev_hash=prev_hash,
        )
        entry.entry_hash = entry.compute_hash()
        self._entries.append(entry)
        if self._file_path:
            with open(self._file_path, "a", encoding="utf-8") as f:
                f.write(_canonical(entry.to_dict()) + "\n")
        return entry

    @property
    def entries(self) -> List[LedgerEntry]:
        return list(self._entries)

    def verify(self) -> List[str]:
        """复算整条链，返回发现的问题列表；空列表表示链完整。"""
        problems: List[str] = []
        prev_hash = GENESIS_HASH
        for entry in self._entries:
            if entry.prev_hash != prev_hash:
                problems.append(
                    f"第 {entry.seq} 条 prev_hash 断链：期望 {prev_hash[:12]}…，"
                    f"实际 {entry.prev_hash[:12]}…"
                )
            if entry.entry_hash != entry.compute_hash():
                problems.append(f"第 {entry.seq} 条内容被篡改，哈希不复算")
            prev_hash = entry.entry_hash
        return problems

    def find_by_action(self, action_id: str) -> List[LedgerEntry]:
        return [
            e for e in self._entries if e.payload.get("action_id") == action_id
        ]
