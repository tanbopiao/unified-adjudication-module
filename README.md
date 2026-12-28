# 统一评审裁决模块（Unified Adjudication Module）v0.1

AI 攻击防御架构治理层核心执行组件：**所有 AI 自动化动作的统一最终出口**。

任何系统、任何智能体对外「动手」（转账、发指令、提交、发布、授权）之前，必经此模块裁决：该自动执行的自动执行，该人工审批的转带外人工——人工是裁决结果之一，不是默认。

> 设计依据：统一评审裁决模块设计方案（2026-12-28 定稿）。
> 背景教训：2026-12 银企直联 AI 攻击事件——签名有效 ≠ 意愿真实，被绕过的不是锁，是盖章的人。

## 四个设计要点的落位

| 设计要点 | 组件 | 说明 |
| --- | --- | --- |
| 判据前置 | `criteria.CriteriaEngine` | 判据部署时注册（业务时段、收款方白名单、金额基线、收款方新旧、目标敏感级），裁决时只做机器校验，无运行时注入接口 |
| 分级闸门 | `policy.GatePolicy` | 涉金钱（金融类优先覆盖）、涉身份、涉法律承诺、不可逆的动作一律转人工；普通动作且无判据命中才自动放行 |
| 带外多通道人工审批 | `oob.ApprovalBroker` + 通道实现 | 确认走邮件/短信/推送等独立通道；请求携带完整上下文与一次性令牌；令牌不符的响应（被入侵系统内伪造）一律忽略；超时/异常 fail-closed 默认拒绝 |
| 裁决模块自身防篡改 | `ledger.AppendOnlyLedger` | 哈希链追加式留痕，只有追加接口；任何历史条目被改动，复算即发现 |

## 目录结构

```
unified-adjudication-module/
├── adjudication/            # 模块源码
│   ├── models.py            # Action / ActionClass / Decision 等数据模型
│   ├── criteria.py          # 判据前置引擎与五条内置判据
│   ├── policy.py            # 分级闸门
│   ├── oob.py               # 带外审批通道接口、模拟通道、审批协调器
│   ├── ledger.py            # 追加式哈希链裁决日志
│   └── module.py            # AdjudicationModule 统一出口
├── tests/                   # 单元测试 + 端到端测试
│   ├── test_criteria.py
│   ├── test_policy.py
│   ├── test_oob.py
│   ├── test_ledger.py
│   └── test_e2e.py          # 银企直联攻击链端到端
├── demo_attack_chain.py     # 端到端演示脚本
└── README.md
```

## 快速开始

```bash
cd unified-adjudication-module
pip install pytest        # 仅测试需要，模块本身零依赖（纯标准库）
PYTHONPATH=. pytest tests/ -v

# 端到端演示：银企直联攻击链如何被拦截
PYTHONPATH=. python demo_attack_chain.py
```

## 接入方式

被裁决系统不再各自直连外部动作，统一改为：

```python
from adjudication import (
    Action, ActionClass, AdjudicationModule, AppendOnlyLedger,
    ApprovalBroker, CriteriaEngine, GatePolicy,
    BusinessHoursCriterion, PayeeWhitelistCriterion, NewPayeeCriterion,
    AmountBaselineCriterion, SensitiveTargetCriterion,
)

# 1. 部署时注册判据（判据前置，运行期不可注入）
engine = CriteriaEngine([
    BusinessHoursCriterion(start="08:00", end="20:00"),
    PayeeWhitelistCriterion(whitelist=["供应商甲", "工资代发户"]),
    NewPayeeCriterion(known_payees=["供应商甲"]),
    AmountBaselineCriterion(baseline_mean=20000.0, max_deviation_ratio=3.0),
])

# 2. 配置带外通道（真实部署替换 SimulatedOutOfBandChannel 为邮件/短信/推送实现）
broker = ApprovalBroker(channels=[EmailApprovalChannel(...), SmsApprovalChannel(...)])

# 3. 组装统一出口
module = AdjudicationModule(engine, GatePolicy(), broker, AppendOnlyLedger("adjudication.jsonl"))

# 4. 业务系统提交动作，只认裁决结果
result = module.adjudicate(action)
if result.allowed:
    execute(action)   # 裁决放行才执行
```

### 与真实带外通道对接

实现 `OutOfBandChannel` 接口的 `deliver()`（送达审批人）与 `poll()`（收回带令牌的响应）即可接入邮件、短信、App 推送等任意通道。安全要求：

- 响应必须携带请求时带外下发的一次性令牌，令牌一次有效；
- 通道故障或审批超时一律 fail-closed（默认拒绝），绝不放行；
- 审批请求摘要必须包含完整上下文（金额、收款方、时间、判据命中原因），让审批人能看到「不对劲」。

### 部署隔离（防篡改的另一半）

裁决逻辑与被裁决业务系统**隔离部署**：裁决模块单独进程/主机运行，业务系统只能通过接口提交动作、读取裁决结果，无权修改判据、闸门配置与裁决日志。日志可选 JSONL 文件落盘，建议另行只备份不覆盖。

## 测试覆盖

- 判据引擎：五条内置判据的正反例、缺时间兜底、重复注册拒绝、运行期无法注入新判据；
- 分级闸门：金融/身份/法律/不可逆四类硬闸、任一判据命中即升级、配置部署时固定；
- 带外审批：令牌校验、伪造令牌忽略、令牌一次性（防重放）、超时 fail-closed、单通道故障不阻断；
- 裁决日志：链式完整性、篡改检测（改内容/改哈希均被发现）、无修改删除接口、文件落盘；
- 端到端：攻击链四判据命中 → 伪造审批无效 → 带外否决拦截 → 日志可复算 → 事后篡改被发现。

## 边界与声明

- 本仓库内的「攻击」仅为本地测试用例与演示，不对外发起任何真实请求；
- 模拟通道仅用于测试与演示，生产环境须替换为真实带外通道实现；
- 凭据、验证码、密钥不入档不回显。

## 许可与署名

- 本项目以 Apache License 2.0 开源。
- 出品：火斗云智 AIOS
