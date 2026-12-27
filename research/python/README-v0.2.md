# ZeroDuel 0.2.0 · 极轻量建联，纯 P2P 对战

## 本轮核心成果

将 v0.1 的「纯离线邀请卡」扩展为可选的单点 rendezvous（建联撮合节点）。节点只验证两个 UDP 源地址、交换双方实际看到的公网端点，不持有游戏密钥，不转发任何游戏报文，不运行游戏逻辑。用户可以仍然按旧方式完全离线交换邀请卡。

**正常、双方都已经在等候、没有丢包的情况下：每端发送 2 个 UDP 请求，共 4 个请求；两个挑战回包和两个撮合回包，共 8 个 UDP 数据报。** 每报文固定 89 字节，总应用负载 712 字节，IPv4 下加 IP/UDP 头约 936 字节（不含二层开销）。进入对战后，节点请求数为零，节点可以直接关机。等待时间较长、丢包或重建连接时可能需要重试；未把这部分说成永远为零。

本版本是研究原型，不是原生移动端 SDK，不是完整 ICE 实现，也未在实际跨运营商网络测试。核心算法使用已知的 UDP 打洞、反射候选、认证与回程验证机制，而非宣称发明了 NAT 穿透。

## 运行

Python 3.10+（开发及测试使用 3.12），依赖在首次安装时下载：

```bash
python -m venv .venv
source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

以下是三终端本机真实 UDP 测试，不需要云服务。第一个终端（撮合节点）：

```bash
python -m zeroduel.rendezvous --listen 127.0.0.1:33333
```

第二个终端（A 端）：

```bash
python -m zeroduel.cli host --family 4 --rendezvous 127.0.0.1:33333
```

复制打印的 `INVITE ZD2....` 后面的完整 68 字符私密邀请码（不是 OFFLINE INVITE）。第三个终端（B 端）：

```bash
python -m zeroduel.cli join --family 4 --rendezvous 127.0.0.1:33333 --invite '这里粘贴完整 ZD2 邀请码'
```

双方显示 CONNECTED 以后，可以彻底关闭第一个终端。两个端分别输入 w/a/s/d 和 f（每次回车），/stats 查看 rendezvous_requests，HASH MATCH 表示双方相同的确定性游戏状态。q 退出。无需 B 端另行回复 ANSWER。原始 ZD1 离线模式仍然支持；见 README-v0.1.md。

异地验证时，需有一台双方可达、能接收 UDP 的自有服务节点，程序可以监听指定网卡地址，或明确选择 `--bind-any` 监听该地址族的所有网卡，例如 `--listen 127.0.0.1:33333 --bind-any`。只为该 UDP 端口设置必要入站许可。两端的 `--rendezvous` 必须给出节点真正可访问的数字 IP 和 UDP 端口。节点不用部署 Redis；当前以内存 TTL 表存储，以进程重启丢失尚未建立的房间为代价。公网使用前需要完善授权、限流、防滥用及审计。本次未部署节点或改动真实路由器。

## 协议最重要的细节

```text
A 的游戏 UDP socket                  B 的游戏 UDP socket
          |  REQUEST        REQUEST  |
          |-------> 建联节点 <-------|
          |<------- COOKIE --------->|
          |-- REGISTER --> <-- REGISTER |
          |<-- B 的实际端点 / A 的实际端点 -->|
          |                          |
          |<==== 双向直接探测 =====>|
          |<==== X25519 + PSK =====>|
          |<==== 游戏输入/校验 =====>|
                       节点可以关机
```

普通 HTTPS 或 Redis 请求得到的源端口并不是游戏 UDP socket 的公网端口。源地址必须通过**同一个 UDP socket**获得，并在同一个 socket 上打洞，避免额外 STUN 与 HTTP 信令接口。服务器先发回绑定源 IP:port、随机 nonce、房间标签、角色与时间桶的 HMAC cookie，收到回传才存储房间，从而不允许伪造源直接配对。固定大小的挑战无报文放大；匹配回包只发给已经验证过回程的两个地址，且限频。房间 90 秒 TTL（重复注册更新），最多 10000 房间/进程，等待重试最长 90 秒；挑战更新及退避会增加等候请求总数。

ZD2 邀请含 128 位随机房间 ID 和 256 位秘密，用户通过可信通道交付，服务端只收到从该秘密派生的 128 位不可猜测标签，不收到邀请的游戏认证密钥。对端随后通过原有加密协议验证身份。任何掌握邀请的人都拥有该游戏的加入能力；不要公开分享。撮合节点可以观察双方公网端点、拒绝服务或提供错误端点，但不能据此解密游戏通信。无中继前提下两位玩家的 IP 彼此可见。

服务端暂按地址族匹配同一房间；单一 IPv4 或 IPv6 rendezvous 地址，每客户端一条该族反射候选。原有手动直连/网关映射仍可作为旁路。当前未自动交换私网候选列表、未自动发现 NAT64 前缀、多网络接口并发寻路或 UDP 封锁下直连 TCP fallback；真正商用优先补齐这些功能。

## 实测与复现

```bash
python -m unittest discover -s tests -v
PYTHONPATH=. python tests/research_rendezvous.py
```

- 18 个测试全部通过。新测试验证 3 个独立进程中关闭建联节点，之后双端游戏状态仍一致，每端总请求数保持为 2；另有直接真实 UDP 测试、回程 cookie 与 TTL 检查、丢失一次 MATCH 后自动重试。旧版 10 项测试仍通过。
- 16 种人为构造的 NAT 组合使用实际 Peer 与 Pairing 代码在虚拟 socket 上运行，8 种成功、8 种失败。EIM/严格 APDF 两端可通过同时探测成功；双方 APDM/严格 APDF 建联失败。EIM/EIF 一侧提供可接受未知来源的回程，能帮助另一侧 APDM。模型不含真实运营商映射分配、随机拥塞、IPv6 或 NAT64，**这不是 50% 现实成功率**。
- 10000 个同时留存的房间在单进程内存模型中匹配完成；Python tracemalloc 记录约 8.02 MiB 应用对象、2.288s（含内存跟踪），不含 Python 进程基线、内核缓冲、真实网络或服务器安全防护。因此不是 VPS 性能承诺。
- 如果 100 对玩家每秒开始一场、无重试，约 400 请求包/秒、400 响应包/秒，约 93.6 KB/s（IPv4、仅 IP/UDP 和应用层；网络双向合计）。TTL 90 秒约留存 9000 对，接近默认 10000 上限。10 万同时在线并不等于 10 万次/秒建联，节点压力看新增和重连频率，不看游戏帧数。

原始记录见 TEST_RESULTS_v0.2.txt、RESEARCH_RESULTS.txt。所有测试只使用本机或虚拟网络，无真实公网穿透结论。

## 下一步研究：把成功率做高，不把游戏流量交还给服务器

1. **先做真实候选组合**：从同一（必要时多个）游戏 socket 获取反射端点，交换经认证的局域网、原生 IPv6、PCP/NAT-PMP 外部端点；同步探测；保留已验证路径。用移动端系统提供的网络接口信息及 NAT64 PREF64 支持跨 IPv4/IPv6。网络切换时先试已知直连路径，仅所有路径丢失才重新做小型撮合。这是规划，不是已经实现。
2. **针对严格 NAT**：分别识别映射 EIM/ADM/APDM、过滤 EIF/ADF/APDF，不把所有 CGNAT 一概看成不可用。地址族切换、用户选择的合法网关映射、合规 IPv6 防火墙互开、TCP 候选各自有价值。若两个端点的 NAT 对外随机分配映射且不接受对方的报文，单节点观测无法得出对方专用映射；不要通过未经许可的公网端口扫描或伪造流量弥补。双端无任何可达路径时，严格零中继目标只能明确报建联失败。
3. **以成熟 ICE（禁用 TURN）为基准**：每种实际网络组合重复测试，统计邀请到握手完成比例、P50/P95 建联耗时、控制面报文数与字节、对战期间节点字节必须为零、真实游戏 RTT 与连接变更恢复率。只有在同一数据集上显著超过基线才能说技术突破。优先验证家宽互联、家宽与手机、两家不同移动运营商、IPv6/IPv4 混合、CGNAT 及 UDP 受限网。TLS/RFC 标准实现、安全审计、端上资源限制、用户知情的 IP 暴露、防作弊和公平结果是上线必需。
4. 再决定是否迁移至 Rust/C++ 和 Unity/Godot/Android/iOS。当前 Python 实现不是手游 SDK。完整公网产品建议尽可能采用经过验证的 ICE/STUN、成熟传输安全与拥塞控制组件，而非照搬这个研究协议。

## 参考

- [RFC 8445 ICE](https://www.rfc-editor.org/rfc/rfc8445.html) 与 [RFC 8489 STUN](https://www.rfc-editor.org/rfc/rfc8489.html)：反射候选、建立路径及验证。已有技术。
- [RFC 4787 NAT 映射与过滤行为](https://www.rfc-editor.org/rfc/rfc4787.html) 与 [RFC 5128](https://www.rfc-editor.org/rfc/rfc5128.html)：打洞条件及困难。
- [RFC 7648](https://www.rfc-editor.org/rfc/rfc7648.html)：PCP 上游级联，[RFC 8781](https://www.rfc-editor.org/rfc/rfc8781.html) / [RFC 9872](https://www.rfc-editor.org/rfc/rfc9872.html)：PREF64 发现及 NAT64。
- [2026 DCUtR 大规模测量研究](https://arxiv.org/abs/2604.12484)：4.4 百万次尝试、85,000+ 网络，报告在节点地址发现和中继预约均成功这一前提下打洞约 70% ±7.1%；这是 libp2p/IPFS 的样本与方法，不是所有网络的概率，也不是 ZeroDuel 的测量。DCUtR 仍依赖初始中继协商，与本项目无游戏中继要求不同。
