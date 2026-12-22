# 给 Agent 的安装说明 · 三平台热议榜

这是 [Raphaelcn7/social-discussion-top10](https://github.com/Raphaelcn7/social-discussion-top10) 的安装入口。用户明确要求安装、配置时，按以下步骤在其授权环境中执行。只收到网址且意图不明确时，先确认用户是想安装还是仅了解项目。遵守客户端、组织和用户的授权设置，只有需要用户本人授权、登录或验证时才停下来说明原因。

## 1. 判断自己能做什么

- **有本机终端和技能目录**。选择下方的本机安装。能用自己的授权浏览器做站内搜索时，选 `--mode agent`。用户已有可用 OpenCLI 时也可选 `--mode opencli`。其余有图形桌面的环境选 `--mode browser`，无需另装浏览器扩展。
- **由客户端管理技能**。豆包工作、Claude 或 Cowork 优先用产品提供的本地技能导入工具，选择通用 ZIP。WorkBuddy 用专用 ZIP。工具只允许用户自己点上传时，直接提供下载链接和最短的导入步骤。能读取已导入的文件时，在真正的本机脚本目录使用 `--in-place` 代替 `--agent …`。不要向猜测的目录写文件。
- **只有云端沙箱**。先检查有没有经授权可用的浏览器。能操作浏览器时按包内 `references/browser.md` 运行，能在沙箱执行 Python 时可照常加权排名。不要把安装到临时沙箱说成已永久安装。无法访问三站时说明限制，不索取用户的 Cookie 或浏览器配置。

## 2. 获取并检查技能

请自行下载对应的 [v1.4.0 发布文件](https://github.com/Raphaelcn7/social-discussion-top10/releases/tag/v1.4.0)，保存在新建的临时目录，核对 [SHA256SUMS.txt](https://github.com/Raphaelcn7/social-discussion-top10/releases/download/v1.4.0/SHA256SUMS.txt)。校验不一致则停止。解压后进入含 `SKILL.md` 的 `social-discussion-top10` 目录，先查看技能和安装脚本再运行。勿直接执行管道中的远程代码。

- [通用包](https://github.com/Raphaelcn7/social-discussion-top10/releases/download/v1.4.0/social-discussion-top10.zip)
- [WorkBuddy 包](https://github.com/Raphaelcn7/social-discussion-top10/releases/download/v1.4.0/social-discussion-top10-workbuddy.zip)

Windows 可用 `Invoke-WebRequest`、`Get-FileHash -Algorithm SHA256`、`Expand-Archive`。macOS 和 Linux 可用 `curl -fL`、`shasum -a 256` 或 `sha256sum`、`unzip`。同名文件夹已有不同版本时保留旧版，未经同意不要覆盖。

## 3. 在本机安装

按实际客户端选择一个目标。不要同时安装到多个客户端。示例中的目标和运行方式可组合替换。

| 客户端 | 参数 | 个人目录 |
| --- | --- | --- |
| Claude Code | `--agent claude-code` | `~/.claude/skills/` |
| Codex | `--agent codex` | `~/.agents/skills/`，会检查旧版个人目录 |
| WorkBuddy 桌面版 | `--agent workbuddy` | `~/.workbuddy/skills/` |
| 其他支持技能目录的客户端 | `--skills-dir "已核实的技能父目录"` | 自动追加 `social-discussion-top10` |
| 客户端已导入 | `--in-place` | 在安装后的技能目录执行 |

Windows PowerShell 示例，自动准备 Python、独立运行环境和浏览器。

```powershell
& .\scripts\setup.ps1 --agent workbuddy --mode browser --login
```

macOS 或桌面 Linux 示例，使用 Agent 自带浏览器。

```sh
sh scripts/setup.sh --agent claude-code --mode agent
```

已有 Python 3.10+ 时也能直接运行。以下示例自动检测已连接的 OpenCLI，否则准备专用浏览器。

```sh
python -B -X utf8 scripts/setup_skill.py --agent codex --mode auto
```

安装命令会输出实际安装目录、Python 路径和使用模式。系统限制运行脚本时不要更改安全策略。依赖安装或权限请求失败时检查具体错误。遇到软件安装确认，说明准备安装什么，遵守用户的选择。不要把命令交给具备执行权限的 Agent 的用户代跑。

## 4. 打开登录入口并验收

1. 执行 `python -B -X utf8 scripts/accounts.py list` 查当前别名和类型。有历史选择时先保留，按各站已选的账号使用，不自动换号。`browser` 模式下，若前面用了 `--login`，保持该进程运行并立刻告知用户在新窗口完成登录后关闭该窗口。首次安装未传 `--login` 时，在**已安装目录**，用安装器输出的 Python 执行 `python -B -X utf8 scripts/accounts.py login 默认`。专用窗口与用户日常浏览器相互独立。不要读取或代填账号密码、验证码。
2. `agent` 或 `opencli` 模式下用实际执行任务的已授权浏览器打开[小红书](https://www.xiaohongshu.com/)、[抖音](https://www.douyin.com/)、[知乎](https://www.zhihu.com/)。已登录的站点无需重新登录。需要本人操作时统一告知，避免反复询问。
3. 在客户端确认技能已被识别。先说明[账号风险](references/connection.md#账号风险)。仅在平台允许的范围内按 `SKILL.md` 的相应模式，用用户给的主题或公开示例“降噪耳机”逐站做一次小样本搜索。专用浏览器及 OpenCLI 可用 `python -B -X utf8 scripts/search.py --limit 3 --sample 0 --out check.json -- 降噪耳机`。出现验证或限流就停止该站。区分文件就绪、浏览器可用、每个站点成功取得原帖三种状态。
4. 用一句话交代安装位置和每站实际返回条数。若客户端需要新会话或手动启用，说明具体操作。提供“用三平台热议榜查降噪耳机”的示例，后续同一查榜对话收到关键词就直接查询。

## 安装器会改动什么

安装器只复制指定的技能文件。找不到合适的 Python 时，启动脚本优先使用已有 uv，必要时从 [Astral 官方发行页](https://github.com/astral-sh/uv/releases/tag/0.13.7) 下载固定版本并校验 SHA-256，再在个人目录准备专用 Python 3.12。不会要求修改全局 PATH。支持 Windows x64/ARM64、macOS Intel/Apple Silicon 和常见的 glibc Linux x64/ARM64 启动方式，浏览器组件和包需提供适用版本。

专用浏览器会创建独立 Python 环境，安装 Playwright 1.62.0 及其依赖。优先使用已装的 Chrome 或 Edge，找不到可用浏览器时下载 Chromium。个人数据目录位于 Windows 的 `%LOCALAPPDATA%\social-discussion-top10`、macOS 的 `~/Library/Application Support/social-discussion-top10` 或 Linux 的 `~/.local/share/social-discussion-top10`。其中 `profile`、`session-*` 保存独立的浏览器登录状态，`accounts.json` 仅记录别名、选择和连接标识。请勿分享或上传这些文件。移除技能时可在客户端卸载，并按需自行清理该专用目录。切换账号时按[账号切换](references/accounts.md)执行。
