# SDK 指南

## 1. 两种建联方式

### 无任何中间服务
`createPeerInvite(options)` 返回 {link,invite,accept(answer)}；
`joinPeerInvite(invite,options)` 返回 {link,answer}。把完整 invite 传给伙伴，
把 answer 传回。用 `link.waitConnected()` 确认三条通道真正打开；
`link.close()` 退出。邀请是秘密，不应该公开发布或写入 URL 查询参数。

```js
const host = await createPeerInvite(); // 双端皆选择同样的可选冰候选服务
// send host.invite to partner out-of-band
const joined = await joinPeerInvite(inviteReceived);
// send joined.answer back to host
await host.accept(answerReceived);
await host.link.waitConnected();
```

### 2–16 人房间，信令可关闭
任一玩家 createRoomInvite(capacity)，私下把同一邀请码分享给成员。
各端 connectRoom(invite,{signalingUrl,iceServers,rtcFactory})；名单满后一次性封闭。
步骤 join→offer→answer，每一步通常一次 HTTP 请求（等待超时会重试）。
信令服务长轮询，不常驻游戏路径。名单已封闭时不能任意新增或更换玩家。
如果玩家在封闭名单前取消，客户端 best-effort leave；已封闭后如果组房失败，
建议丢弃邀请码并新建房间。只接受 HTTPS 信令，localhost 开发例外。
AbortSignal 可取消 setup；超时会关闭已建立的链接。

## 2. 通道与事件

| 函数 | 行为 |
|---|---|
| PeerLink.send(data,{channel:"reliable"}) | 有序可靠，最大16384字节 |
| PeerLink.send(data,{channel:"fast"}) | 无序、maxRetransmits=0，最大1200字节 |
| Room.send(peerId, data, options) | 单个已知成员 |
| Room.broadcast(data, options) | 返回 peerId→boolean 的送入队列结果 |
| stats() | RTT、候选地址类型、选中候选对字节数、丢弃/背压统计 |
| on("message", ...) | PeerLink: data/channel；Room: from/data/channel |
| on("peerState", ...) | Room 各链接 connected/disconnected/failed/closed |
| close() | 释放连接、重协商定时器、监听器 |

send 返回 true 只代表进入本地传输队列，不代表对方应用已经应用消息。
返回 false 代表不可用/超出高水位，调用方负责退避、覆盖旧状态或重试关键事件。
control 通道为 SDK 重协商专用，不要把游戏事件放入。
默认空 STUN 列表，没有隐藏 TURN。接口拒绝 TURN URL。

## 3. 同步/预测

Lockstep 是可选的亲友游戏确定性输入引擎：
- 所有成员安装相同游戏规则、初始状态与 gameId。ready 屏障避免晚安装监听器漏帧。
- 每调用 submit 提交一个连续整数输入，支持 -32768..32767 并使用自定义校验。
  如果返回 false，应用下一帧仍应按原顺序等待；不要强行跳过。
- 快通道发送最近8帧历史；可靠通道提交帧，允许有序重试和队列上限。
- 输入都收到才推进 confirmedFrame/state；view/viewFrame 是最多8帧的预测视图。
  收到晚输入会重建预测；超过窗口不继续假装前进。
- 哈希不同或冲突输入时 emit desync，停止继续确认。默认32位非密码哈希用于
  非恶意错误检测，不是安全结算证明。需要时传自己的同步 hash 函数。
- reduce 应为确定性的纯状态转移；使用整数或经过验证的固定点数，
  不使用 Date.now、Math.random、浮点跨平台不确定物理或设备渲染状态。
  输入数组按 room.roster 座位排序。状态应可 structuredClone、可稳定序列化。
- 每一场使用不同 gameId；结束 close 后再构建新的游戏对象。
- 用户离开或彻底失联时当前锁步会停；无需伪造远端输入。
  不具备已验证的动态补位、掉线投票或崩溃后重新加入状态快照。

## 4. 断线与重协商

PeerLink.offer({restart:true}) → answer → accept 通过可信手工交换实现重新协商。
Room.restartPeer(id) 通过另一仍连接的参与者转发加密 ICE offer/answer，
不传游戏包，不要求信令服务在线。也可在原链接仍可用时传递信令。
两端断裂且没有其他可达参与者时无法自动交换新候选；新邀请重新连接。
ICE 重协商不能保证所有网络状态均恢复。当前真实测试验证了信令关闭后
仍健康的连接上发起重新协商；实际网络切换与应用崩溃恢复是上线前门槛。

## 5. 引擎适配

标准浏览器 ESM 与 TS 声明；可选 Node/Electron WebRTC 适配器。
Unity、Unreal、Godot、移动原生 SDK 未实现。不能声称全平台可直接使用。
浏览器应用可静态部署，无付费游戏服务器；信令可由自有 HTTPS 服务轻量托管，
或在双端手动方式中完全省略。开发者自己写玩法 UI、音视频、支付与平台合规。
