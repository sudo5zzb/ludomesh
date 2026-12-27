# ZeroDuel Constellation · 星群架构 v0.6 Research Preview

A research prototype for **developer-infrastructure-independent multiplayer worlds**, with peer-owned simulation, certified exact aggregation and adaptive dissemination. No production-ready or universal-connectivity claim.

本轮的突破口不是简单继续增大编号，而是让真正密集的战斗仍可以按同样的精确规则计算。新增动态会战（同一世界的人围绕同一目标汇聚→分散）的可重复试验、精确因果归约、条带式证明分发、分层委员会证书与空间作用场算法。没有把伤害/治疗/争夺结果偷偷改成近似值。

## 快速开始

Python 3.10+（本轮 Python 3.12）。进入目录：

    python -m venv .venv
    source .venv/bin/activate
    python -m pip install -r requirements.txt
    python -m unittest discover -s tests -v

Windows 激活方式为 PowerShell .venv\Scripts\Activate.ps1。

### 运行真实 128 玩家进程密集会战（本机）

    python -m zeroduel.hotspot_live --n 128 --trace 8,16,32,64,128,64,32,16,8 --mode adaptive

所有独立进程使用真实加密 UDP、每人一个 socket。启动器分发事先准备好的名单和地址，只收集最终结果，不转发任何游戏消息。每个会战参与设备按预定的汇聚/分散迹线生成带签名的规则输入、接收并验证共享目标效果、独立更新自身状态，最终全部与同一参考计算一致。没有外部游戏服务器或中继。它是本机地址预配置实验，不是 128 台公网手机联机，也没有实际画面、地图和角色操作交互。

### 匹配网络条件的密集热点基准

    PYTHONPATH=. python tests/benchmark_hotspot.py
    python -m zeroduel.hotspot_sim --mode stripe --n 128 --trace 8,16,32,64,128,64,32,16,8 --loss .1 --cap 128 --correlated --split
    python -m zeroduel.hotspot_sim --mode tree_fast --n 256 --trace 256 --loss .15 --cap 128 --correlated
    python -m zeroduel.effect_field

模型中所有对照组使用相同带宽预算、动作序列、合法游戏规则；密集热点与单纯视觉聚集分开。原始仿真和实测结果随包提供。详情见 HOTSPOT_RESEARCH.md。

## 协议核心

- **精确归约**：把可以相加或合并的伤害、治疗和目标争夺贡献转换为可认证部分和。让每个玩家验证本地实际动作并应用同一个全局效果，避免所有人必须直接从每一个参与者接收每条原始记录。
- **条带式证明分发（stripe）**：一个8人小组共同持有精确的叶证明，将对其他小组的传输任务均分给参与者，而不是所有流量从一个组长发出；缺失时可请求另一成员。适合中等规模密集会战的研究。
- **层级证明（tree_fast）**：叶证明含全部真实签名动作，分支委员会验证两个子证明、部分和、哈希承诺，再以3/4签名证书合并。根证书与包含路径发回叶节点。不是固定中心权威；不同 epoch 的委员会座位轮换。依赖诚实阈值；证书提供可审计证据，不是完整 Byzantine 共识。
- **精确作用场（effect_field）**：对于明确可加的矩形范围效果，稀疏差分网格可按参与小组生成、相加，前缀和恢复同一规则下所有目标的精确伤害和治疗，与逐对朴素实现结果完全一样。它是单独验证的计算原语，尚未整合进密集战斗网络证书，不得把算法的 CPU 加速宣称为实际网络加速。
- **动态与防重放**：每个 epoch 的成员范围与签名绑定，预定会战成员变化、共同目标与结果顺序验证，旧证书不会应用到其他成员名单。迁移所有权原语仍见 v0.5 handoff.py；自动网络拓扑、移动实体换区和断线治理未完工。

小簇逐人交互仍用 v0.4 直连与回滚；大地图中的区域证书仍见 v0.5。当前聚合工作量要求特定可合并的游戏规则，否则不能把普通 FPS 的任意逐对交互变成一个简单向量。不宣称所有人高频全互交战已经解决；结果应用须在证据完整时进行，延迟高时不会强行伪造正确性。

## 项目状态

本包为私下交付的研究预览，未在公网部署或公开发布。贡献方式见 CONTRIBUTING.md，安全边界见 SECURITY.md，版本路线见 CHANGELOG.md。正式公开仓库前由所有者确认许可证和发布位置。建议把可复现实验、失败数据、安全说明一起公开。

以前各版源码、测试、数据和独立说明均保留；v0.5 的 128 进程/2048端分区研究见 README-v0.5.md / SCALE_RESEARCH-v0.5.md。
