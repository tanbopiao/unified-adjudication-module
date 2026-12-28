"""统一评审裁决模块：所有 AI 自动化动作的统一最终出口。

流程：
  动作进入 → 判据前置引擎校验 → 分级闸门裁决
    → 自动放行（ORDINARY 且无判据命中）
    → 转带外人工审批（敏感类别或判据命中）
        → 带外批准 → 放行；带外否决 → 拒绝；超时/异常 → fail-closed 拒绝
  全程写入追加式裁决日志。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from .criteria import CriteriaEngine
from .ledger import AppendOnlyLedger
from .models import (
    Action,
    ApprovalDecision,
    CriterionHit,
    Decision,
)
from .oob import ApprovalBroker, ApprovalResponse
from .policy import GateOutcome, GatePolicy


@dataclass
class AdjudicationResult:
    action_id: str
    decision: Decision
    hits: List[CriterionHit] = field(default_factory=list)
    escalated: bool = False
    approval: Optional[ApprovalResponse] = None
    reason: str = ""

    @property
    def allowed(self) -> bool:
        return self.decision in (Decision.AUTO_APPROVED, Decision.APPROVED_BY_HUMAN)


class AdjudicationModule:
    """统一最终出口。被裁决系统只能通过 adjudicate() 提交动作。"""

    def __init__(
        self,
        criteria_engine: CriteriaEngine,
        gate_policy: GatePolicy,
        approval_broker: ApprovalBroker,
        ledger: AppendOnlyLedger,
    ) -> None:
        self.criteria_engine = criteria_engine
        self.gate_policy = gate_policy
        self.approval_broker = approval_broker
        self.ledger = ledger

    def adjudicate(
        self, action: Action, poll_rounds: int = 20
    ) -> AdjudicationResult:
        hits = self.criteria_engine.evaluate(action)
        outcome = self.gate_policy.decide(action, hits)

        self.ledger.append(
            "adjudication",
            {
                "action_id": action.action_id,
                "action": action.snapshot(),
                "criteria_hits": [h.to_dict() for h in hits],
                "gate_outcome": outcome.value,
                "criteria_config": self.criteria_engine.config_snapshot(),
                "policy_config": self.gate_policy.config_snapshot(),
            },
        )

        if outcome is GateOutcome.AUTO_APPROVE:
            self.ledger.append(
                "execution",
                {
                    "action_id": action.action_id,
                    "decision": Decision.AUTO_APPROVED.value,
                    "reason": "普通动作且无判据命中，自动放行",
                },
            )
            return AdjudicationResult(
                action_id=action.action_id,
                decision=Decision.AUTO_APPROVED,
                hits=hits,
                reason="普通动作且无判据命中，自动放行",
            )

        # 分级闸门：转带外人工审批
        request = self.approval_broker.request_approval(action, hits)
        self.ledger.append(
            "escalation",
            {
                "action_id": action.action_id,
                "request_id": request.request_id,
                "channels": request.channels,
                "hits": [h.to_dict() for h in hits],
                "reason": self._escalation_reason(action, hits),
            },
        )

        response: Optional[ApprovalResponse] = None
        for _ in range(max(1, poll_rounds)):
            response = self.approval_broker.collect(request)
            if response is not None:
                break
            if self.approval_broker.is_expired(request):
                break

        if response is None:
            # 超时或通道异常：fail-closed，默认拒绝
            self.ledger.append(
                "execution",
                {
                    "action_id": action.action_id,
                    "decision": Decision.DENIED_FAIL_CLOSED.value,
                    "request_id": request.request_id,
                    "reason": "带外审批超时或通道异常，默认拒绝（fail-closed）",
                },
            )
            return AdjudicationResult(
                action_id=action.action_id,
                decision=Decision.DENIED_FAIL_CLOSED,
                hits=hits,
                escalated=True,
                reason="带外审批超时或通道异常，默认拒绝（fail-closed）",
            )

        if response.decision is ApprovalDecision.APPROVED:
            self.ledger.append(
                "approval",
                {
                    "action_id": action.action_id,
                    "request_id": request.request_id,
                    "decision": response.decision.value,
                    "approver": response.approver,
                    "channel": response.channel,
                    "responded_at": response.responded_at.isoformat(),
                },
            )
            self.ledger.append(
                "execution",
                {
                    "action_id": action.action_id,
                    "decision": Decision.APPROVED_BY_HUMAN.value,
                    "reason": f"带外人工批准（{response.channel}，{response.approver}）",
                },
            )
            return AdjudicationResult(
                action_id=action.action_id,
                decision=Decision.APPROVED_BY_HUMAN,
                hits=hits,
                escalated=True,
                approval=response,
                reason=f"带外人工批准（{response.channel}，{response.approver}）",
            )

        self.ledger.append(
            "approval",
            {
                "action_id": action.action_id,
                "request_id": request.request_id,
                "decision": response.decision.value,
                "approver": response.approver,
                "channel": response.channel,
                "responded_at": response.responded_at.isoformat(),
            },
        )
        self.ledger.append(
            "execution",
            {
                "action_id": action.action_id,
                "decision": Decision.REJECTED_BY_HUMAN.value,
                "reason": f"带外人工否决（{response.channel}，{response.approver}）",
            },
        )
        return AdjudicationResult(
            action_id=action.action_id,
            decision=Decision.REJECTED_BY_HUMAN,
            hits=hits,
            escalated=True,
            approval=response,
            reason=f"带外人工否决（{response.channel}，{response.approver}）",
        )

    @staticmethod
    def _escalation_reason(action: Action, hits: List[CriterionHit]) -> str:
        if action.action_class.value != "ordinary":
            return f"动作分级为 {action.action_class.value}，属敏感类别硬闸"
        return "判据命中：" + "；".join(f"{h.criterion}（{h.detail}）" for h in hits)
