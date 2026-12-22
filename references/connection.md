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
- `TIMEOUT`、`NO_VALID_CARDS`、`CLI_ERROR_1` 或 `BAD_RESPONSE` 表示未取到可核实结果。脚本不自动重试。详情失败先保留卡片，写明原因。`NOT_VISIBLE` 表示页面没有可读评论，不能推断该帖的评论总数。不要为补齐榜单反复请求。
- 若有平台缺失，先保存可用数据。补查时用 `--sites douyin zhihu` 等参数指定缺站，关键词放在 `--` 后。rank.py 可以合并同一关键词一小时内的互补批次，自动用成功结果替换原来的失败记录。同一站只能有一次成功采集。所有归类编号以实际纳入的批次为准。

```powershell
python -B -X utf8 scripts/search.py --out '补查.json' --sites douyin zhihu -- '降噪耳机'
python -B -X utf8 scripts/dual.py prepare '候选.json' '补查.json' --out '证据.json'
```

小红书详情需要临时访问参数，仅供脚本当次在内存使用。报告使用去参原帖链接。如果站点限制直达，附笔记标题便于回查。不得把搜索页、外部摘要或其他平台的数字混进站内热度榜。

## 抖音与知乎

在已确认的正常页面，单帖 `EMPTY_RESULT`、`COMMENTS_CLOSED` 或 `NOT_VISIBLE` 只消耗本帖预算，不重新打开。连续两帖 `NOT_VISIBLE` 停止本站，知乎原词与补搜连续计数。遇登录、验证、拒绝访问、限流或无法确认的响应立即停止本站。详情尝试数、读到评论的帖子数和评论总量分开记录。

- 抖音通过独立临时标签读取页面已显示的一级评论。兼容带正文标记的布局和作者信息、正文、互动栏分开的布局。若没看到正文，只在原页面多等一次，不刷新、不展开楼中楼。评论为空不会自动反复打开视频。
- 知乎在已选 Chrome 连接的网页上核对搜索词并读取可见卡片。OpenCLI 扩展档在结果不足上限时最多向下浏览一次，不重新提交关键词。专栏从原文页的评论区读取，回答使用对应回答的评论适配器，均不主动展开回复。专用浏览器只保留可关联到当前内容的可见评论。无法判断层级时不得声称都是一级评论。
- 未显示评论数的结果仍可在本轮上限内抽查。明确零条则跳过。`EMPTY_RESULT` 表示没有返回公开评论，`COMMENTS_CLOSED` 表示页面提示评论已关闭，`NOT_VISIBLE` 表示没有读到可见正文。输入框、占位符、操作栏都不作为评论。这些状态均不能据以推断读者没有需求。
- 主页已登录与搜索、评论可用是三件事。`AUTH_REQUIRED` 表示遇到登录要求。请用户自行在已选浏览器完成登录，确认后再补查。`SECURITY_BLOCK`、`ACCESS_DENIED`、`RATE_LIMITED` 分别表示验证、访问受限和限流，停止该站。`PAGE_NOT_READY` 表示未识别到结果，不能断定未登录。`AUTH_OR_ACCESS` 表示评论适配器不能区分身份或权限问题，已读搜索结果仍保留。不要据此切换账号、修改浏览器安全设置或索取 Cookie。

## 账号风险

仅在平台规则允许或有相应授权的范围内使用在线适配器。登录、只读、低频、专用窗口和换号均不能保证免于风控。不要设置定时抓取、轮换账号、重试验证、破解限制或规避访问控制。采样上限是产品选择，平台没有据此承诺安全阈值。没有合适权限时可分析用户有权使用的导出或已有候选文件。不得把回放说成实时检索。

- [抖音用户服务协议](https://www.douyin.com/draft/douyin_agreement/douyin_agreement_user.html?id=6773906068725565448) 第 5.1、7.1 条涉及自动化工具、限制功能及永久关闭账号。另见[抖音规则中心](https://www.douyin.com/rule/policy)。
- [小红书用户服务协议](https://agree.xiaohongshu.com/h5/terms/ZXXY20220331001/-1) 第 4.1、5.1 条涉及未经许可的第三方工具、非法抓取和账号处置。可对照[协议存档](https://termshub.cn/public/version/5261)。
- [知乎协议](https://www.zhihu.com/plainterms) 规定违规时平台可暂停或终止使用权。对具体采集方式，以当前适用协议和平台许可为准。
