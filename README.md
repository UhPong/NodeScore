# NodeScore 节点评分

Windows 桌面工具，按游戏网络质量和 AI 网站响应情况对比 v2rayN 的 VLESS 节点。支持搜索、收藏、批量测试、按列排序和查看最近一次结果。

## 安装与启动

Windows x64 用户可在 [Releases](https://github.com/UhPong/NodeScore/releases/latest) 下载 NodeScore-Windows-x64.zip。完整解压后双击 NodeScore.exe，保留同目录的 _internal 文件夹。首次启动选择可信的 v2rayN 目录。无需另装 Python。程序记住测试模式和采样档位，重复启动会尝试唤回已有窗口。首次发布的便携包未做代码签名。

从源码运行时使用 Windows 10/11、Python 3.10–3.13、系统 curl.exe 和自带 sing-box 的 v2rayN。下载源码 ZIP 后解压，在项目目录打开 PowerShell，执行

    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt

双击 start.cmd，点击「选择目录」，选择可信的 v2rayN 安装目录。工具会读取 guiConfigs/guiNDB.db 并运行 bin/sing_box/sing-box.exe。需要兼容的 ProfileItem 和 ProfileExItem 表结构。当前支持部分 TCP、WebSocket、TLS 和 REALITY 配置，其他传输或 VLESS 加密方式可能测试失败。

## 使用

- Ctrl+F 搜索，列表内 Ctrl+A 勾选当前筛选结果，空格切换高亮行的勾选状态。
- Ctrl+Enter 测试所选，优先使用全部勾选项，包括筛选隐藏的节点。测试列表只测当前筛选结果。
- Esc 停止，F5 刷新，双击节点查看测试时间和结果。

## 游戏评分 v2

快速、标准分别预热 1 次后测 10、30 包。深测同时建立两条 SOCKS5 UDP 会话，目标均为 Cloudflare STUN。A 组用 monotonic，B 组用 perf_counter，两组启动相差约半秒，每组预热 3 包，再每秒发 1 包，共 300 包。按事务 ID 匹配乱序回包，超过 2 秒计为超时。每批最多 6 个节点，约 5 分 5 秒。每个计时组独享一个 sing-box 进程，组内通过独立端口和路由同步向各节点发包。勾选 6 个节点后点「测试所选」即可同批对比。超过 6 个自动分批，最后一批只测剩余节点。综合深测完成所有 UDP 批次后再测 AI。两组共用网络，不能视为独立线路。

主表的深测延迟、抖动、超时率及 P95 来自 B 组，回包数合计两组。双击查看各组分数、P99、峰值、超时数和超过 100 / 150 ms 的次数。旧版游戏分保留并标记，建议对候选节点同档复测。游戏分是经验指标，无法代表具体 PUBG 服务器的实战延迟。

每组从 100 分扣除下列项目，四舍五入取整，最低 0 分。没有相邻有效回包时计 0 分。时间单位为毫秒，M 为有效回包延迟中位数。

- 基础延迟扣 0.22 × M，抖动扣相邻有效样本平均绝对差 × 0.8（上限 20），不跨超时计算。
- 超时每个百分点扣 7 分（上限 45）。P95 超出 M 的部分乘 0.12（上限 15）。
- 超过 max(100, M+40) 计一次，超过 max(150, M+80) 再计一次，合计次数除以发包数乘 180（上限 24）。
- 最高延迟超出 M+80 的部分乘 0.025（上限 12）。
- 深测最终分取较低组的 70% 加较高组的 30%，四舍五入。此权重用于优先考虑稳定性。

AI 测试匿名请求 ChatGPT、Claude 和 Gemini 网页，按 HTTP 状态及首字节耗时评分。403、限流和地区提示可能影响分数。结果无法预测登录状态或账号风险。TUN 和其他加速器可能改变实际路由。

## 数据与隐私

只读访问节点数据库，不切换活动节点。测试时通过标准输入向临时 sing-box 进程传递配置，仅监听本机回环地址。外部测试服务可看到请求出口 IP。目录设置、收藏及最近成绩保存在 %LOCALAPPDATA%\NodeScore，请勿公开该目录。测试失败时可能保留旧成绩，请查看状态与时间。
