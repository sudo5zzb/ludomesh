# 游戏开发者接入

## 真实设备快速验证

在同一 LAN 的两个终端安装项目，使用 README 的 host/join 命令。Linux/macOS
防火墙需允许自己的 UDP 游戏端口；不要求关闭防火墙或将设备暴露到公网。
若使用设备 IP 手动通告，选自己的可达地址，例如
`--advertise 192.168.1.20:5000 --port 5000`。公网需要真实可达路径；
某些网络即使双端都主动发送也无直连通路，不能保证邀请码本身可以穿透。

可选自办 rendezvous（仅建联）：

```bash
python -m zeroduel.rendezvous --help
python -m zeroduel.cli host --rendezvous 服务器IP:端口
python -m zeroduel.cli join --invite 'ZD2....' --rendezvous 服务器IP:端口
```

本地/公网地址手工交换 ZD1 不需要服务；短码 ZD2 需要玩家双方知道同一可达
服务。STUN 只发现映射，不替代交换邀请；实际 DNS 和公共 STUN 可用性由
用户环境决定。游戏开始后不为连接保活调用第三方，玩家互相发送游戏包。

## SDK：两端

```python
from zeroduel.sdk import GameSession

# A:
a = GameSession.host(advertise="192.168.1.20")
print(a.card) # 仅私下发给 B

# B（另一台设备）：b = GameSession.join(invite, advertise="192.168.1.21")
# B 打印 b.card，把答案发给 A
# A: a.accept_answer(answer)
# 主循环：每 5–15ms 调用 a.poll()
# 连接后每 1/30 秒调用 a.submit(command)；0–5 是 demo 输入
# a.state 提供确定性 HP、位置、帧、哈希等
# a.flush() 强制送出未满批次的可靠修复数据；退出 a.close()
```

若要自定义游戏，`Peer` 提供 `send_reliable(bytes)`、`send_snapshot(bytes)`、
`send_input(frame, bytes)`、`tick()`，分别用于可靠顺序事件、最新状态、
紧凑输入及接收事件。可靠消息窗口小，满则 BufferError；每帧输入是紧凑记录。
自己的游戏必须规定确定性状态转移、回放、防重复、失败/超时策略和状态校验。
不要把未经签名的通用事件当全局交易凭证。

## 5v5 和大地图

`python -m zeroduel.swarm_room --help` 查看该模式的组房命令，
new → 各端 join → 收集 10 张私密 join card → manifest → 粘贴到每端。
这是预先固定名单的 5v5 脚本竞技场，不是完整 MOBA 产品。
`python -m zeroduel.swarm_live --help` 和 
`python -m zeroduel.constellation_live --help` 为本地多进程验证。
跨区迁移原语在 handoff.py，自动跨区移动并非已经生产就绪。

## 最新作用场实验接入

`FieldPeer.start(plan, now, seed)` 生成研究迹线；
`FieldPeer.receive(src, bytes, now)` 安装验证记录并重放；
`FieldPeer.tick(now, emit)` 发送待确认消息。 
`view_hp` 为本地可预测 HP，`hp` 为已确认 HP，`hp_trace` 为确认序列，
`pair_roots` 为全场效果向量哈希。
暂时只有预设迹线、固定名单及可加矩形范围规则；实际游戏需在固定 tick 上
以验证过的移动/技能输入替换 actor_for。当前没有稳定的跨模式生产 API；
将本包当可运行研究样例，不要直接用于付费、排位或商业经济系统。

## v0.7 手工星群房间（8、16、32……至256端）

不用启动器集中生成各端私钥。各端独立创建密钥和本机 UDP socket，并仅共享签名卡片。

1. 任一玩家运行 `python -m zeroduel.field_room new`，私下分发 ZDG4 邀请。
2. 每个玩家运行 `python -m zeroduel.field_room join --invite 'ZDG4....' --advertise 自己的可达IPv4`。
   保持进程运行，将 JOIN_CARD 私下发给组织者。
3. 组织者将所有卡片按座位顺序写入 cards.txt（一行一张），运行
   `python -m zeroduel.field_room manifest --invite 'ZDG4....' --cards cards.txt --trace 8,16,8 --start-in 60`（示例16名玩家）。
   把输出的 ZDF7 清单发给全部玩家，各端粘贴后回车。所有人核对 ROOM_DIGEST。
4. 到约定时间各端直接通过已交换的端点发送签名输入，并独立输出确认信息。
   该模式采用脚本动作，尚未接入真实玩家移动操作；需要已知可达IPv4地址，
   没有自动NAT候选竞速。在相互可达的LAN使用最简单。

如已知映射后的公网端点，可用 --endpoint IP:port 替代 --advertise；可选 --stun host:port 在同一个游戏 socket 上发现一个 IPv4 映射候选，不会交换名单、不保证穿透、不会转发游戏包。尚未独立公网测试。
