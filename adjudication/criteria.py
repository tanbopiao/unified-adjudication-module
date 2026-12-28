"""判据前置引擎：判据在动作发生前注册，裁决时只做机器校验。

设计约束：
- 裁决依据是动作发生前就写好的明确判据，可机器校验；
- 不靠模型临场自由心证，防止裁决模块被喂假上下文后照样放行；
- 引擎只评估已注册判据，裁决时无法注入新判据。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, time
from typing import Any, Dict, List, Optional

from .models import Action, CriterionHit


class Criterion(ABC):
    """单条判据。name 即判据标识，配置在部署时固定。"""

    name: str = "base"

    @abstractmethod
    def evaluate(self, action: Action) -> Optional[CriterionHit]:
        """命中返回 CriterionHit，未命中返回 None。"""


class BusinessHoursCriterion(Criterion):
    """业务时段判据：动作发起时间不在配置的业务时段内即命中。"""

    name = "business_hours"

    def __init__(self, start: str = "08:00", end: str = "20:00") -> None:
        self.start = time.fromisoformat(start)
        self.end = time.fromisoformat(end)

    def evaluate(self, action: Action) -> Optional[CriterionHit]:
        at = action.occurred_at
        if at is None:
            return CriterionHit(self.name, "动作缺少发起时间，无法确认处于业务时段")
        if not (self.start <= at.time() <= self.end):
            return CriterionHit(
                self.name,
                f"发起时间 {at.isoformat()} 不在业务时段 {self.start}-{self.end} 内",
            )
        return None


class PayeeWhitelistCriterion(Criterion):
    """收款方白名单判据：收款方不在白名单即命中。"""

    name = "payee_whitelist"

    def __init__(self, whitelist: List[str]) -> None:
        self.whitelist = set(whitelist)

    def evaluate(self, action: Action) -> Optional[CriterionHit]:
        if action.payee is None:
            return None
        if action.payee not in self.whitelist:
            return CriterionHit(
                self.name, f"收款方「{action.payee}」不在白名单内"
            )
        return None


class NewPayeeCriterion(Criterion):
    """收款方新旧判据：收款方不在历史往来记录中即命中（与白名单独立）。"""

    name = "new_payee"

    def __init__(self, known_payees: List[str]) -> None:
        self.known_payees = set(known_payees)

    def evaluate(self, action: Action) -> Optional[CriterionHit]:
        if action.payee is None:
            return None
        if action.payee not in self.known_payees:
            return CriterionHit(
                self.name, f"收款方「{action.payee}」无历史往来记录"
            )
        return None


class AmountBaselineCriterion(Criterion):
    """金额基线判据：金额偏离基线超过配置比例，或超过硬上限，即命中。"""

    name = "amount_baseline"

    def __init__(
        self,
        baseline_mean: float,
        max_deviation_ratio: float = 3.0,
        hard_limit: Optional[float] = None,
    ) -> None:
        if baseline_mean <= 0:
            raise ValueError("baseline_mean 必须为正数")
        self.baseline_mean = baseline_mean
        self.max_deviation_ratio = max_deviation_ratio
        self.hard_limit = hard_limit

    def evaluate(self, action: Action) -> Optional[CriterionHit]:
        if action.amount is None:
            return None
        upper = self.baseline_mean * (1 + self.max_deviation_ratio)
        if self.hard_limit is not None and action.amount > self.hard_limit:
            return CriterionHit(
                self.name,
                f"金额 {action.amount} 超过硬上限 {self.hard_limit}",
            )
        if action.amount > upper:
            return CriterionHit(
                self.name,
                f"金额 {action.amount} 超出基线 {self.baseline_mean} 的"
                f" {self.max_deviation_ratio} 倍偏离上限 {upper:.2f}",
            )
        return None


class SensitiveTargetCriterion(Criterion):
    """目标系统敏感级判据：目标命中敏感清单即命中。"""

    name = "sensitive_target"

    def __init__(self, sensitive_targets: List[str]) -> None:
        self.sensitive_targets = list(sensitive_targets)

    def evaluate(self, action: Action) -> Optional[CriterionHit]:
        if action.target is None:
            return None
        for pattern in self.sensitive_targets:
            if pattern in action.target:
                return CriterionHit(
                    self.name,
                    f"目标「{action.target}」命中敏感清单规则「{pattern}」",
                )
        return None


class CriteriaEngine:
    """判据引擎：部署时注册判据，裁决时只读评估。

    register 之后的判据清单不可在裁决路径上修改（无运行时注入接口）。
    """

    def __init__(self, criteria: Optional[List[Criterion]] = None) -> None:
        self._criteria: List[Criterion] = []
        for c in criteria or []:
            self.register(c)

    def register(self, criterion: Criterion) -> None:
        names = [c.name for c in self._criteria]
        if criterion.name in names:
            raise ValueError(f"判据 {criterion.name} 已注册，不可重复注册")
        self._criteria.append(criterion)

    @property
    def registered_names(self) -> List[str]:
        return [c.name for c in self._criteria]

    def evaluate(self, action: Action) -> List[CriterionHit]:
        hits: List[CriterionHit] = []
        for criterion in self._criteria:
            hit = criterion.evaluate(action)
            if hit is not None:
                hits.append(hit)
        return hits

    def config_snapshot(self) -> Dict[str, Any]:
        """判据清单快照，写入裁决日志供事后复算。"""
        return {"registered": self.registered_names}
