"""带外审批通道测试：令牌校验、伪造拒绝、fail-closed。"""

from datetime import datetime, timedelta

import pytest

from adjudication import (
    Action,
    ActionClass,
    ApprovalBroker,
    ApprovalDecision,
    EmailApprovalChannel,
    OutOfBandChannel,
    SimulatedOutOfBandChannel,
    SmsApprovalChannel,
)


def make_action():
    return Action(
        actor="erp-bot",
        action_type="bank_transfer",
        action_class=ActionClass.FINANCIAL,
        amount=880000.0,
        payee="陌生账户",
        occurred_at=datetime(2026, 12, 28, 2, 30),
        description="对公转账",
    )


def test_broker_requires_at_least_one_channel():
    with pytest.raises(ValueError):
        ApprovalBroker(channels=[])


def test_request_delivered_to_all_channels():
    email = SimulatedOutOfBandChannel("email")
    sms = SimulatedOutOfBandChannel("sms")
    broker = ApprovalBroker(channels=[email, sms])
    request = broker.request_approval(make_action(), [])
    assert email.poll(request.request_id) is None  # 已送达但尚无响应
    assert request.channels == ["email", "sms"]
    # 请求摘要包含完整上下文与令牌
    summary = request.render_summary()
    for fragment in ("金额", "收款方", "发起时间", "判据命中", "令牌"):
        assert fragment in summary


def test_valid_token_collected():
    email = SimulatedOutOfBandChannel("email")
    broker = ApprovalBroker(channels=[email])
    request = broker.request_approval(make_action(), [])
    email.respond(
        request.request_id,
        ApprovalDecision.APPROVED,
        token=request.token,
        approver="cfo",
    )
    response = broker.collect(request)
    assert response is not None
    assert response.decision is ApprovalDecision.APPROVED
    assert response.approver == "cfo"


def test_forged_token_ignored():
    """被入侵系统内伪造的响应（令牌不符）必须被忽略。"""
    email = SimulatedOutOfBandChannel("email")
    broker = ApprovalBroker(channels=[email])
    request = broker.request_approval(make_action(), [])
    email.respond(
        request.request_id,
        ApprovalDecision.APPROVED,
        token="attacker-forged-token",
        approver="attacker",
    )
    assert broker.collect(request) is None  # 伪造响应不生效
    assert request.status == "pending"


def test_token_single_use():
    email = SimulatedOutOfBandChannel("email")
    broker = ApprovalBroker(channels=[email])
    request = broker.request_approval(make_action(), [])
    email.respond(
        request.request_id, ApprovalDecision.APPROVED, token=request.token,
        approver="cfo",
    )
    assert broker.collect(request) is not None
    # 同一令牌重放：被忽略
    email.respond(
        request.request_id, ApprovalDecision.APPROVED, token=request.token,
        approver="cfo",
    )
    assert broker.collect(request) is None


def test_fail_closed_on_timeout():
    class FrozenClock:
        def __init__(self):
            self.now = datetime(2026, 12, 28, 2, 30)

        def __call__(self):
            return self.now

    clock = FrozenClock()
    email = SimulatedOutOfBandChannel("email")
    broker = ApprovalBroker(channels=[email], timeout_seconds=60, now_fn=clock)
    request = broker.request_approval(make_action(), [])
    clock.now += timedelta(seconds=61)
    assert broker.is_expired(request) is True
    # 审批人一直没响应 → collect 返回 None → 上层 fail-closed 拒绝
    assert broker.collect(request) is None


def test_channel_exception_does_not_block_others():
    class BrokenChannel(OutOfBandChannel):
        channel_name = "broken"

        def deliver(self, request):
            raise RuntimeError("通道故障")

        def poll(self, request_id):
            raise RuntimeError("通道故障")

    healthy = SimulatedOutOfBandChannel("sms")
    broker = ApprovalBroker(channels=[BrokenChannel(), healthy])
    request = broker.request_approval(make_action(), [])
    healthy.respond(
        request.request_id, ApprovalDecision.APPROVED, token=request.token,
        approver="cfo",
    )
    response = broker.collect(request)
    assert response is not None and response.channel == "sms"


def test_email_and_sms_channel_names():
    assert EmailApprovalChannel().channel_name == "email"
    assert SmsApprovalChannel().channel_name == "sms"
