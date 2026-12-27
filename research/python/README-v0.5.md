# ZeroDuel v0.5 · Constellation 星群式 P2P 世界研究

**目标不再是10人房间，而是建立无需开发者游戏服务器的可扩展多人世界底座。** 保留 v0.1–v0.4 双端直连、DPR、5V5 单 socket 复用及回滚研究路径。v0.5 新增固定 8 人区域小组、独立确定性区域状态、跨区事件证书、可验证资源结算、区域并行处理与迁移证书原语。

这不是把大量玩家简单放进互联房间。工作量随局部互动范围与跨区域流量增长，不再要求每一端每帧接收所有玩家的原始输入。零外部游戏服务器、零外部中继；参赛设备本身仍承担区域复制和证明的网络及计算开销。现有候选建联、自动拓扑发现、真实异网覆盖尚待整合，研究原型并非商用完成品。

## 1. 真实本机多进程

Python 3.10+（实验 Python 3.12）：

    python -m venv .venv
    source .venv/bin/activate
    python -m pip install -r requirements.txt
    python -m zeroduel.constellation_live --n 32 --frames 24
    python -m zeroduel.constellation_live --n 64 --frames 24
    python -m zeroduel.constellation_live --n 128 --frames 24

Windows 使用 PowerShell 的 .venv\Scripts\Activate.ps1。

本机测试启动器只预配置成员公钥和本机 UDP 地址、启动进程及回收最终报告，不转发任何对战数据。每个进程拥有独立 Ed25519、X25519 私钥、直接使用加密 UDP、单 socket，通过预先确定的区域与相邻区域成员交换原始输入和跨区证书。本轮的真实测试使用每场独立 X25519 密钥派生方向 AEAD，预配置成员列表；尚未整合 v0.3 实际 WAN 建联与 DPR、动态公共节点发现。每个进程只计算自己的区域，启动器在实验结束后离线对照参考世界；参考世界不是运行中的中心服务。

## 2. 大规模虚拟网络试验

    python -m zeroduel.constellation_sim --n 128 --frames 32 --loss .10 --cap 128 --correlated
    python -m zeroduel.constellation_sim --n 1024 --frames 24 --loss .10 --cap 128 --correlated
    PYTHONPATH=. python tests/benchmark_constellation.py
    python -m zeroduel.constellation_sim --n 128 --frames 32 --loss .25 --cap 64 --correlated --cluster
    python -m zeroduel.full_replication --n 64 --frames 32
    python -m unittest discover -s tests -v

仿真使用实际签名输入与证书校验，不使用真实 WAN 套接字。每个区域内 8 个玩家各自验证、模拟；每个设备统一上传预算，不是每条逻辑链路各有一份预算。延时、丢包及关联性断网可指定。所有期望结果以原始 JSON 文件保留。参见 SCALE_RESEARCH-v0.5.md。

## 3. 研究核心

- **微区域持续并行**：8人区域复制本区高频输入，而不是广播给所有玩家；任何成员可形成阈值证书，源区域成员轮换跨区发送者，目的区域轮换接收者，没有单一权威主机。
- **跨区因果边界**：邻区只需要经 6/8 独立签名认证的摘要和资源转移，检查来源、epoch、前序证书、状态摘要；同一证书只应用一次。以约定的延后 epoch 应用跨区事件，避免每帧等全世界。
- **可验证合成世界**：各区的真实状态可独立推进，离线验证它们的根摘要和资源守恒；不要求每台客户端拥有全局实时状态或全局根。
- **迁移原语**：经源区域冻结证书及目的区域接收证书，实体可携带状态与递增版本切换所有权。测试不复制两个有效实体、拒绝重放/篡改。目的区不可用时实体可能冻结，不能自作主张回滚到旧区；它不是已上线的动态玩家换区机制。
- **按互动局部性规划**：基于已知交互图确定性分组；密集热点时分组效果会退化，研究动态 AOI、重叠边界、临时竞技簇和分组成员迁移，而不是声称无限多人可无损全互联。

模型语义：每区8个账户，每帧可产生、花费、区内交换、向左右邻区发送资源；每8帧（20 Hz 下400ms）形成检查点，跨区资源转移在第二个后续 epoch 起点应用。它不是即时跨区射击或完整 MOBA 模拟；跨区迁移及高速边界碰撞需要未来的重叠区和更短因果边界。当前结果为研究性证明，而不是实际竞技画面流畅度证明。

## 4. 旧版本兼容

v0.4 十人全互联/参赛者协助传播的研究见 README-v0.4.md / SWARM_RESEARCH-v0.4.md。v0.3 双端建联见 README-v0.3.md / RESEARCH-v0.3.md。各版本的独立测试脚本与原始结果均保留。本次未公开发布、未部署公网服务。

本轮实际验证已到128个独立加密UDP进程（本机）及2048端虚拟网络（256个区域组，完整跨区认证与结算）。最长128端虚拟测试160帧。52项单元/集成测试通过。详见 SCALE_RESEARCH-v0.5.md。
