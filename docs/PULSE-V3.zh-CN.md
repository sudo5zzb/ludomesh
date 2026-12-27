# LudoMesh Pulse v3：先证明路径，再开始游戏
状态：0.10.0-alpha.3（单建连通道实验分支，不等于线上 alpha.2），独立研发候选。尚未通过消费网络验收，不是生产版。

## 真实失败证据（2026-12-27）
两次手机/PC 建连均完成加密信令，但 ICE 未成功。手机随后与独立 Linux 云机器实测：云侧两轮均有 1 个 host/UDP/IPv4、2 个 srflx/UDP/IPv4；手机有 1 个 host/UDP/IPv4 和 1 个 srflx/UDP/IPv4；云侧每轮统计 2 次连通性检查、0 次响应。手机 STUN 701 与收集超时同时出现，所以不能推断全部 STUN 完全不通，亦不能单凭该数据认定运营商采用指定 NAT 类型。
原版 v2：等待本地 gathering 完成或固定时限，再交换整份 SDP；后续候选不会跨端补发。所有玩家等待 room-wide offer/answer barrier。
v3 不是调长超时，而是改变时序与成功定义。

## 新内核
1. 邀请使用 ZDR3，v1/v2 保留。一次有界 roster rendezvous。之后每端 push / pull 两条独立信令流。每对连接有序的 AES-GCM 密文 envelope，AAD 绑定 room、round、sender、recipient、sequence。独立边不等待其他边生成 offer。
2. SDP 初始描述尽早提交；真实 ICE 事件按批次交换增量候选，包括 late candidate 和 end-of-candidates。SDP 内已公布候选去重。Browser 原生栈负责 ICE 检查、候选优先级、DTLS/SCTP；Native Werift 可能在 setLocalDescription 内进行自己的收集，故其早期行为必须实测。
3. 不主动丢弃 IPv6 或公网 candidate；不强制暴露浏览器隐藏的地址，不凭“本机有 IPv6”认定公网上可用。优先级交由 ICE 栈；当前没有独立 IPv6 栈或替代 UDP 实现。地址类型、实际候选统计、历史检查峰值分别记录（不保存原始地址）。
4. 连接成功必须满足全部预期的实际 DataChannel 开启，双方互相完成随机挑战和应答，再完成房间投票。失败触发逐边投票：只有双方都实测证明通过的连接才保留，下一代仅重建失败边（角色翻转），其它边用新的随机挑战再验证。整个房间仍须全部边就绪才开始游戏。投票后无持久信令；游戏包从不经信令服务。
5. 信箱有严格的端点/批次/序号/请求/内存/时间上限，重试重复包幂等，远端重复或乱序报错，候选类型 relay 明确拒绝。候选和私网地址只存在加密握手材料中，诊断导出只有类型与计数。公有信令服务仍需要实际部署级速率限制与独立安全复审。

## 原生 NAT 行为测量
`discoverUdpMapping({destinations:[{host,port},...],timeoutMs})` 使用同一个 IPv4 UDP socket，向用户明确配置的 2–4 个不同 STUN 目的地各测两次。判断“观察到目的地相关映射”“观察到跨地址/跨端口相同映射”“同一目的地重复测量发生变化”或“证据不足”。不导出实际地址。只测 Mapping，不测过滤策略，不等于可穿透，也不代表 WebRTC 浏览器底层使用的 socket。浏览器受限，不进行 UDP 裸 socket NAT 探测。此测量不进行端口扫描，也不发送游戏包。

## 测试与可证伪模型
- `npm test`：保留 v1/v2 回归，并检验 v3 独立边、消息顺序、批次幂等、安全界限、过期、DO 恢复、同一真实 UDP socket NAT 证据。
- `npm run test:pulse`：实际 Node/UDP/DTLS/SCTP，多端故障注入和延迟候选；测试特意将真实候选对 SDK 的可见时间延迟 2.2s，旧 v2 1s 收集时限失败，v3 增量获得候选后直连。此为受控 SDK 时序回归，不替代真实运营商场景。
- `npm run test:pulse:scale`：16 个实际 WebRTC 端点（每对独立 PeerConnection），120 条边，仅故意破坏一条边；保留 119 条已双向验证的边，第二轮只重建 1 条。成功后关闭信令服务再做 100 帧锁步校验和参与端辅助重协商。
- `npm run test:browser:pulse`：两独立 Chromium 实例，延迟 ICE 与正常 ICE 的 A/B 回归。Cloud runner 或本机浏览器不是国内消费网络证据。
- 实验台 `/pulse/`、开发环境 `/examples/pulse/index.html`。公共 STUN 仅由明确勾选启用。真实手机流量、家庭 Wi-Fi、IPv6-only/dual stack、多运营商、重复稳态长测仍是硬性验收。

## 诚实的后续重构路线
- 用一次性双工连接（例如 WebSocket）实现 setup mailbox 批次传输，评估一次 HTTP upgrade 相对于当前 push/pull 的开销；本版真实请求数高于 v2，需测量而不是宣称已满足每局 1–2 API 请求。
- 原生端探索直接多传输通道：IPv6、显式 NAT 映射发现、原生 UDP/QUIC、设备端路径迁移。在同一 socket 上用可验证的地址行为再选择策略。浏览器无法直接调用任意 UDP socket、PCP 或 UPnP，不能假装已支持。
- 大房间 full mesh 的 N(N−1)/2 边需要全成功，单边成功率不能直接当房间成功率。研究分区与稀疏图：只在开发者允许玩家帮助转发游戏数据时启用，并明确标记为参与端辅助模式，不算全员两两直连。两端之间如果所有允许路径均不通，没有第三个可达参与端，就必须明确失败；不能伪造 100% 直连。
- 生产门槛：按 PUBLIC-NETWORK-ACCEPTANCE.zh-CN.md 的网络矩阵独立重复，每种失败保留；零游戏信令和零中继为强制；公布连通率、P50/P95、掉线/重连、带宽和成本。不因系统测试为绿就发布生产级声明。

## 参考标准
- [RFC 8838](https://www.rfc-editor.org/rfc/rfc8838.html)（增量 ICE）
- [RFC 8445](https://www.rfc-editor.org/rfc/rfc8445.html)（ICE）
- [RFC 5780](https://www.rfc-editor.org/rfc/rfc5780.html)（实验性的 NAT 行为发现，本文仅实现映射证据子集）
- [RFC 8656](https://www.rfc-editor.org/rfc/rfc8656.html)（TURN；LudoMesh 直连模式明确不使用）

## 尚未达到的上限
保留边算法减少失败重建，不等于突破了逐对直连或 NAT 不可达边界；若已有保留边在提交期间断开，当前实现失败关闭而非错误宣布成功。大型稀疏图路由仍是下一阶段。

## 单次 HTTP Upgrade 的实验分支（尚未部署）
通过 `setupTransport:"socket"` 复用同一个已认证的短期 WebSocket 做建连信箱；浏览器零依赖，Node 自建信令端可选 ws 依赖。建立连接和双向证明后立即关闭 socket；任何游戏消息不准走该服务。若网络拒绝 WebSocket，客户端回退 HTTPS，复用原 room/member/batch，已提交批次幂等。
本地真实测试 16 个端点：16 次 upgrade、0 个普通 HTTP 信令请求，250 条有界逻辑信令帧，完成后 activeSockets=0；119 条边保留，1 条重建，2400 次锁步状态校验，游戏零信令。并非服务器内部只处理 16 次：逻辑处理、持久化和短期打开连接的真实成本需单独度量。Cloudflare 真实 WebSocket 边缘负载和公网消费网络未验收。
公开部署前需要单独授权和边缘连接限制。此分支不改变已上线 alpha.2。
