# NodeScore 节点评分

Windows 桌面工具，按游戏网络质量和 AI 网站响应情况对比 v2rayN 的 VLESS 节点。支持搜索、收藏、批量测试、按列排序和查看最近一次结果。

## 安装与启动

使用 Windows 10/11、Python 3.10–3.13、系统 curl.exe 和自带 sing-box 的 v2rayN。下载源码 ZIP 后解压，在项目目录打开 PowerShell，执行

    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt

双击 start.cmd，点击「选择目录」，选择可信的 v2rayN 安装目录。工具会读取 guiConfigs/guiNDB.db 并运行 bin/sing_box/sing-box.exe。需要兼容的 ProfileItem 和 ProfileExItem 表结构。当前支持部分 TCP、WebSocket、TLS 和 REALITY 配置，其他传输或 VLESS 加密方式可能测试失败。

## 使用

- Ctrl+F 搜索，列表内 Ctrl+A 勾选当前筛选结果，空格切换高亮行的勾选状态。
- Ctrl+Enter 测试所选，优先使用全部勾选项，包括筛选隐藏的节点。测试列表只测当前筛选结果。
- Esc 停止，F5 刷新，双击节点查看测试时间和结果。

游戏测试通过节点向 Cloudflare STUN 发送 UDP 请求，预热后采样 10、30 或 300 次。按延迟中位数、相邻回包耗时差、超时比例和 P95 扣分。结果不能代表具体游戏服务器的对局延迟。

AI 测试匿名请求 ChatGPT、Claude 和 Gemini 网页，按 HTTP 状态及首字节耗时评分。403、限流和地区提示可能影响分数。结果无法预测登录状态或账号风险。TUN 和其他加速器可能改变实际路由。

## 数据与隐私

只读访问节点数据库，不切换活动节点。测试时通过标准输入向临时 sing-box 进程传递配置，仅监听本机回环地址。外部测试服务可看到请求出口 IP。目录设置、收藏及最近成绩保存在 %LOCALAPPDATA%\NodeScore，请勿公开该目录。测试失败时可能保留旧成绩，请查看状态与时间。
