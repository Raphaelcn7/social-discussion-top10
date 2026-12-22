# 连接与恢复

运行 `scripts/accounts.py list` 确认所选账号类型。先处理对应模式的连接问题。不同账号之间不自动回退。

- `browser` 使用安装器准备的独立窗口。执行 `python scripts/setup_skill.py --in-place --mode browser` 可自检或补齐环境。用 `python scripts/accounts.py login 别名 --sites zhihu` 等命令只让用户登录缺失站点，完成后关闭专用窗口。账号数据与脚本分开保存。
- `agent` 使用[浏览器采集](browser.md)。
- `opencli` 使用下列连接方式。只在用户选择该方式时才需要 OpenCLI 及其扩展。

1. 准备 [Python](https://www.python.org/downloads/) 3.10 或以上版本。OpenCLI 采集和排名脚本只用标准库。
2. 参照 [OpenCLI 官方安装说明](https://github.com/jackwener/OpenCLI#quick-start) 安装命令和 Browser Bridge 浏览器扩展。使用 npm 时需 Node.js 20.18.1 及以上，再运行 `npm install -g @jackwener/opencli`。在 Agent 实际使用的终端检查 `opencli --version`、`opencli doctor` 和 `opencli profile list`。Windows 实测版本为 OpenCLI 1.8.6。其他版本可用 `opencli douyin search --help` 等命令核对是否提供相同参数。
3. 保持 Chrome 打开，在该浏览器自行登录三站。多连接时用 `--profile` 指定用户选定的连接。让用户在官网处理登录要求。无需分享浏览器配置。

- 缺少命令或报 `OPENCLI_LAUNCHER` 时检查 `opencli --version`、`Get-Command opencli.cmd,node`。Windows 脚本直接把参数传给 Node，避免批处理解释关键词和链接中的特殊字符。未授权时不安装新软件。
- `BRIDGE_OFFLINE` 或 `PROFILE_NEEDED` 时检查浏览器与扩展。多连接时 `opencli doctor` 可能报错，即使指定配置后可用。选择顺序为命令行 `--profile`、环境变量 `OPENCLI_PROFILE`、OpenCLI 默认设置。不要改全局默认或轮换账号。
- `AUTH_REQUIRED` 时请用户在同一 Chrome 自行打开对应官网完成登录或验证，然后只补查缺失平台。[小红书](https://www.xiaohongshu.com/) · [抖音](https://www.douyin.com/) · [知乎](https://www.zhihu.com/)。`SECURITY_BLOCK`、`RATE_LIMITED` 时停止该站，等验证完成或限流解除。禁止要求用户提交密码、验证码或 Cookie。
- `TIMEOUT`、`NO_VALID_CARDS` 或 `BAD_RESPONSE` 只说明未成功取到可核实结果。检查连接、相应 `opencli 平台名 search --help` 和页面状态。确定原因解决后再试一次。抖音搜索的通用错误 `CLI_ERROR_1` 已自动等待 10 秒复查一次，失败则停止，不追加重试。详情失败但已有搜索卡片时保留卡片，并说明取样范围。
- 若有平台缺失，先保存可用数据。补查时用 `--sites douyin zhihu` 等参数指定缺站，关键词放在 `--` 后。rank.py 可以合并同一关键词一小时内的互补批次，自动用成功结果替换原来的失败记录。同一站只能有一次成功采集。所有归类编号以实际纳入的批次为准。

```powershell
python -B -X utf8 scripts/search.py --out '补查.json' --sites douyin zhihu -- '降噪耳机'
python -B -X utf8 scripts/rank.py '候选.json' '归类.json' --add '补查.json' --out '热议榜.md'
```

小红书详情需要临时访问参数，仅供脚本当次在内存使用。报告使用去参原帖链接。如果站点限制直达，附笔记标题便于回查。不得把搜索页、外部摘要或其他平台的数字混进站内热度榜。
