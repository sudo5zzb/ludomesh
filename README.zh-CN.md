# LudoMesh · Constellation · 星群架构

**v0.8.0-beta.1：面向实际游戏开发者的 SDK 候选版（非正式生产认证）**

本版本不以扩大研究模拟人数作为完成标准。它提供真实 WebRTC 数据通道、
2–16 人亲友房间、可选极轻量信令、确定性输入同步、有限预测回滚、状态校验、
参与者协助 ICE 重协商、TypeScript 类型及真实终端/浏览器游戏示例。
**游戏阶段不需要开发者维护服务器，无 TURN 游戏转发。**
对战网络走浏览器 WebRTC 或 Node 可选的 Werift 实现。历史星群区域/大世界
研究作为独立参考保留，尚未与该 SDK 生产运行时贯通。

> 本地 Node 实际 UDP 测试与浏览器界面测试通过；受本机网络接口枚举限制，
> Chromium 完整直连失败；未进行独立公网、多运营商和完整商用安全审计。
> 这是功能可用的开发者 beta，不宣称所有网络、所有浏览器或商业游戏都已验证。

## 五分钟启动（Node 20+，开发机）

浏览器 SDK 与信令服务支持 Node 20+；Node 终端对战及可选 Werift WebRTC 适配器需要 Node 22+。

```bash
npm ci
npm start
```

打开 `http://127.0.0.1:8787`。创建房间邀请，复制给伙伴，双方加入；
可用同一开发机不同浏览器窗口试验。默认不调用公共 STUN。跨设备采用真实
HTTPS 静态站与 HTTPS 信令地址；局域网每台设备也可运行本地网页后手工
交换双端 Offer/Answer。**不能把远端 HTTP 局域网 IP 当作安全浏览器上下文。**

### 已验证的直接可用 Node 终端方式

终端 A：

```bash
node examples/node/duel.mjs host --local
```

终端 B：

```bash
node examples/node/duel.mjs join --local --invite 'A输出的INVITE'
```

把 B 输出的 ANSWER 粘贴到 A。随后输入 a / d / f 回车移动攻击，q 退出。
此方式一局不访问任何信令服务（需要交换两张包含地址的大代码）。
跨设备移除 --local 选项，允许使用当前网络接口；可选
`--stun stun:stun.cloudflare.com:3478`，该服务只参与候选地址发现。
如果真实网络不存在直接可达路径，双方可能无法连接。

### 浏览器 / TypeScript 游戏接入

安装从源码本地打包（未发布 npm 注册表）：

```bash
npm pack --pack-destination .
npm install ./ludomesh-0.8.0-beta.1.tgz --omit=optional
```

```ts
import { createRoomInvite, connectRoom, Lockstep } from "ludomesh";

// 组织者创建私密邀请并分享；每个参与者执行 connectRoom
const invite = createRoomInvite(2);
const room = await connectRoom(invite, {
  signalingUrl: "https://your-signaling.example",
  // iceServers: [{ urls: "stun:stun.cloudflare.com:3478" }], // 自愿使用
});
room.on("message", ({ from, data }) => console.log(from, data));
room.broadcast("hello world", { channel: "reliable" });

// 无游戏服务器的确定性模拟；每个参与者安装同一套规则
const game = new Lockstep(room, {
  initialState: { position: 0 },
  reduce: (state, inputs) => ({ position: state.position + inputs.reduce((a,b)=>a+b,0) }),
  validateInput: x => x >= -1 && x <= 1,
  neutralInput: 0,
  maxRollback: 8,
  gameId: "match-1"
});
const timer = setInterval(() => {
  game.poll();
  game.submit(1);     // false 表示未 ready 或超出预测窗口，应等待，不丢输入顺序
  render(game.view);  // 本地预测；game.state 是已确认状态
}, 50);
// 离开：clearInterval(timer); game.close(); room.close();
```

上例中 render 是开发者自己的渲染函数。Node/Electron 可选适配器：
```js
import { nodeRtcFactory } from "ludomesh/node";
const rtcFactory = nodeRtcFactory();
const room = await connectRoom(invite, { signalingUrl, rtcFactory });
```
Node/Electron 需保留可选 werift 依赖（浏览器不需要它）。
完整 API 见 [开发者指南](docs/SDK.md)。

## 设计与验证

- **零信令双端**：私下交换 Offer / Answer，不依靠开发者服务；直接 WebRTC。
- **多人自动组房**：轻量 HTTP 信令仅交换不透明的加密 SDP；本次实际 10/16
  人测试每人3个请求、一局30/48次，组房后停止信令进程，游戏仍继续。
- **可靠 / 低延迟通道**：原生 SCTP 可靠通道与不重传快通道；高水位返回 false，
  有界缓冲，拒绝超大消息。应用规则、负载、速率由开发者确定。
- **状态同步**：游戏 ready 屏障、固定帧确定性输入、预测与确认分离、冲突/哈希不一致
  停止；没有中央游戏主机。参与者转发仅用于 ICE 重协商信令，不转发游戏包。
- **资源模型**：2–16 全互联；多人最坏流量随人数平方增长，不能宣称此模式支持
  千人低延迟。区域星群是独立研究，需要进一步统一运行时。

详见 [验收报告](docs/RESULTS.md) · [部署与成本](docs/DEPLOY.md) ·
[生产门槛](docs/RELEASE_GATES.md) · [安全](SECURITY.md)。

当前源码公开于 GitHub，采用 [Apache-2.0](LICENSE)；npm 注册表尚未发布。

## 公网直连可靠性候选 (0.9.0-alpha.1)

新增 ZDR2 有界协商重试、ICE 候选预检、失败前隐私诊断和全端验证门槛。v1 API 保留。默认不使用任何公共 STUN；应用明确配置时才进行地址发现：

```js
import {createAdaptiveInvite, connectAdaptiveRoom, probeDirectPaths} from "ludomesh";
const profiles = [
  {iceServers:[{urls:"stun:stun.cloudflare.com:3478"}], connectionTimeout:18000},
  {iceServers:[{urls:"stun:stun.l.google.com:19302"}], connectionTimeout:25000}
];
const probe = await probeDirectPaths({profiles}); // 本机发现，不等于公网对端可达
const invite = createAdaptiveInvite(2,{attempts:2}); // 私下分享给另一端
const room = await connectAdaptiveRoom(invite,{signalingUrl:location.origin,profiles});
console.log(room.connectionDiagnostics);
```

新协议的首轮建连通常为 4 次请求/客户端；重试会增加建连请求。游戏过程中仍无信令。使用 Node 信令服务器或 SQLite Durable Object 适配器。生产验收边界与本地测试记录见 [公网可靠性验收](docs/PUBLIC-NETWORK-ACCEPTANCE.zh-CN.md)。未达到真实公网生产发布门槛。

## Pulse v3 研发分支（非生产发行）
真实消费网络失败后独立重构：`createPulseInvite` / `connectPulseRoom` 与 `ZDR3` 邀请使用增量 ICE 信箱和双向数据挑战，独立运行，无 TURN。详见 [Pulse v3 证据、实现与验收](docs/PULSE-V3.zh-CN.md)。旧 v2 API 仍保留。原生端新增 `discoverUdpMapping`，仅测可观察到的映射差异，不推断完整 NAT 类型。
