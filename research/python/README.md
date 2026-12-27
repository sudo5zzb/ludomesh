# ZeroDuel · Constellation（星群架构）

**v0.7.0-rc.1 · 可复现的无开发者游戏服务器多人网络研究候选版**

A research-oriented peer-to-peer networking and deterministic simulation toolkit.
No dedicated gameplay server or external relay is required for the demonstrated
paths. This package is an open-source *release candidate*, not a claim of universal
Internet connectivity, production-grade competitive networking, or a released license.

## 项目愿景

让消费者设备自身提供网络传输、游戏状态、协同计算和验证能力。优先直接连接；
可选公共 STUN 或极轻量握手服务只参与建联；进入游戏后不转发游戏负载。
星群架构采用分层局部交互、参与者协作、多尺度证据与精确规则归约，
避免把任意大世界的每条输入都广播给所有人。

```mermaid
flowchart TD
  A[交换邀请和候选地址] --> B[直连加密 UDP / 可选建联服务]
  B --> C[小型会话：确定性输入与回滚]
  B --> D[多人星群：局部区域、编织链路]
  D --> E[跨区证书 / 所有权迁移]
  D --> F[会战：签名动作 / 条带叶证明]
  F --> G[精确空间作用场 + 有界预测重放]
  E --> H[玩家设备独立提交状态]
  G --> H
```

**这是由多个已测原型组成的研究工具包，不是同一个生产级引擎的所有模式
已经自动贯通。** 最新候选版首次把精确空间作用场接入签名网络输入与真实
UDP 实验；旧的两端 NAT 建联、5v5、区域层级协议分别保留。

## 一次下载安装与运行

需要 Python 3.10+（本次在 3.12.16/Linux 测试）。

```bash
python -m venv .venv
# macOS / Linux
source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

### 两个消费者设备：直接对战

先在设备 A：

```bash
python -m zeroduel.cli host --family 4
```

复制输出的私密 INVITE 到设备 B：

```bash
python -m zeroduel.cli join --family 4 --invite '这里填 INVITE'
```

把 B 输出的 ANSWER 粘贴到 A 的终端，格式 `/peer ZD1....`。
连接后输入 w/a/s/d/f，回车移动或攻击；`/stats` 查看统计；q 退出。
同一局域网即可测试，跨公网应使用可达的地址。邀请卡包含会话密钥与地址，
仅分享给预期玩家。可选 `--public-stun`、`--stun host:port`、
`--rendezvous IP:port`、`--auto-map` 都必须由操作者主动选择。
详见 [SDK 与建联](docs/SDK.md)。

### 跑真正的独立 UDP 进程会战

```bash
python -m zeroduel.field_live --n 32 --trace 8,16,32,16,8
python -m zeroduel.field_live --n 128 --trace 8,16,32,64,128,64,32,16,8 --loss .1 --jitter
# 更高资源压力，仅单个密集 tick
python -m zeroduel.field_live --n 256 --trace 256 --mode stripe --loss .1 --jitter
```

每玩家一个独立进程和 UDP socket，真实 AEAD 加密，人工预配置名单与本机端口。
启动器只准备参数及核对结果，不转发游戏数据。第二条在真实 UDP 发送前注入
10% 目标随机丢包率及 12–82 ms 延迟；不是独立家庭宽带或手机公网实验。

### 按相同条件复现算法和网络对比

```bash
# macOS / Linux；Windows 可用 $env:PYTHONPATH="."
PYTHONPATH=. python tests/benchmark_field_rules.py
PYTHONPATH=. python tests/benchmark_field_net.py
python -m zeroduel.field_net --n 128 --trace 8,16,32,64,128,64,32,16,8 --mode adaptive --loss .1 --cap 128 --correlated --split
```

## 本包内容

| 模块 | 能力 |
|---|---|
| `peer.py / lanes.py / stun.py / rendezvous.py` | 两端加密传输、可选候选地址发现、实验性 DPR、建联后零服务流量 |
| `sdk.py / cli.py / lockstep.py` | 两端轻量 SDK、可玩终端竞技示例、状态哈希 |
| `swarm*.py / quorum.py` | 5v5 编织拓扑、回滚、签名与掉线证书原语 |
| `constellation*.py / handoff.py / locality.py` | 大世界分区、区域证书、所有权迁移与局部性研究 |
| `hotspot*.py` | 同一目标密集会战、条带/树状证明分发 |
| `field_net.py / field_live.py / field_rules.py` | 作用场的签名网络集成、完整叶证明、可重放预测、逐 tick 精确验证 |
| `tests/ / *_RESULTS.*` | 可复现试验、原始成功和失败数据 |

- [架构与协议](docs/ARCHITECTURE.md)
- [结果与研究结论](docs/RESULTS.md)
- [完整复现与公网试验计划](docs/REPRODUCE.md)
- [开发接入与实际双端操作](docs/SDK.md)
- [安全说明](SECURITY.md) · [发布验收与未完成项目](docs/RELEASE_GATES.md)
- [历史研究说明](README-v0.6.md) · [贡献指南](CONTRIBUTING.md)

## 发布与许可证

本包为私下交付的开源候选源码。尚未上传公开仓库；
`LICENSE-PROPOSED.txt` 是建议的 Apache-2.0 许可证文本，未代表项目所有者正式
授予许可证。公开前需所有者确认权利归属、许可证、项目名称及仓库位置。
不包含托管服务凭据；实验的确定性密钥仅用于模拟，真实 UDP 测试使用临时密钥。

如果只是安装 SDK，压缩包中的 wheel 是本次本地构建并安装验证的版本：

    python -m pip install wheel/zero_duel-0.7.0rc1-py3-none-any.whl

需要源码完整复现时用上面的 requirements + tests；运行证据二次校验：

    PYTHONPATH=. python tests/verify_evidence.py

结果详情中包含未达标的弱网及大量同屏实验，避免将最终一致视为实时。
