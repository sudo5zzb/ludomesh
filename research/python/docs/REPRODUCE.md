# 完整复现手册

## 安装和检查

在项目根目录，Python 3.10+，先安装 requirements.txt。本次环境的依赖版本记录于
ENVIRONMENT-v0.7.txt 和 requirements-tested.txt；后者是可选的复现实验依赖版本，
不是所有系统的安全更新锁定承诺。Linux/macOS 执行：

```bash
python -m unittest discover -s tests -v
PYTHONPATH=. python tests/benchmark_field_rules.py
PYTHONPATH=. python tests/benchmark_field_net.py
python -m zeroduel.field_live --n 128 --trace 8,16,32,64,128,64,32,16,8 --loss .1 --jitter
```

Windows PowerShell 使用 `$env:PYTHONPATH='.'`。实际进程的时延取决于机器资源，
模拟固定种子确定网络条件，但是 CPU wall 时间不应跨不同机器横比；
仿真槽上传限制为每50ms 128/64 KiB/s 上限，包估计增加83B；
实际 IPv4 UDP 加密路径的估计头部为64B，不能混用两组字节值。
同一比较使用相同固定迹线、损失、上传上限和游戏规则。真实UDP实验的
故障为发送前注入，包统计包含尝试次数和实际 sendto 次数。

## 以前的实验

各版本 README 和 RESEARCH 文档保留所有命令。原始记录可能来自旧版本，
文件名字和版本说明区分；`FIELD_NETWORK_PRE_REPLAY_RESULTS.jsonl`、
`FIELD_ADAPTIVE_PRE_REPLAY_RESULT.json`及`FIELD_LIVE*_PRE_REPLAY_RESULTS.jsonl`
是加入本地重放之前的对照，不是当前候选版最终运行记录。
新版本记录在 FIELD_NETWORK_RESULTS.jsonl / FIELD_LIVE128_FAULT_RESULTS.jsonl。
不能把历史 2048 模拟分区等同于 2048 个真公网同一会战。

## 外部实测计划（无需开发者常驻服务器）

1. 首先两台不同网络设备交换私密邀请，测直连是否成功、握手耗时、路径、
   可选 STUN 请求数及进入游戏后第三方请求数。
2. 使用固定设备组合依次测试 IPv6 双端、IPv4 家宽、IPv4 手机热点、
   家宽↔蜂窝、校园/企业网络。每种至少30次，记录网络类型（不要公开 IP）。
3. 同一设备与网络使用标准 ICE direct-only（关闭 TURN 使用）作建联对照，
   固定最大等待时间、允许的地址发现服务以及候选交换方式；再比较允许
   TURN 的成功率和实测成本作为另一项业务对照，不混为「纯直连」。
4. 在相同设备工况测试 5v5 / 32 / 128（密度分别控制），每组30分钟，
   损失和抖动按接入链路记录；模拟中未提交均计为超时，真实用户体验测
   可见操作延迟、确认延迟、预测回滚面积、最低座位命中率、CPU、网络、
   电量和恢复时间。
5. 断链、漫游、进退房、双签、错误状态和故障时验证各自日志，不能通过
   隐藏失败样本美化指标。公平竞争的共识和反作弊另行验收。

本机可复现只能证明所测协议和条件，不是全球直连成功率。

附加：手动邀请与各端独立密钥的16端流程、本机256端单热点验证：

    PYTHONPATH=. python tests/field_manual_room_demo.py --n 16
    python -m zeroduel.field_live --n 256 --trace 256 --mode stripe --loss .1 --jitter

256端需要足够CPU、内存及进程数限制，建议先16/32端。测试启动器不在游戏网络路径上。

    python -m zeroduel.constellation_sim --n 4096 --frames 12 --period 4 --seed 4 --loss .1 --cap 128 --correlated
    PYTHONPATH=. python tests/field_manual_room_demo.py --n 16 --stun

4096区模拟在本环境约153秒。STUN测试服务仅本机fixture，启动器先关闭服务，
再交换最终清单；未向公共地址发送任何请求。
