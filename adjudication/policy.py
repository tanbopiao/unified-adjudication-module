"""分级闸门：绝大多数动作自动放行，敏感类别与判据命中一律转人工。

设计约束：
- ORDINARY 之外的类别（涉金钱、涉身份、涉法律承诺、不可逆）一律转人工，无例外通道；
- 判据命中即转人工，任一命中足够；
- 人工必须是少数：只有敏感类别或判据命中才升级，其余自动放行。
"""

from __future__ import annotations

from enum import Enum
from typing import List, Set

from .criteria import CriteriaEngine
from .models import Action, ActionClass, CriterionHit


class GateOutcome(Enum):
    AUTO_APPROVE = "auto_approve"   # 裁决通过，自动执行
    ESCALATE = "escalate"           # 转带外人工审批


# 默认强制转人工的敏感类别（金融类优先覆盖）
DEFAULT_ESCALATE_CLASSES: Set[ActionClass] = {
    ActionClass.FINANCIAL,
    ActionClass.IDENTITY,
    ActionClass.LEGAL,
    ActionClass.IRREVERSIBLE,
}


class GatePolicy:
    """分级闸门。escalate_classes 在部署时固定，运行期不可修改。"""

    def __init__(
        self,
        escalate_classes: Set[ActionClass] = DEFAULT_ESCALATE_CLASSES,
    ) -> None:
        self._escalate_classes: Set[ActionClass] = set(escalate_classes)

    @property
    def escalate_classes(self) -> Set[ActionClass]:
        return set(self._escalate_classes)

    def decide(
        self, action: Action, hits: List[CriterionHit]
    ) -> GateOutcome:
        # 第一优先：敏感类别硬闸，与判据无关
        if action.action_class in self._escalate_classes:
            return GateOutcome.ESCALATE
        # 第二优先：任一判据命中即转人工
        if hits:
            return GateOutcome.ESCALATE
        return GateOutcome.AUTO_APPROVE

    def config_snapshot(self) -> dict:
        return {"escalate_classes": sorted(c.value for c in self._escalate_classes)}
