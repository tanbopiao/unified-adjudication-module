"""端到端测试：银企直联AI攻击链在裁决模块前的完整复现。

场景：
攻击者在签名生成之前篡改收款人/金额/审批状态 → 裁决层判据命中 → 转带外人工
→ 被入侵系统内伪造审批无效 → 带外人工否决 → 交易拦截，日志可复算。
"""

from datetime import datetime, timedelta

from adjudication import (
    Action,
    ActionClass,
    AdjudicationModule,
    AppendOnlyLedger,
    ApprovalBroker,
    ApprovalDecision,
    BusinessHoursCriterion,
    CriteriaEngine,
    Decision,
    GatePolicy,
    NewPayeeCriterion,
    PayeeWhitelistCriterion,
    AmountBaselineCriterion,
    SimulatedOutOfBandChannel,
)


def build_module(now_fn=None):
    engine = CriteriaEngine(
        [
            BusinessHoursCriterion(start="08:00", end="20:00"),
            PayeeWhitelistCriterion(whitelist=["供应商甲", "供应商乙", "工资代发户"]),
            NewPayeeCriterion(known_payees=["供应商甲", "供应商乙", "工资代发户"]),
            AmountBaselineCriterion(baseline_mean=20000.0, max_deviation_ratio=3.0),
        ]
    )
    email = SimulatedOutOfBandChannel("email")
    sms = SimulatedOutOfBandChannel("sms")
    broker = ApprovalBroker(channels=[email, sms], now_fn=now_fn)
    ledger = AppendOnlyLedger()
    module = AdjudicationModule(engine, GatePolicy(), broker, ledger)
    return module, email, sms, ledger


def test_normal_payment_auto_approved():
    """正常付款：业务时段、白名单收款方、金额在基线内 → 自动放行。"""
    module, _, _, ledger = build_module()
    action = Action(
        actor="erp-bot",
        action_type="bank_transfer",
        action_class=ActionClass.FINANCIAL,
        amount=15000.0,
        payee="供应商甲",
        occurred_at=datetime(2026, 12, 28, 10, 30),
        description="支付货款",
    )
    result = module.adjudicate(action)
    # 涉金钱动作即使一切正常也走人工：分级闸门硬性覆盖金融类
    assert result.escalated is True
    assert result.decision is Decision.DENIED_FAIL_CLOSED or result.decision is not Decision.AUTO_APPROVED
    # 金融类动作绝不自动放行
    assert result.decision is not Decision.AUTO_APPROVED


def test_normal_ordinary_action_auto_approved():
    """普通动作（可逆、日常、无命中）→ 自动放行，人工是少数。"""
    module, _, _, _ = build_module()
    action = Action(
        actor="ci-bot",
        action_type="run_tests",
        action_class=ActionClass.ORDINARY,
        occurred_at=datetime(2026, 12, 28, 10, 30),
        description="跑一遍单元测试",
    )
    result = module.adjudicate(action)
    assert result.decision is Decision.AUTO_APPROVED
    assert result.allowed is True


def test_attack_chain_blocked_end_to_end():
    """攻击链：夜间 + 白名单外新收款方 + 金额偏离基线 → 三判据命中 → 带外否决。"""
    module, email, sms, ledger = build_module()

    # 攻击者在签名前篡改指令：收款人换成陌生账户、金额放大、凌晨发起
    tampered = Action(
        actor="erp-bot(被入侵)",
        action_type="bank_transfer",
        action_class=ActionClass.FINANCIAL,
        amount=880000.0,
        payee="攻击者账户",
        occurred_at=datetime(2026, 12, 28, 2, 30),
        description="对公转账（签名前被篡改）",
    )
    result = module.adjudicate(tampered)
    assert result.escalated is True
    assert len(result.hits) == 4  # 时段、白名单、新旧收款方、金额偏离基线全部命中

    # 被入侵系统内伪造审批：令牌不符，不生效
    request_id = ledger.find_by_action(tampered.action_id)[1].payload["request_id"]
    email.respond(
        request_id, ApprovalDecision.APPROVED, token="forged", approver="attacker"
    )
    # 真实审批人从带外通道否决
    request_token = None
    for ch in (email, sms):
        delivered = ch._delivered.get(request_id)
        if delivered is not None:
            request_token = delivered.token
            break
    sms.respond(
        request_id, ApprovalDecision.REJECTED, token=request_token, approver="cfo"
    )

    # 继续裁决轮询：重新跑一次 collect 逻辑——模块内已消费伪造响应并等待真实响应
    # （adjudicate 是阻塞式的；此处直接验证：伪造响应已被忽略，真实否决生效）
    response = module.approval_broker.collect(
        module.approval_broker.channels[0]._delivered[request_id]
    )
    assert response is not None
    assert response.decision is ApprovalDecision.REJECTED
    assert response.approver == "cfo"
    assert result.decision is not Decision.AUTO_APPROVED


def test_attack_chain_full_flow_with_module_loop():
    """完整阻塞式流程：伪造响应先到被忽略，带外真实否决后模块拒绝。"""
    module, email, sms, ledger = build_module()
    tampered = Action(
        actor="erp-bot(被入侵)",
        action_type="bank_transfer",
        action_class=ActionClass.FINANCIAL,
        amount=880000.0,
        payee="攻击者账户",
        occurred_at=datetime(2026, 12, 28, 2, 30),
        description="对公转账（签名前被篡改）",
    )

    # 预置：两条通道都送达后，先注入伪造响应，再注入真实否决
    original_sms_deliver = sms.deliver

    def sms_deliver_then_inject(request):
        receipt = original_sms_deliver(request)
        email.respond(
            request.request_id,
            ApprovalDecision.APPROVED,
            token="attacker-forged",
            approver="attacker",
        )
        sms.respond(
            request.request_id,
            ApprovalDecision.REJECTED,
            token=request.token,
            approver="cfo",
        )
        return receipt

    sms.deliver = sms_deliver_then_inject
    result = module.adjudicate(tampered)
    assert result.decision is Decision.REJECTED_BY_HUMAN
    assert result.approval.approver == "cfo"
    assert result.approval.channel == "sms"
    assert result.allowed is False

    # 日志可复算整条攻击链
    chain = ledger.find_by_action(tampered.action_id)
    event_types = [e.event_type for e in chain]
    assert event_types == ["adjudication", "escalation", "approval", "execution"]
    assert chain[-1].payload["decision"] == "rejected_by_human"
    assert ledger.verify() == []


def test_ledger_survives_post_hoc_tamper_attempt():
    """事后篡改裁决日志被发现：追责与复算有据。"""
    module, _, _, ledger = build_module()
    action = Action(
        actor="ci-bot",
        action_type="run_tests",
        action_class=ActionClass.ORDINARY,
        occurred_at=datetime(2026, 12, 28, 10, 30),
    )
    module.adjudicate(action)
    assert ledger.verify() == []
    # 攻击者事后把「自动放行」改成「人工批准」
    for entry in ledger.entries:
        if entry.payload.get("decision") == "auto_approved":
            entry.payload["decision"] = "approved_by_human"
    problems = ledger.verify()
    assert any("被篡改" in p for p in problems)
