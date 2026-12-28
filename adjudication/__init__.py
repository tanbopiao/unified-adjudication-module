"""统一评审裁决模块（Unified Adjudication Module）

AI 攻击防御架构 v0.3 治理层核心执行组件：
所有 AI 自动化动作的统一最终出口。

设计要点：
1. 判据前置   —— criteria.CriteriaEngine，判据在动作发生前注册，裁决时不接受临场注入
2. 分级闸门   —— policy.GatePolicy，敏感类别一律转人工，其余判据命中即转人工
3. 带外多通道人工审批 —— oob.ApprovalBroker，确认走独立通道，带一次性令牌，被裁决系统无法伪造
4. 裁决模块自身防篡改 —— ledger.AppendOnlyLedger，哈希链追加式留痕，可复算、可发现篡改
"""

from .models import (
    Action,
    ActionClass,
    ApprovalDecision,
    CriterionHit,
    Decision,
)
from .criteria import (
    AmountBaselineCriterion,
    BusinessHoursCriterion,
    CriteriaEngine,
    NewPayeeCriterion,
    PayeeWhitelistCriterion,
    SensitiveTargetCriterion,
)
from .policy import GateOutcome, GatePolicy
from .oob import (
    ApprovalBroker,
    ApprovalRequest,
    EmailApprovalChannel,
    OutOfBandChannel,
    PushApprovalChannel,
    SimulatedOutOfBandChannel,
    SmsApprovalChannel,
)
from .ledger import AppendOnlyLedger
from .module import AdjudicationModule, AdjudicationResult

__version__ = "0.1.0"

__all__ = [
    "Action",
    "ActionClass",
    "ApprovalDecision",
    "CriterionHit",
    "Decision",
    "AmountBaselineCriterion",
    "BusinessHoursCriterion",
    "CriteriaEngine",
    "NewPayeeCriterion",
    "PayeeWhitelistCriterion",
    "SensitiveTargetCriterion",
    "GateOutcome",
    "GatePolicy",
    "ApprovalBroker",
    "ApprovalRequest",
    "EmailApprovalChannel",
    "OutOfBandChannel",
    "PushApprovalChannel",
    "SimulatedOutOfBandChannel",
    "SmsApprovalChannel",
    "AppendOnlyLedger",
    "AdjudicationModule",
    "AdjudicationResult",
]
