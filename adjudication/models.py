"""核心数据模型：动作、判据命中、裁决结果。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, Optional


class ActionClass(Enum):
    """动作敏感分级（分级闸门的依据，判据前置的一部分）。

    ORDINARY 之外的类别一律转人工，不允许自动放行。
    """

    ORDINARY = "ordinary"          # 可逆、小额、日常
    FINANCIAL = "financial"        # 涉金钱：对公转账、银企直联、信用卡、银行卡等
    IDENTITY = "identity"          # 涉身份：授权、凭据、实名操作
    LEGAL = "legal"                # 涉法律承诺：签署、申报、对外承诺
    IRREVERSIBLE = "irreversible"  # 不可逆：删除、发布、对外提交


class Decision(Enum):
    """裁决最终结果。"""

    AUTO_APPROVED = "auto_approved"      # 裁决通过，自动执行
    APPROVED_BY_HUMAN = "approved_by_human"  # 带外人工批准
    REJECTED_BY_HUMAN = "rejected_by_human"  # 带外人工否决
    DENIED_FAIL_CLOSED = "denied_fail_closed"  # 带外通道异常/超时，默认拒绝


class ApprovalDecision(Enum):
    """带外审批通道返回的人工决定。"""

    APPROVED = "approved"
    REJECTED = "rejected"


@dataclass
class CriterionHit:
    """一条判据命中记录。判据名称与命中详情在动作发生前已注册。"""

    criterion: str
    detail: str

    def to_dict(self) -> Dict[str, Any]:
        return {"criterion": self.criterion, "detail": self.detail}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CriterionHit":
        return cls(criterion=data["criterion"], detail=data["detail"])


@dataclass
class Action:
    """待裁决的动作。金额、收款方、时间等上下文必须完整，供判据校验与人工审批查看。"""

    actor: str                       # 发起方（系统/智能体标识）
    action_type: str                 # 动作类型，如 bank_transfer / deploy / publish
    action_class: ActionClass        # 敏感分级
    description: str = ""            # 人类可读描述
    amount: Optional[float] = None   # 金额（涉金钱动作必填）
    currency: str = "CNY"
    payee: Optional[str] = None      # 收款方/目标账户
    target: Optional[str] = None     # 目标系统或资产
    occurred_at: Optional[datetime] = None  # 动作发起时间
    context: Dict[str, Any] = field(default_factory=dict)
    action_id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def snapshot(self) -> Dict[str, Any]:
        """动作完整快照，随审批请求带外送达，并写入裁决日志。"""
        return {
            "action_id": self.action_id,
            "actor": self.actor,
            "action_type": self.action_type,
            "action_class": self.action_class.value,
            "description": self.description,
            "amount": self.amount,
            "currency": self.currency,
            "payee": self.payee,
            "target": self.target,
            "occurred_at": self.occurred_at.isoformat() if self.occurred_at else None,
            "context": dict(self.context),
        }
