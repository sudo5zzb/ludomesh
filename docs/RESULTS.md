# v0.8 验收结果（2026-12-27）

## 实际协议测试与边界

真实 Node WebRTC 使用可选 Werift 0.29.4：ICE 绑定本机UDP、DTLS/SCTP，
各玩家独立Node进程，选中host候选均无relay。测试环境网络仅loopback；
测试适配器显式选127.0.0.1。真实物理公网不是本次环境。快通道25%为
应用层注入丢弃（不是物理线路25%丢包），可靠通道实际SCTP。
信令进程在确认组房完成后关闭，然后经其他参与者转发重协商信令，
并开始脚本同步；启动器只发开始指令和收集结果，不转发游戏数据。

| 实验 | 玩家 / 确认帧 | 总建联请求 / 游戏中请求 | 验证 | 最差端P95计划时间至确认 |
|---|---|---|---|---:|
| 实际10进程，60秒 | 10 × 1200（20Hz） | 30 / 0 | 全部状态与独立oracle相同，3600次哈希匹配 | 215.1ms |
| 实际16进程，30秒 | 16 × 600（20Hz） | 48 / 0 | 全部状态与oracle相同，4800次哈希匹配 | 246.7ms |
| 实际10早期短测 | 10 × 120（20Hz） | 30 / 0 | 全部匹配，360次哈希匹配 | 23.6ms |

计划时间至确认包含进程调度、游戏时钟累积漂移、状态确认，不是 RTT。
10端和16端均在关闭信令后验证了 WebRTC ICE 重新协商（健康连接重启，
非物理断网）。结果在 evidence/REAL_WEBRTC_10_LONG_TEST.jsonl、evidence/REAL_WEBRTC_16_TEST.jsonl。
早期十端、十六端 ready 屏障前结果保留并区分。真实网络 1–10% 延迟、断网、
信道背压、物理设备耗电、移动网络漫游仍未达到验收门槛。

## 本机独立Node命令行
使用公开 SDK 的独立 terminal host/join，直接以私密 invite/answer 组房。
详见 evidence/NODE_CLI_RESULTS.json 和 evidence/REAL_WEBRTC_MANUAL_TEST.txt。

## 前端可用性与实际浏览器未通过项
Chrome 158 headless 加载真实页面、生成邀请码、校验非法邀请码、默认关闭
STUN，页面无错误（evidence/BROWSER_UI_RESULTS.txt）。截图 evidence/BROWSER_UI.png。
本环境仅loopback，系统接口枚举 socket.if_nameindex / uv_interface_addresses
返回 Operation not permitted。Chromium实际ICE无法获得候选，连接超时；
测试保留失败日志 evidence/BROWSER_E2E_RESULTS.txt。真实浏览器传输门槛未通过。
CI脚本在具备接口的真实Chrome环境运行独立双端与四端房间、停服后游戏同步。
未执行CI不能算通过。

## 代码与信令
9项 Node 单元/服务端回归通过；严格 TypeScript 声明编译通过；
npm audit 本次运行时依赖报告0已知漏洞，不是独立审计。
合成64并发房间测试的服务器RSS约71.9MB、256成员、768个HTTP请求，
640余毫秒完成，数据见 evidence/SIGNALING_LOAD_TEST.json。
用户可以安装本地npm包、运行Node E2E或静态Web示例；不能宣称全平台商业稳定。

## 技术依据
本次将研究代码与可快速接入的标准连接层区分：WebRTC协议已有多年标准化，
见 W3C [WebRTC Recommendation](https://www.w3.org/TR/webrtc/) 及
[IETF ICE RFC8445](https://datatracker.ietf.org/doc/html/rfc8445)。
现有标准提供 ICE、DTLS、SCTP 基础能力，项目创新候选是低资源组房、参与者
辅助重协商、无中心游戏权威与未来多尺度星群整合；不是首创WebRTC或P2P。

## 首次 GitHub CI 的新增证据

Release v0.8.0-beta.1 的 [CI](https://github.com/sudo5zzb/ludomesh/actions/runs/52065019893) 在 Linux/macOS/Windows 的 Node 22 和 24 六组测试全部通过。GitHub 的真实 Chromium 双独立浏览器直接连接和消息收发通过；四端浏览器用例随后在测试脚本中触发 CSP 的 eval 限制，尚未完成。Node 20 的可选 Werift 0.29.4 原生适配器需要 Node 22 或更新版本，CI 将 Node 20 的覆盖范围明确限制为无依赖核心及信令；Windows Node 20 的测试路径 glob 已改为显式文件名。主分支修复测试脚本，不回写已经发布的 beta 标签。
