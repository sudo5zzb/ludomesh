# ZeroDuel v0.4.0 · 10 端无外部服务器协同游戏

本轮将 v0.3 双端技术延伸到十人 5V5，提供真实独立进程对战、通路受限时的参赛者网状传播、签名输入、可回滚状态同步、多人检查点证明及仿真对照。

**没有游戏服务器、不运行外部中继、不接入区块链。** 部分玩家不可直连但整体可达时，允许参赛玩家自己转发已签名输入（不是第三方中继，仍消耗其带宽）。若要求每一对玩家都必须直接通信，选择全互联模式；缺失边可能导致该模式失败。

目前是网络研究与确定性战斗示例，不是有完整 UI、技能地图和移动端安装包的商业 MOBA。真实跨运营商、自动全球发现、反作弊、业界领先性仍未验证。

## 1. 体验真实十个进程

Python 3.10+，测试使用 Python 3.12：

    python -m venv .venv
    source .venv/bin/activate
    python -m pip install -r requirements.txt
    python -m zeroduel.swarm_live --frames 80 --mode weave

Windows 用 PowerShell 的 .venv\Scripts\Activate.ps1。示例为三路、十个战斗单位、移动、攻击、恢复、死亡复活与团队得分的确定性脚本战斗（非可玩成品）。启动器只生成测试用成员配置并接收最终打印结果，不持有权威游戏状态，不转发游戏包。各客户端独立执行相同状态模拟。测试中两组 5 个英雄、每端一个实际 UDP socket、20 条玩家间加密通路，最终十端 hash 一致，每人均验证全部 10 份签名，第三方请求为零。

完整手工邀请码流程的本机测试：

    PYTHONPATH=. python tests/manual_room_demo.py

脚本只帮十个独立进程搬运初始加入卡和房间清单，不搬运游戏消息。扫描或复制这两类卡也可由玩家自己完成。

## 2. 由十位设备玩家手动建立房间（IPv4 实验客户端）

同组自愿的 10 位玩家，先选一个创建私密组邀请：

    python -m zeroduel.swarm_room new

私下把完整 ZDG4 邀请转给九位玩家。邀请包含随机秘密，不要公开发布。每个玩家各自在电脑运行，填写自己实际可访问的 IPv4 地址，或显式选择可信 STUN：

    python -m zeroduel.swarm_room join --invite 'ZDG4....' --port 32123 --advertise 192.168.1.10
    # 或者：
    python -m zeroduel.swarm_room join --invite 'ZDG4....' --port 32123 --stun stun.cloudflare.com:3478

每端生成独有 Ed25519 / X25519 密钥，打印 JOIN_CARD，保持该进程及同一个 UDP socket。若需要地址观察，STUN 仅建联前启用，默认每服务/地址族一次请求，不转发游戏数据。Group CLI 本轮仅 IPv4，v0.3 的独立 IPv6/NAT64 研究保留在旧模块；组级双栈适配尚未完成。可显式添加 --experimental-lanes 开启 v0.3 DPR（双方均需启用）。

参与者中任意一人，把十个 JOIN_CARD 按预定座次保存到自己的文本文件 cards.txt（每行一个，前五个 A 队、后五个 B 队），可选加入已验证的直接可达图：

    python -m zeroduel.swarm_room manifest --invite 'ZDG4....' --cards cards.txt --mode mesh --start-in 60 --frames 300
    # 或四邻居参与者转发模式：
    python -m zeroduel.swarm_room manifest --invite 'ZDG4....' --cards cards.txt --mode weave --start-in 60 --frames 300
    # 可选 --edges edges.json，已知可达连接对，例如 [[0,1],...]

将完整 ZDMAN4 清单私下发给所有参赛者，每端等待中的 join 进程粘贴同一个清单。对比 ROSTER_DIGEST，确认都是同一组、同一成员顺序和配置。端上按约定系统时间执行脚本战斗，打印各自最终 hash 和签名数。创建清单的玩家不是游戏主机或权威，不需要持续提供服务。实际网络需具备已知可达地址或合法的 NAT 穿透候选；没有自动公共短房号目录、时钟校准或跨网联机保证。

## 3. 多人研发核心

- 一端一 socket、多加密会话：不同对手的 room ID 共用物理 UDP socket；由各端独有 X25519 密钥和确认的成员名单派生每对 PSK，继续使用 v0.3 端到端加密。无需为每条链路各开一个 UDP socket；不同目标的 NAT 映射仍可能不同。
- 认来源、不认路径：每帧输入独立 Ed25519 签名，其他参赛玩家可以转发但不可替换来源。基础 4 邻居网状图、确认位图、聚合转发和按迟到来源启用临时直连修复。
- 双时间线：先预测未到输入，晚到回滚重算，真实确认时间线仍需完整输入。20 Hz 下最多先演 8 帧（400ms）；再落后会停住。
- 玩家间证明：7/10 个不同成员签名可组成检查点证书。真实十进程本机测试各自收齐十份有效签名。另有证书式离场原语的模拟：共同确认检查点、7/10 签名后，退出玩家槽位供应确定性中性输入，9 个幸存端继续同步。没有自动超时投票或完整 BFT 成员重配置，不代表防作弊。
- 端上资源选择：固定树、稀疏图、自适应修复、完整直连、混合及每槽位发送预算。研究结果包含超载和失败，不用最终一致掩盖卡顿。

## 4. 复现

    python -m unittest discover -s tests -v
    PYTHONPATH=. python tests/benchmark_swarm.py
    PYTHONPATH=. python tests/benchmark_limits.py
    python -m zeroduel.swarm_sim --mode adaptive --frames 1200 --loss .25 --burst --isolate --slow --partial --seed 7
    python -m zeroduel.swarm_sim --mode budget2 --frames 120 --loss .25 --burst --upload-kib 64

完整 JSONL 包含 75 次匹配条件实验、真实 10 进程和人工组房、长测试、带宽限制和连接故障结果。详情见 SWARM_RESEARCH-v0.4.md；旧版双端说明见 README-v0.3.md / RESEARCH-v0.3.md。

研究源码未公开发布或公网部署，选定公开许可证后再发布。
