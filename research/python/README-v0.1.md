# ZeroDuel 0.1.0 · 无中心服务器的双端对战通信引擎

这是一个可运行、可重现测试的研究原型。**游戏运行时不存在匹配服务器、信令服务器、STUN、TURN、DHT、中继节点，也不访问查询公网 IP 的网站。** 双端以 UDP 直连，交换经认证的加密数据；双方独立模拟同一个游戏状态。

> 目标：两端直连优先，连接不可达时继续候选探测，而不是偷偷降级到中继。这里的“服务器零依赖”不意味着互联网的路由器/运营商设备可以消失，也不声称任意两个封闭网络都已在现实中打通。

## 1. 快速体验（建议 Python 3.12）

Windows、macOS、Linux 的桌面端原型。Python 3.10+。下载解压后在根目录执行：

```bash
python -m venv .venv
# macOS/Linux:
source .venv/bin/activate
# Windows PowerShell 改为： .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

依赖安装需要联网或事先下载 wheel；**运行时**不需要任何远端服务。

### 两个终端直接对战（无需外网）

终端 A：

```bash
python -m zeroduel.cli host --family 4 --port 32123 --advertise 127.0.0.1:32123
```

复制打印的 **INVITE** 后面完整的 `ZD1.…` 字符串（私人邀请，包含单次配对密钥）。

终端 B：

```bash
python -m zeroduel.cli join --family 4 --invite "将A端完整邀请字符串贴到这里"
```

双方出现 `CONNECTED` 即建立真实 UDP 链路。输入 `w/a/s/d` + 回车移动，`f` + 回车攻击，`/stats` 查看统计，`q` 退出。每 60 帧校验双方独立计算的状态哈希，出现 `HASH MATCH` 表示一致。A/B 只是角色号码，不是服务端/客户端权力关系；双方运行同样的模拟逻辑。游戏为证明通信技术而设计，非商业成品。

### 两台设备同一 Wi-Fi 网段

A 端运行：

```bash
python -m zeroduel.cli host --port 32123
```

自动列出系统接口发现的候选地址（如受限环境无法读取接口，则回退到本机测试地址）。检查 CANDIDATES 中是否含 A 的局域网地址，有需要用 `--advertise 192.168.1.23:32123` 明确指定实际地址。B 端同样用邀请加入。仅放行该程序在所选 UDP 端口的入站规则，不要关闭整个防火墙。

### 异地互联网双端直连

- 推荐双方先使用 IPv6：双栈默认启动，自动取本机可用的 IPv6/IPv4 接口候选，如发现不到正确地址可指定 `--advertise '[你的可达IPv6]:32123'`。
- IPv4 网络可使用现有端口转发或**主动选择**让自己的路由器为当前 UDP 端口分配短期限映射：

```bash
python -m zeroduel.cli host --port 32123 --auto-map
# 或明确提供自己的路由器IP：
python -m zeroduel.cli host --port 32123 --map-gateway 192.168.1.1
```

路由器支持 PCP 或 NAT-PMP 时将返回外部候选；租约后台续期，退出尝试删除。用户明确选择才做映射。若有手工映射或已知道可达端点，可以多次指定 `--advertise`，端口可以与本机不同。B 端也可以加 `--auto-map` 或 `--advertise`。

B 输入 A 的 INVITE 后，B 会打印 **ANSWER**。A 在原终端输入 `/peer ZD1.…`（B 的完整 ANSWER），双方同时向对方有限数量的候选主动探测；必要时可以 `/peer IP:port` 添加新的已知地址。邀请和回答可面对面扫码、复制或任意私密通道传递；游戏本身不要求该通道在线、不需要搭建信令服务器。**不要公开邀请密钥**。只要有可达路由，数据即直接在双方之间传输。不能连通时会显示 searching，而不是转用某个外部中继。

## 2. 协议设计

```text
端 A                           端 B
[本机接口 + 可选本地网关映射] [本机接口 + 可选本地网关映射]
          |   私密离线交换卡   |
          + <---------------> +
          |  多候选 UDP 探测   |
          + <---------------> +
          |   X25519 + PSK     |
          |   加密路径协商     |
          + <===============> +
          |   INPUT 冗余快车道 |
          |   REL 可靠修复车道 |
          |   SNAP 最新状态    |
          |   PING/PATH 验证   |
          + <===============> +
      本地确定性模拟 A          本地确定性模拟 B
```

- **离线房间卡**：包含随机 128 位房间标识、256 位 PSK、最多 8 条数字 IP/端口候选。回答卡用 HMAC 认证。无需 DNS、账号注册、中心目录。邀请是单次会话秘密；不能通过公开短房间号自动发现陌生玩家。
- **多候选赛跑**：IPv4/IPv6 同时监听同一端口，在两端开启对称探测；使用加密的路径提名/确认，避免两端选出不一致的 IP 协议族。首选链路不再有反馈时重新探测候选，不能根据未经验证的报文直接迁移地址。
- **安全握手**：128 位随机数 + X25519 临时密钥，PSK/HMAC 校验，HKDF-SHA256 派生方向独立的 AES-256-GCM 密钥，包号参与 nonce、4096 包防重放窗口；从新地址收到有效加密数据后发随机挑战，响应通过才切路。不是自行发明加密算法，但协议尚未第三方审计。
- **双通道对战**：可靠有序事件使用有限发送窗口、单包确认、RTT 估计、退避重传；最新状态消息只接受更高序号，不阻塞于旧状态。60 Hz 输入车道每包重复最多 8 个最近帧，通常无需等待重传；缺失帧由每 8 帧的可靠修复批恢复。输入帧允许乱序到达，游戏可决定等待、预测或回滚。
- **确定性锁步**：双方各发送自己的输入并各自模拟，双方输入就绪才推进该帧，每 60 帧交换 SHA-256 校验；出现不同状态或同帧不同输入即停止。原型不是权威服务器防作弊方案。
- **弱网恢复**：短周期心跳、抖动估计、已知备用路径探测、地址重绑定挑战、可靠队列有限重试。无效报文被丢弃。报文限制 1200 字节以降低常见链路分片风险，应用载荷最多 1000 字节；保持发送节奏、队列上限，但尚非完整互联网拥塞控制协议。

## 3. SDK 集成（核心接口）

```python
from zeroduel import Room, Endpoint, Peer, decode_card
# host:
room = Room.create()
p = Peer(room, role=0, port=32123)
invite = room.card([Endpoint("192.168.1.23", p.port)])
# join:
room, _, host_endpoints = decode_card(invite)
q = Peer(room, role=1)
q.add_candidates(host_endpoints)
# 游戏主循环中，每 5-15ms：
# for e in p.tick(): handle(e)
# p.send_input(frame_id, bytes([control_code]))
# p.send_snapshot(state_bytes)
# p.send_reliable(critical_event_bytes)
# p.state: connecting/searching/connected/stalled/failed
# p.close()
```

事件 `connected`, `searching`, `stalled`, `failed`, `path_changed`, `input`（帧号、数据）, `snapshot`, `reliable`。单线程轮询 API；不要并发调用同一个 Peer 实例。发送可靠事件时队列满会产生 BufferError，应用层应施加背压。失效时显示重连或新建房间，不承诺跨进程自动恢复密钥。

## 4. 实际验证报告

本次在 Python 3.12 环境执行了 **10 个测试，全部通过**。原始记录 `TEST_RESULTS.txt`，可运行：

```bash
python -m unittest discover -s tests -v
# Linux/macOS:
PYTHONPATH=. python tests/benchmark_inputs.py
# Windows PowerShell:
$env:PYTHONPATH="."; python tests/benchmark_inputs.py
```

| 测试 | 本次结果 |
|---|---|
| 真实 IPv4、IPv6 本机 UDP 套接字 | 双端加密握手、事件、快照通过 |
| 两个真实进程 | 两端独立对战并确认同一状态哈希 |
| 约 25.9% 随机丢包 + 延迟、重复和乱序（模拟） | 100/100 可靠事件按序送达 |
| 约 25.1% 丢包（模拟） | 300 帧双端锁步一致，300/300 输入到达快速车道，首达 P95 90 ms；含可靠确认收尾用时 10.495 s |
| IPv6 主链路完全失效（模拟） | 自动切 IPv4，队列事件恢复用时 2.135 秒 |
| 端口重绑定（模拟） | 验证新路径后恢复，可靠事件送达 |
| 错误密钥、篡改、重复报文 | 未交付错误事件 |
| PCP/NAT-PMP 编解码 | 单元测试通过，未对真实家庭路由器发起映射 |

冗余消融实验：10 个确定性随机种子（每组 300 帧，约25%随机丢包，12–82 ms 单向随机延迟并加入重复/乱序），**禁用游戏层可靠修复**，只比较同一快速车道的冗余历史大小：

| 历史帧窗口 | 接收率 | 各轮 P95 首达延时均值 |
|---|---:|---:|
| 1 帧 | 2223/3000 = 74.10% | 85.0 ms（仅已收到的输入） |
| 8 帧 | 3000/3000 = 100% | 89.0 ms |

这是模拟网络上的实际运行数据，不是生产环境成功率，不能替代与现有 QUIC/ICE/游戏网络栈的同条件比较。可靠慢通道 P95 明显更慢，因此不把实时操作单独交给可靠重传。

## 5. 下一阶段工程验收

1. 真实异地设备矩阵：家宽 IPv6/IPv4、双家宽 NAT、5G、酒店 Wi-Fi、双 CGNAT。抓包证明目的地址只有对端或用户本地网关；记录直连成功率、建链时间、RTT/P95/P99、掉线率、恢复时间。区分没有可达候选与程序缺陷；失败不偷偷启用中继。
2. 用现成的 ICE（禁用中继）、QUIC DATAGRAM、KCP 等做同一网络条件基准；只有在指标上胜出才声称优于对应基准。
3. 迁移到 Rust/C++ SDK，绑定 Unity、Godot、Unreal、Android/iOS。原型 Python 是可运行的传输验证，不是手机原生 APK。补充 MTU 探测、可验证的拥塞控制、连接授权与限速、密钥轮换、系统网络变更捕获、两端重新建立邀请和安全审计。
4. 对战游戏上线前验证防作弊（公平输入提交、冲突检测、玩家退出、终局协议）。两端直连暴露玩家 IP，彼此必须知情；不可用于需要隐藏对方网络地址的陌生人场景。用网络模拟器测试突发丢包、RTT 跳变、带宽上限和长时间压力，不只随机丢包。

### 参考标准

- RFC 5128 NAT 与 P2P 直连：https://www.rfc-editor.org/rfc/rfc5128.html
- RFC 6887 PCP：https://www.rfc-editor.org/rfc/rfc6887.html
- RFC 6886 NAT-PMP：https://www.rfc-editor.org/rfc/rfc6886.html
- RFC 9000 QUIC 路径验证与迁移：https://www.rfc-editor.org/rfc/rfc9000.html

源码和测试是完整的 0.1.0 原型，不需要搭建任何云服务。未在真实公网跨家庭/运营商完成验证，未做密码协议安全审计，不作为已达到全网直连、商用安全或业界最强的保证。
