# 三平台热议榜

给 AI 助手一个关键词，让它搜索小红书、抖音和知乎，把反复出现的问题合并，列出热度前十。每个话题都附讨论要点、各站样本数和原帖链接。

**[下载通用安装包](https://github.com/Raphaelcn7/social-discussion-top10/releases/latest/download/social-discussion-top10.zip)**　·　**[下载 WorkBuddy 安装包](https://github.com/Raphaelcn7/social-discussion-top10/releases/latest/download/social-discussion-top10-workbuddy.zip)**　·　[全部版本与校验值](https://github.com/Raphaelcn7/social-discussion-top10/releases)

## 第一次使用

下载上面的 ZIP。两个包的脚本相同，WorkBuddy 包多了中英文名称、说明和调用示例。请直接选对应安装包，GitHub 的源码压缩包包含开发文件。

| 你用的工具 | 导入方法 |
| --- | --- |
| [WorkBuddy 桌面版](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills-Market) | 在「技能」中选「添加技能 → 上传技能」，选择 WorkBuddy 包，确认已启用。 |
| [豆包工作](https://www.feishu.cn/content/article/7677519271848610746) | 打开「技能·连接器·伙伴」里的技能管理，选择导入本地技能文件，使用通用包。如果入口要求选文件夹，先解压，选含 SKILL.md 的目录。 |
| [Claude 或 Cowork](https://support.claude.com/en/articles/12512180-use-skills-in-claude) | 在 Customize → Skills 中点 +，选择 Create skill → Upload a skill，上传通用 ZIP 并启用。账号和工作区需允许自定义技能。 |
| [Claude Code](https://code.claude.com/docs/en/skills) | 解压通用包，将整个 `social-discussion-top10` 文件夹放进 `~/.claude/skills/`，输入 `/social-discussion-top10 降噪耳机`。 |
| Codex | 解压通用包，将同名文件夹放到个人技能目录，通常是 `~/.codex/skills/`，在新对话输入 `$social-discussion-top10 降噪耳机`。 |
| 其他能读文件的 Agent | 解压通用包，把文件夹放进授权工作区，请它阅读 `SKILL.md` 并按说明执行。 |

导入后，复制下面这句话。把「降噪耳机」换成想查的主题。

> 请用三平台热议榜查「降噪耳机」。先检查你能否使用我的本机 OpenCLI 或已授权浏览器。能查就直接查，按话题列出前十，附各站样本数和原帖。需要登录时让我自己完成。后续在这个对话里，我只发一个选题词就继续查榜。

## 选择一种访问方式

**能操作浏览器的 Agent** 可以直接在三个网站搜索。它会把可见卡片录入统一格式，用 Python 排名。若只有浏览器、没有 Python，则只能提供按独立讨论数排列的样本频次榜。详见[浏览器采集说明](references/browser.md)。

**能在你电脑运行命令的 Agent** 可以用 OpenCLI 采集。准备 Python 3.10+、[OpenCLI 和 Browser Bridge 扩展](https://github.com/jackwener/OpenCLI#quick-start)。保持 Chrome 打开，在同一份浏览器配置里自行登录[小红书](https://www.xiaohongshu.com/)、[抖音](https://www.douyin.com/)和[知乎](https://www.zhihu.com/)。可以让 Agent 检查 `opencli doctor`、`opencli profile list`，并在多个连接中指定你选的那个。详见[首次配置和排错](references/connection.md)。

**只有云端对话能力的 Agent** 无法凭 ZIP 读取你电脑上的登录状态。[Claude 的本机访问功能](https://support.claude.com/en/articles/15520349-use-claude-cowork-on-web-desktop-and-mobile)取决于桌面应用及授权。若能执行 Python 但访问不了网站，可以在装好 OpenCLI 的本机解压技能，在含 SKILL.md 的目录运行以下命令，再把检查过的 `candidates.json` 交给已导入技能的 Agent 归类排名。

```sh
python -B -X utf8 scripts/collect.py --out candidates.json -- "降噪耳机"
```

命令中的 `python` 在 macOS 或 Linux 上可能是 `python3`，Windows 也可用 `py -3`。每次请指定一个新文件名。没有浏览器、脚本运行权限或已采集数据时，技能无法生成可核实的实时榜单。

## 榜单怎么看

例如，搜「降噪耳机」，有人问地铁上为什么还能听到聊天声，也有人问办公室人声为什么很难隔绝。这些讨论可以归入同一话题。「长时间佩戴会不会夹头」则另算一个话题。

- 默认每站至多 30 条综合搜索结果，不限发布日期。平台排序、时间和登录状态都会影响样本。有的网站只显示标题或文案。
- 按原帖去重，知乎同一问题只算一次。Agent 负责语义归类和排除无关内容。小红书、知乎可抽样读正文和评论，抖音主要使用视频文案及点赞。
- 每条有效讨论计 1 分，按该站点赞或赞同数的百分位再加 0 至 2 分。互动数未知只计基础分。每站先算话题分数占比，样本满 10 条的站点等权，少于 10 条按条数比例降权。
- 最后对全部话题归一化，输出前十，少于十个按实际数量展示。榜单反映本轮样本，不能用来推断平台全量讨论比例。

## 隐私与验证范围

每个人使用自己的授权会话。安装包不含分享者的浏览器配置、登录凭据和检索记录。脚本只调用搜索、正文和评论读取功能。不要发密码、验证码或 Cookie。关键词会发送给被搜索的网站，检索到的文本和链接可能进入你使用的 AI 服务。提供文件前请检查内容。

已在 Windows、Python 3.12 和 OpenCLI 1.8.6 环境验证三站搜索。两个 ZIP 的文件结构、导入脚本和排名脚本经过本地测试。各款客户端会受版本、企业策略和权限影响，尚未逐一在客户端内实装。小红书链接移除了临时访问参数，若不能直达，可按笔记标题回查。

<details>
<summary>开发者验证与打包</summary>

运行测试不需要网络或真实账号。打包脚本只收录固定清单中的技能文件，在 `dist/` 生成两个 ZIP 和 SHA-256 校验值。

```sh
python -B -m unittest discover -s tests
python -B packaging/build.py
```

</details>
