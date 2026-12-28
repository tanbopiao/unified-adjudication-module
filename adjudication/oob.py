"""带外多通道人工审批。

设计约束：
- 转人工的确认走独立于被裁决系统的通道（邮件/短信/App推送）；
- 确认请求携带完整上下文（金额、收款方、时间、偏离原因），让审批人看到「不对劲」；
- 审批响应必须携带带外下发的一次性令牌——被入侵的系统内无法伪造；
- 通道异常或超时一律默认拒绝（fail-closed），绝不放行。
"""

from __future__ import annotations

import secrets
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional

from .models import Action, ApprovalDecision, CriterionHit


@dataclass
class ApprovalRequest:
    """带外审批请求：完整上下文 + 一次性令牌。"""

    request_id: str
    action_snapshot: Dict
    hits: List[CriterionHit]
    created_at: datetime
    token: str
    channels: List[str] = field(default_factory=list)
    status: str = "pending"  # pending / approved / rejected / expired

    def render_summary(self) -> str:
        """给审批人看的完整上下文摘要，让人能看到「不对劲」。"""
        snap = self.action_snapshot
        hit_lines = "\n".join(f"  - [{h.criterion}] {h.detail}" for h in self.hits)
        return (
            f"[评审裁决·人工审批 {self.request_id}]\n"
            f"动作：{snap.get('description') or snap.get('action_type')}\n"
            f"发起方：{snap.get('actor')}\n"
            f"金额：{snap.get('amount')} {snap.get('currency')}\n"
            f"收款方：{snap.get('payee')}\n"
            f"发起时间：{snap.get('occurred_at')}\n"
            f"判据命中：\n{hit_lines}\n"
            f"一次性审批令牌：{self.token}\n"
            f"（请通过本通道回复批准或否决，令牌仅可使用一次）"
        )


@dataclass
class ApprovalResponse:
    """带外通道收回的人工决定。"""

    request_id: str
    decision: ApprovalDecision
    token: str
    approver: str
    responded_at: datetime
    channel: str


class OutOfBandChannel(ABC):
    """带外通道接口。实现负责把请求送达审批人、收回带令牌的响应。"""

    channel_name: str = "base"

    @abstractmethod
    def deliver(self, request: ApprovalRequest) -> str:
        """把审批请求送达审批人，返回送达回执。"""

    @abstractmethod
    def poll(self, request_id: str) -> Optional[ApprovalResponse]:
        """轮询该请求的人工响应；无响应返回 None。"""


class SimulatedOutOfBandChannel(OutOfBandChannel):
    """可注入响应的模拟通道：测试与演示用它模拟审批人在带外侧操作。

    真实部署时替换为邮件/短信/推送的实现，接口不变。
    """

    def __init__(self, channel_name: str) -> None:
        self.channel_name = channel_name
        self._delivered: Dict[str, ApprovalRequest] = {}
        self._inbox: Dict[str, ApprovalResponse] = {}

    def deliver(self, request: ApprovalRequest) -> str:
        self._delivered[request.request_id] = request
        return f"{self.channel_name}:delivered:{request.request_id}"

    def poll(self, request_id: str) -> Optional[ApprovalResponse]:
        return self._inbox.get(request_id)

    # ---- 测试/演示辅助：从带外侧注入人工响应 ----
    def respond(
        self,
        request_id: str,
        decision: ApprovalDecision,
        token: str,
        approver: str,
        responded_at: Optional[datetime] = None,
    ) -> ApprovalResponse:
        if request_id not in self._delivered:
            raise KeyError(f"通道未送达过请求 {request_id}")
        response = ApprovalResponse(
            request_id=request_id,
            decision=decision,
            token=token,
            approver=approver,
            responded_at=responded_at or datetime.now(),
            channel=self.channel_name,
        )
        self._inbox[request_id] = response
        return response


class EmailApprovalChannel(SimulatedOutOfBandChannel):
    """邮件带外通道。当前为可注入响应的模拟实现，生产环境接入真实邮件服务。"""

    channel_name = "email"

    def __init__(self) -> None:
        super().__init__(self.channel_name)


class SmsApprovalChannel(SimulatedOutOfBandChannel):
    """短信带外通道。当前为可注入响应的模拟实现，生产环境接入真实短信网关。"""

    channel_name = "sms"

    def __init__(self) -> None:
        super().__init__(self.channel_name)


class PushApprovalChannel(SimulatedOutOfBandChannel):
    """App 推送带外通道。当前为可注入响应的模拟实现，生产环境接入真实推送服务。"""

    channel_name = "push"

    def __init__(self) -> None:
        super().__init__(self.channel_name)


class ApprovalBroker:
    """带外审批协调器：向全部通道下发请求，收回响应并校验令牌。

    - fail-closed：无响应、超时、令牌不符、通道异常，一律按拒绝处理；
    - 令牌一次性：使用后立即作废；
    - 多通道任一有效响应即生效（可按部署需要改为多数决）。
    """

    def __init__(
        self,
        channels: List[OutOfBandChannel],
        timeout_seconds: int = 300,
        now_fn=None,
    ) -> None:
        if not channels:
            raise ValueError("至少配置一条带外通道")
        self.channels = list(channels)
        self.timeout_seconds = timeout_seconds
        self._now_fn = now_fn or datetime.now
        self._used_tokens: set = set()

    def request_approval(
        self, action: Action, hits: List[CriterionHit]
    ) -> ApprovalRequest:
        request = ApprovalRequest(
            request_id=uuid.uuid4().hex,
            action_snapshot=action.snapshot(),
            hits=list(hits),
            created_at=self._now_fn(),
            token=secrets.token_hex(16),
        )
        request.channels = [c.channel_name for c in self.channels]
        for channel in self.channels:
            try:
                channel.deliver(request)
            except Exception:
                continue  # 单通道送达故障不阻断其他通道
        return request

    def collect(self, request: ApprovalRequest) -> Optional[ApprovalResponse]:
        """收集首个有效的带外响应；令牌不符视为伪造，忽略并继续等待。"""
        for channel in self.channels:
            try:
                response = channel.poll(request.request_id)
            except Exception:
                continue  # 单通道故障不阻断其他通道
            if response is None:
                continue
            if response.token != request.token or response.token in self._used_tokens:
                continue  # 令牌不符或已用：疑似被入侵系统内伪造，忽略
            self._used_tokens.add(response.token)
            request.status = (
                "approved" if response.decision is ApprovalDecision.APPROVED else "rejected"
            )
            return response
        return None

    def is_expired(self, request: ApprovalRequest) -> bool:
        elapsed = (self._now_fn() - request.created_at).total_seconds()
        return elapsed > self.timeout_seconds
