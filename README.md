# Vibe Yearbook · 我的 AI 年度回忆录

**[打开打字机主题示例](https://dl.botlearn.com.cn/yearbook/demo.html)** · [复制提示词](#直接发给你的-agent) · [查看 Skill](SKILL.md) · [下载离线工具包](https://dl.botlearn.com.cn/yearbook/vibe-yearbook.zip)

Vibe Yearbook 会让 Agent 从跨设备的会话里找出**你做成了什么，AI 帮你跨过了哪一步，哪些判断依然由你做**。默认生成一份能在手机和电脑上打开的离线 HTML，封面自动打印，正文手动翻页，末页自动打印年度数据，点「保存分享海报」可复制或保存完整海报。

## 直接发给你的 Agent

把这句话发给能读取会话、能写文件的助手。默认回顾今年，也可在末尾指定年份、项目或「带音乐自动翻页」。

```text
请按 https://dl.botlearn.com.cn/yearbook/SKILL.md 生成我的 AI 年度回忆录。
```

助手无需访问 GitHub。无法下载时，把[离线工具包](https://dl.botlearn.com.cn/yearbook/vibe-yearbook.zip)发给助手，附上「请按附件里的 SKILL.md 生成我的 AI 年度回忆录」。也可使用 [GitHub 源码包](https://github.com/botlearn-ai/vibe-yearbook/archive/refs/heads/main.zip)。没有会话权限时，请提供获准分析的导出。

## 这份年报会追问什么

| 问题 | 怎样核对 |
| --- | --- |
| 我做成了什么？ | 把同一个作品跨会话、跨机器的记录连起来。分清有原型、已交付和有人用。 |
| 什么想法终于能动手了？ | 找当时的障碍、AI 补的那一步、实际结果。生活事务按目标计数。 |
| 我怎么给 AI 分工？ | 同一项目里看工具变动，再拿掉大项目复算。区分本人派题和助手转交。分别核对 Skill 制作、安装、成功调用。 |
| 交出去的活办成了吗？ | 让每次自动运行对上最终结果，追到失败后改了什么。 |
| 我在哪一步变了？ | 比较同一类任务前后的实际决定。把一个简短回答放回当时的选项里。 |

脚本汇总本人输入，给出逐月项目分布、会话索引和选材遗漏提示。Agent 按 [取证指南](references/outcomes.md) 回查获准使用的原始上下文、回执和成品。缺少调用日志就不报调用次数。无法可靠区分人和 AI 写的代码就省略归属比例。没有证据的问题不强行占一页。

## 怎样阅读年报

默认的 [Atlas 主题](#atlas-打字机主题)打开后会自动打印首章预告。点「翻开我的年报」开始阅读。读完后，打字机会自动印出整张年度单据。点「保存分享海报」打开弹窗，选择「复制图片」或「保存图片」。

看过结果后，点「再看一次」回到封面。封面和正文右上角会出现「查看结果」，点一下就能跳过打印动画，直接回到完整单据。浏览器本地仅记录这份报告的已读标记，不保存额外的正文或图片。禁用本地存储时，入口仅在当前页面会话中有效。

使用放映版（`--theme show`）时，点封面开始播放。点「自动翻页」可切成手动，用方向键或左右滑动来看。点开记录会暂停，关掉后接着播。作品集、对照和猜题由故事决定。点「海报」保存 PNG，点「统计」查看范围并下载配乐。

[放映版和唱片版海报](examples/course-poster.png)采用贴纸式二维码，[手记版海报](examples/fieldnotes-poster.png)采用墨绿色双线边框。海报底部写着「做一本自己的 AI 年度回忆录」，手绘箭头指向右下角的二维码。扫码打开 [BotLearn 网站](https://course.botlearn.com.cn/?utm_source=yearbook_poster)。二维码在浏览器内离线绘制，不携带个人数据或年报链接。旧版 HTML 和网页演示可能仍使用原海报。用当前仓库的模板配合已有统计和成稿重新渲染即可，无需重扫历史。

默认配乐在浏览器本地合成。钢琴开场，贝斯和鼓加入，吉他在片尾带回开头的旋律。首末记录之间，每个有消息的日子在伴奏里都有一个音，音高随消息量变化。也能嵌入自己的 MP3。详见 [放映和配乐](references/show.md) 与 [自制主题](references/editorial.md)。

## 能读哪些记录

可以在 Codex 里运行，同时分析 Claude Code、WorkBuddy 或 OpenClaw 的历史。实际能读多少，取决于运行环境、权限和记录格式。

| 来源 | 读取方式 |
| --- | --- |
| Claude Code（CC）、Codex、WorkBuddy、OpenClaw | 尝试识别本机常见会话文件和支持的数据库格式。 |
| Kimi Code | 识别 `~/.kimi` 和 `~/.kimi-code` 下的会话 wire.jsonl。部分版本仅能提供用量。 |
| Gemini CLI、Pi、OpenCode、Cursor | 尝试读取兼容的本地记录。部分版本可能缺少逐条时间或正文。 |
| Qoder、其他助手、云端环境 | 提供带角色、时间和会话标识的 JSON 或 JSONL 导出，或使用宿主已授权的历史检索工具。 |

**多台电脑**可以在每台设备上分别采集，给 `--device` 传入不同代号，再在同一次分析中传入多份 `events.jsonl`。手机远程控制同一台电脑只计一次。若只知道文件来源，不知道实际设备数，使用 `--device unknown`。详见[来源、去重规则和缺失处理](references/sources.md)。

## Token 用量

默认 Atlas 主题在有记录时展示已记录总量、月度趋势、模型排名和单日峰值，分享小票也会显示总量。认不出主力模型时改按助手排名，并在页面上注明。总量包括子代理、定时任务等后台调用，用量页会标出它们的占比。正文仍只算本人发起的对话。只统计有时间和计数的调用，缺失的助手或日期不估算。年报仍需要有效的用户消息。

采集后会给出一份完整度说明，列出各助手的起止日期、没有用量的月份和没能完整读取的日志。扫描全部助手且本机装有 Tokscale 时，还会自动对账。它和用量页上的计价覆盖率是两回事，后者只表示多少 Token 有单价可查。

解析方式参考 [Tokscale 的分助手实现](https://github.com/junhoyeo/tokscale/tree/dc0f16eb745a43ad9c5115eea4d976212762d602/crates/tokscale-core/src/sessions)，本地使用 Python 标准库，不需要安装 Tokscale。Codex 优先用单次计数，累计值仅用于识别重复和计算相邻增量，压缩日志直接读取，分叉会话照抄的历史只算一次。Claude Code 清理掉的旧日志，用它自己的每日汇总补足。Claude Code 和 Kimi 分别合计普通输入、缓存读写和输出，Gemini CLI 与 OpenClaw 优先采用调用总量。按原始记录口径含缓存，不折算账单。

本地解析覆盖 26 种助手的指定格式。WorkBuddy 优先使用会话明细，同一会话缺少明细时按旧库更新时间计入汇总。Cursor 用量需要已有 JSON 或 CSV，会自动读取本机 Tokscale 已下载的那份。Trae 需要已有 JSON。完整名单、来源路径和限制见[用量来源说明](references/sources.md#token-用量)。

已有 Tokscale 的 `graph --output` JSON 时，可给 prepare 加 `--tokscale 路径`。此选项用导出中的每日用量代替本地用量，仍用原会话生成故事。导出的时区和估算口径沿用 Tokscale，不合并多个重叠的图表文件，不读取账户或执行同步。

私有 `usage.jsonl` 只有助手、公开的模型名、时间、去重标识、数量和少量标记，标记说明是否为子代理、自动任务或每日汇总。自己起的模型别名不会写入。合并授权导出时为每份用量文件加一次 `--usage 路径`。有请求标识时优先按标识去重，缺失时用会话、时间与数量近似匹配，跨版本或镜像记录仍可能有误差。历史文件没有记录用量时，原有年报照常生成。

## 怎样减少等待

多台设备可以同时采集。记录较多时，单机按助手分组并行。先统计全部获准的有效输入，再按项目、月份和反馈筛出线索，批量核对原文。只改一页或换首曲子时，复用已核对的统计和底稿。

再次运行时，`prepare.py` 会检查文件变化，复用本机未变化且符合条件的记录。新增消息后重新合并并去重。缓存包含筛选后的输入，原始文件的位置只保存在本地。请使用私有工作目录，可加 `--no-cache` 禁用复用。详见[加速、重跑与隐私边界](references/speed.md)。

## 不读个人历史，先试跑一次

有两套独立的虚构样例。想直接看放映效果，用第一组。想试采集和分析全流程，用第二组。

用 Python 3.9 或更高版本即可试跑，无需安装第三方包。下面的 `python3` 可换成合适的 Python 命令。读取 `.zst` 压缩日志还需要 Python 3.14、`zstd` 命令或 Node 22.15 以上版本中的任意一个。新版 Codex 会压缩旧日志，缺少解码器会让 Token 大幅少算，命令会给出提示。

```sh
curl -fSLO https://dl.botlearn.com.cn/yearbook/vibe-yearbook.zip
unzip vibe-yearbook.zip
cd vibe-yearbook
shasum -a 256 -c SHA256SUMS
```

### 1. 试读预先写好的放映版示例

在仓库根目录执行以下命令。

```sh
python3 scripts/render.py --theme show --stats examples/show-stats.json --story examples/show.json --out output/show.html
```

双击 `output/show.html`。试试在第 4 屏猜出凭空多出的晴天是怎么回事。[成稿](examples/show.json) 与 [四个助手的模拟统计](examples/show-stats.json) 配套使用。

### 2. 从喂猫按钮的对话开始

仓库附了一段虚构对话。两个人做了个按钮记录谁喂过猫。某天早上，两个人都没起床，系统却多了两顿早餐。

> 「看了录像。原来猫会按。改成长按两秒吧。」

```sh
python3 scripts/prepare.py --year 2025 --tz=+08:00 --source "demo=examples/messages.jsonl" --device unknown --work work
python3 scripts/brief.py --analysis work/analysis --out work/excerpts.jsonl work/local/events.jsonl
python3 scripts/audit.py --analysis work/analysis --plan examples/plan.json --story examples/story.json --out work/review.md
python3 scripts/render.py --stats work/analysis/stats.json --story examples/story.json --out output/year-in-review-2025.html
```

双击 `output/year-in-review-2025.html`，看猫是怎么应付长按的。预期结果为 **6 条个人消息、3 场对话、5 个活跃日、3 段故事**。重复运行第一行可沿用同一目录，查看 `analysis_reused`。其余命令请换新的输出文件名。已有 Node 18+、Playwright 和 Chromium 时，可运行 `node scripts/verify.cjs output/year-in-review-2025.html`，同时检查手机和桌面尺寸下的翻页、进度、声音和海报。

这里的 `--source` 把读取范围限定到[虚构消息](examples/messages.jsonl)。[故事稿](examples/story.json)也已预先写好。生成自己的年报时，用上面的提示词，让 Agent 根据自己的记录重新写稿。

### 切换主题或配乐

```sh
python3 scripts/render.py --stats work/analysis/stats.json --story examples/story.json --theme fieldnotes --out output/fieldnotes.html
python3 scripts/render.py --stats work/analysis/stats.json --story examples/story.json --theme show --music work/my-score.mp3 --out output/with-music.html
```

不指定主题时优先使用成稿的 `theme`，缺省为 Atlas 打字机主题 `atlas`。第一条命令改用纵向手记。第二条仅在有权使用本地 `work/my-score.mp3` 时执行，左下角点曲名可对比两版。原有 `--theme album` 仍可用。自定义设计可传 `--template work/design.html`。每次输出使用新文件名。

### Atlas 打字机主题

后续内容、视觉和交互开发都以最新的 `main` 为基础。请从 `main` 新建分支，已有分支先同步 `main`。提交前用下面的命令检查 Atlas 在桌面和手机上的展示。

![Atlas 打字机主题的年度小票（虚构示例）](examples/atlas-preview.jpg)

用同一份成稿预览桌面和手机布局。打开 HTML 后，封面会自动打印首章预告。点「翻开我的年报」后，在正文下方往前或往后翻页，也可以用方向键或左右轻扫。短进度条从正文第一页开始计数。翻页按钮的位置不随文案长短变化。配乐默认开启，首次翻页时开始播放。想安静阅读，可在封面点右上角的喇叭静音。

```sh
python3 scripts/render.py --stats examples/persona-stats.json --story examples/persona-story.json --out output/atlas.html
node scripts/verify.cjs output/atlas.html
```

- 封面可在成稿顶层用 `displayName` 指定公开昵称，最多 18 字。小票取首章的第一条依据日期和 `quote` 开头，缺少引语时采用 `body`。
- 首章直接展示用户的第一件作品。可用 `python3 scripts/find_work.py PROJECT_DIR --hint 作品名` 在授权目录查找截图和本地网页。核对归属、画面及元数据后用 `--first-work work/first.png` 嵌入原图。
- 带 `cases` 的正式 Atlas 稿件在校验和导出时都要明确选择。找不到可核实的图、不能公开或没有可视产物时，分别用 `--no-first-work unavailable`、`--no-first-work private` 或 `--no-first-work nonvisual` 使用内置插画。
- 「今年第一句」和首件作品共用云层背景。「最长的一场对话」「最晚的一次」「口头禅」分别配对话气泡、夜间书桌和录音棚。口头禅在本地排版，文字较长时回到正文。章节顺序仍由成稿决定。
- 桌面宽屏里，云层、气泡和夜间书桌沿画面底部延伸，手机上文字与场景上下排列。多助手对比页显示消息占比。用助手名作为 stat 或 records 章节名，可以显示该助手的月度消息图。
- Atlas 根据章节名和首项名称选择插画，月历、单日历、闹钟、纸飞机、项目夹、感谢信和撤销键使用预制 WebP。只内嵌本次用到的这组素材，每种只保存一份。无需联网生图。
- 月历显示首条依据日期所在月，每日深浅来自当天的消息量。单日历显示消息量峰值，闹钟读取时段中的小时和分钟。没有真实首件作品时，「今年第一句」使用纸飞机。
- 年度称号印在场记板上，成长页展示有日期的前后对照，明年对账页展示本人提过的打算。可在预览链接末尾加 `#chapter-3` 直达正文第 3 章。
- 末页在宽屏上左侧显示年度回顾和保存按钮，右侧打印单据。手机竖屏时单据居中。打字机自动出纸并向下退到画面底部，完整展示消息数、对话数、活跃天数、三到五条年度亮点、年度回顾和可选的年度称号。按本人发送的消息数展示最常用的 Agent、Logo 和消息占比。并列第一、第一名为未识别工具的汇总或相关章节明确不分享时，省略该行。没有内置 Logo 时改用名称首字母。称号旁的 Atlas 纪念邮票盖有报告年份的邮戳。可用滚轮、触摸或键盘上下键控制走纸，收回后点「重新出纸」即可恢复。点「保存分享海报」后，弹窗展示带 BotLearn 课程二维码的完整海报，可点图放大。海报为 PNG，宽 1200 像素，票面宽 1000 像素，高度随亮点数量、Agent 和称号自动调整。浏览器不允许复制图片时，仍可点「保存图片」下载。浏览年报和生成海报都可离线完成。
- 仅末页提供「去 BotLearn 学 AI」入口，点击后在新标签页打开课程首页，仅附带固定来源标记 `utm_source=yearbook_final`，不附带年报数据。手机竖屏时按钮简写为「去 BotLearn」。右上角的「查看结果」在末页换成「再看一次」，窄屏只显示重播图标。
- 在稿件顶层填写 `posterLine`（最多 26 字），用一句适合公开分享的话讲出今年的变化。海报不展示人格卡、作品截图、项目清单或长段原话。旧稿可直接使用，详见[编辑说明](references/editorial.md)。

## 隐私与分享

采集、分析和渲染脚本都在本地运行，模型如何处理上下文取决于所用 Agent。工作目录里的原始消息、`projects.json`、`sessions.jsonl`、别名、选材底稿和复核提示都留在本机。公开前检查正文、展开的依据和海报，确认没有敏感细节。只分享审核过的成品。

### 年度之最

年度之最候选和多助手统计保存在私有 `persona.json`。见 [年度数据卡](references/persona.md)。可以用旧版虚构稿检查兼容性。

```sh
python3 scripts/render.py --stats examples/persona-stats.json --story examples/persona-story.json --out output/persona.html
```

这份示例的数据来自 `examples/persona/` 下两份虚构导出，可以用 `prepare.py` 加两个 `--source` 从头跑一遍。

### 年度称号

每份年报都可以有一个中英文都好听的称号，比如「午夜指挥家 · The Midnight Conductor」。它从这一年反复出现、带日期的动作里起，不是性格测试。写进成稿顶层 `epithet`，Atlas 在称号页展示它，年度小票在回顾短句下方配上 Atlas 角色头像和中英文称号。未提供称号时，自动省去这一行。放映版另有称号海报。想放自己的名字和头像，再加 `owner`。写法见 [年度称号](references/editorial.md#年度称号)。虚构示例 `examples/show.json` 的称号是「留白调音师 · The Silence Tuner」，看 [封面](examples/epithet-cover.png) 和 [海报](examples/epithet-poster.png)。另有两页固定环节：「这一年我长出了什么」用年初和年末的同类原话做 3–4 组对照，「明年先说好的几件事」只收本人说过的打算，明年回来对账，看 [这两页](examples/growth-promises.png)。

## 维护国内下载

[发布工作流](.github/workflows/yearbook.yml)在合并到 `main` 后自动运行。拉取请求只跑测试和打包。维护者在仓库变量里配置 `YEARBOOK_ROLE_ARN` 和 `YEARBOOK_BUCKET`。发布作业使用 GitHub OIDC 换取 AWS 中国区临时凭据，仅写入 `yearbook/`。仓库无需保存云密钥。

- [构建器](tools/build_release.py)只打包列出的公开文件。虚构示例由解压后的渲染器生成。[发布脚本](tools/publish.py)把文件放在 `releases/<完整提交 SHA>/`，从下载站逐一核对文件，再更新快捷下载、示例和校验清单，最后切换 `SKILL.md`。入口指向同一版工具包并提供其 SHA-256。
- 固定入口缓存 60 秒。版本文件按年缓存且禁止覆盖。首次发布前先检查目标目录、权限和证书。切换过程中遇到错误且能读到旧入口时，发布脚本会尝试恢复上一版。首次发布没有旧版，或网络故障导致恢复失败时，检查 GitHub Actions 失败记录和入口实际引用的版本，再重试或回滚。
- 重试当前版本时在 Actions 选择「年报工具包检查和国内发布」，从 `main` 手动运行，留空 `rollback`。回滚时填写之前成功发布的完整提交 SHA。脚本从下载站复核已有版本，不执行历史代码。回滚不改变 Git 历史，下次更新主分支会重新发布。
