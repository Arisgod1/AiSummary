# 浮生手账 · AiSummary

> 你的今天，值得被温柔记住。

**AiSummary / 浮生手账** 是一个本地优先、零输入的全自动 AI 每日生活手账。它在后台悄悄收集你电脑上的日常碎片——打字时长、摸鱼时长、听过的歌、截过的图、复制过的好句、当天的天气——晚上 22:00 自动写成一篇 Markdown 手账，配一张当日心情插画；月末、周末、年末再汇总成报告。

不用打卡，不用记录，不用写一个字。

它还可以只用**一个文本大模型**当创作代理：模型写画面谱与音乐谱，本机负责画图和合成环境音，不接入额外的生图 / 音乐 API。从 v1.4 起，也可以把任务交给本机已安装的 **Claude Code** harness，由成熟 Agent 自己规划并完成文字、封面、音频与报告。

```text
零输入采集 → 本地 SQLite → 聚合统计 → AI / 离线叙事
            → 本地 PNG / WAV → Markdown 手账 → Web 展示 → 夜间推送
```

![Version](https://img.shields.io/badge/version-1.4.0-c65f43)
![Python](https://img.shields.io/badge/python-3.10%2B-3776AB)
![Platform](https://img.shields.io/badge/platform-Windows-0078D4)
![Local First](https://img.shields.io/badge/local--first-yes-4c8c6a)
![License](https://img.shields.io/badge/license-MIT-green)

---

## 目录

- [它每天做什么](#它每天做什么)
- [快速开始](#快速开始)
- [七个页面](#七个页面)
- [本地代理](#本地代理)
- [AI 与创作配置](#ai-与创作配置)
- [隐私设计](#隐私设计)
- [命令行](#命令行)
- [数据放在哪里](#数据放在哪里)
- [配置说明](#配置说明)
- [性能与工程实现](#性能与工程实现)
- [一些自己长出来的功能](#一些自己长出来的功能)
- [SDD 文档](#sdd-文档)
- [常见问题](#常见问题)

---

## 它每天做什么

| 时间 | 动作 |
| --- | --- |
| 全天 | 每 4 秒记录前台窗口，每 5 秒记录活跃 / 空闲，每 15 秒识别音乐，每 30 秒扫描截图目录，每 2 秒检查剪贴板 |
| 08:30 | 通过 Open-Meteo 获取当天天气（无需 API Key） |
| 22:00 | 汇总当天数据 → AI / 离线叙事 → 创作代理画面谱或程序化插画 → 可选环境音 → 写出 Markdown 手账 → 结算徽章 |
| 23:40 | 如果还在电脑前，发送一句熬夜提醒（可关） |
| 周日 21:00 | 生成当周周报（周一、周二会补生成） |
| 每月 1 日 09:00 | 生成上个月月报，附一张 1080×1440 分享卡 |
| 每年 1 月上旬 | 生成上一年年报，并埋下一枚给未来的时间胶囊 |
| 每天 03:00 | 可选地清理过期的原始采集数据（手账与报告永远保留） |

程序启动时会自动补齐最近 3 天缺失的手账，错过的任务会在下一次启动时继续。

---

## 架构总览

### 分层

```text
┌──────────────────────────────────────────────────────────────┐
│ 入口层  cli.py / __main__.py                                 │
│ run · web · collect · journal · create · agent · monthly…    │
└───────────────────────────┬──────────────────────────────────┘
                            ▼
┌──────────────────────────────────────────────────────────────┐
│ AppContext：config.py + db.py + runtime.py                   │
│ 配置合并 / SQLite WAL / 状态注册表 / 后台任务队列 / 生成锁     │
└───────┬──────────────────┬──────────────────┬────────────────┘
        ▼                  ▼                  ▼
┌───────────────┐  ┌───────────────┐  ┌──────────────────────┐
│ 采集层         │  │ 调度层         │  │ Web 层               │
│ 5 个采集线程   │  │ Scheduler     │  │ 127.0.0.1:8765       │
│ + 天气服务     │  │ 每 20 秒 tick │  │ JSON API + 静态 SPA  │
└───────┬───────┘  └───────┬───────┘  └──────────┬───────────┘
        └──────────────────┴─────────────────────┘
                           ▼
┌──────────────────────────────────────────────────────────────┐
│ SQLite：data/journal.db                                     │
│ 采集事实 + 手账索引 + 报告 + 成就 + job_runs + Agent 记忆    │
└───────────────────────────┬──────────────────────────────────┘
                            ▼
┌──────────────────────────────────────────────────────────────┐
│ 分析与创作层                                                  │
│ stats.py → narrative / offline → creative → images / sound   │
└───────────────────────────┬──────────────────────────────────┘
                            ▼
┌──────────────────────────────────────────────────────────────┐
│ 产物层                                                        │
│ journal/*.md · covers/*.png · audio/*.wav · reports/*        │
│ SQLite 索引 · Windows Toast                                  │
└──────────────────────────────────────────────────────────────┘
```

### 线程模型

| 线程 | 数量 | 职责 |
| --- | --- | --- |
| activity / window / music / screenshot / clipboard | 各 1 | 独立采集，异常自愈 |
| scheduler | 1 | 每日手账、天气、月报、周报、年报、提醒、清理 |
| job-worker | 1 | Web 长任务单线程队列 |
| web | 1 + 每请求 | HTTP API、静态资源、媒体 |
| keyboard hook | 最多 1 | 只统计按键次数 |

### 核心模块

| 模块 | 职责 |
| --- | --- |
| `auto_journal/collectors/` | 窗口、活跃、音乐、截图、剪贴板、天气 |
| `auto_journal/report/stats.py` | 日 / 周 / 月 / 年聚合、心情、专注、关键词 |
| `auto_journal/report/journal.py` | 每日手账完整流水线 |
| `auto_journal/ai/llm.py` | OpenAI 兼容 / Anthropic 文本与原生 tool calling |
| `auto_journal/ai/images.py` | 程序化 PNG、AI 画面谱、联网生图适配 |
| `auto_journal/ai/sound.py` | 纯标准库 WAV 合成 |
| `auto_journal/agent/` | 内置 Agent + Claude Code 后端、工具、记忆、权限、审计 |
| `auto_journal/scheduler.py` | 定时任务、幂等、回退、通知 |
| `auto_journal/web/` | API、任务队列、受控 Markdown、零构建 SPA |
| `specs/` | SDD 规格、方案与任务清单 |

### 数据流

```text
采集器 → 分钟级批量 upsert → SQLite
                              │
22:00 调度 ───────────────────┤
                              ▼
                    daily() 聚合统计
                              │
              ┌───────────────┼────────────────┐
              ▼               ▼                ▼
        叙事 LLM/离线     封面 PNG         旋律 WAV
              └───────────────┼────────────────┘
                              ▼
                    journal/YYYY-MM-DD.md
                              │
                              ▼
                 journals 表 → Web → Toast 通知
```

### 技术栈

| 层 | 选型 |
| --- | --- |
| 语言 | Python 3.10+ |
| Windows 采集 | `ctypes` 调 Win32 API |
| 存储 | SQLite（WAL + 线程本地连接） |
| HTTP 客户端 | 标准库 `urllib`，可选 `requests` |
| 文本模型 | OpenAI 兼容 / Anthropic `/v1/messages` |
| 图片 | 手写 PNG 编码器；可选 Pollinations / OpenAI Images |
| 音频 | 标准库 `wave` + 合成器 |
| Web | 标准库 `ThreadingHTTPServer` |
| 前端 | 原生 HTML / CSS / JS、hash 路由、手写 SVG |
| Agent | 内置 runtime；可选 Claude Code CLI |

---

## 快速开始

### 环境

- Windows 10 / 11（窗口、键盘计数、系统媒体、Toast 等能力在 Windows 上最完整）
- Python 3.10+（自带 `sqlite3`、`ctypes`、`http.server` 即可）
- **零必需第三方依赖**

### 启动

双击 `start.bat`，或在项目目录执行：

```bash
python -m auto_journal init --nickname 小林 --city 杭州
python -m auto_journal run
```

浏览器会自动打开 `http://127.0.0.1:8765/`。第一次可以先点「生成今天的手账」，看看它怎么把零散数据写成一篇文字。

想安静地挂在后台，可以双击 `start_silent.vbs`（不弹控制台，不自动开浏览器），之后自己访问上面的地址。

### 第一次运行会发生什么

1. 生成 `config.json`（如果不存在）。
2. 创建 `data/` 与 `journal/` 目录、SQLite 数据库。
3. 启动 5 个采集线程、1 个调度线程、1 个后台任务线程和本地 Web 服务。
4. 每 30 秒把采集结果批量写入 SQLite；窗口、音乐会话按分钟聚合。

> 截图采集只会扫描你配置的截图目录（默认是系统「图片 / 屏幕截图」），不会主动截屏。

---

## 七个页面

### 今日

封面、心情、天气、AI 短句，紧接着是 6 个数据抽屉：活跃、打字、深度专注、娱乐社交、音乐、碎片。下面是：

- **一天的时间形状**：48 个半小时槽的活跃柱状图，深夜时段有独立颜色。
- **时间去了哪里**：类别环形图与占比。
- **常出没的应用**：时长排行。
- **今天的背景音**：最常听的歌、播放片段。
- **专注时间线**：连续工作 / 学习超过 10 分钟会被串成一段。
- **屏幕里的小事**：当天截图缩略图，可放大。
- **捡到的话**：复制过的长句。
- **此刻**：天气、情绪估算、首次 / 最后活跃、连续记录天数。
- **今日旋律**：开启后，会出现一段由当天情绪写谱、在本地合成的环境音，可直接播放。

「重写今天」会重新跑完整流水线；「朗读手账」使用 Windows SAPI 语音。

### 手账

一年的热力网格（颜色深浅 = 屏幕前时长，边框 = 有手账），按月份筛选，卡片流阅读。支持全文搜索手账与摘抄。阅读器内可朗读、复制原文、下载 `.md`、打印。

### 报告

月报 / 周报 / 年报三个卷宗。月报包含活跃趋势、心情轨迹、类别分布、应用排行、常听歌曲、天气观察、温柔建议与分享卡。可随时重新生成。

### 洞察

- 最近 7 / 30 / 90 / 365 天的活跃与娱乐趋势。
- 一周节奏（按星期平均）。
- 天气与状态：雨天 / 晴天的平均活跃与心情（只做观察，不做因果）。
- 个人记录：最忙的一天、最长单应用专注、截图最多、音乐最多、最晚收工、最长连续记录。
- 关键词云、反复播放。
- **问问你的手账**：自然语言提问，例如「我最近是不是熬夜太多了？」；有 LLM 用 LLM，没有就用离线规则引擎。

### 代理

一个本地 Agent 控制台。你写一句任务，它自己决定先看哪些数据、调用哪些工具、是否写入记忆，最后用自然语言回答。

- **工具轨迹**：每次运行会显示调用了哪些工具、成功还是被拒绝；可展开查看审计。
- **三种权限**：只读 / 助手（写入前确认）/ 自主。
- **长期记忆**：只保存长期偏好、习惯与目标；按关键词检索。
- **自主创作**：可以让它一次完成「复盘今天 → 写手账 → 生成封面 → 合成旋律」。
- **边界**：不能执行 shell、不能访问网络、不能读写工具白名单之外的文件。

### 花园

- **抄下来的光**：剪贴板好句与 AI 手账短句组成的摘抄墙，点击即可复制。
- **被看见的努力**：17 枚徽章与进度。
- **写给未来**：时间胶囊。写一段话，设定未来开启日；到期前内容不会显示。

### 设置

称呼、城市与经纬度、自动时刻、AI / 创作、采集与隐私、存储、桌面小动作、本机状态与日志。API Key 只写入本机 `config.json`，页面永远只显示「已设置」。

---

## 本地代理

这一版把「固定流水线」升级成了一个内置的轻量 Agent Runtime。它不是把 LangChain / AutoGen 整个搬进来，而是借鉴通用的 ReAct + tool calling 模式，自己实现上下文、工具、记忆、权限与审计，保持零必需依赖、数据不出本机。

```text
用户任务
  │
  ▼
上下文构建：人设 + 最近会话 + 长期记忆 + 当前日期 + 工具 schema
  │
  ▼
文本模型：决定调用哪个工具，或直接回答
  │
  ▼
权限层：只读 / 助手（确认）/ 自主；工具白名单；最大步数
  │
  ▼
工具执行：读统计 / 读手账 / 搜索 / 写记忆 / 生成手账 / 封面 / 音频 / 报告
  │
  ▼
审计：agent_runs + agent_messages，记录每一步与最终回答
```

### 工具

| 类别 | 工具 |
| --- | --- |
| 读 | `get_day_stats`、`list_journals`、`read_journal`、`search_journals`、`top_music`、`get_weather`、`system_status`、`list_capsules` |
| 写 | `generate_journal`、`generate_cover`、`generate_soundtrack`、`generate_report`、`daily_ritual` |
| 记忆 | `recall`、`remember` |

工具参数都有 JSON Schema 与范围校验；模型不能直接拼接 SQL、路径或命令行。

### 权限

在「设置 → 本地代理」里切换：

- `readonly`：只能读，不能写文件、不能生成媒体。
- `assistant`：可以读；写入 / 生成媒体需要确认（网页勾选「允许写入」，命令行逐次询问）。
- `autonomous`：在工具白名单与最大步数内直接写入与生成。

`agent.max_steps` 控制单次任务最多调用多少次工具；`agent.max_tokens` 控制模型输出预算；`agent.allowed_tools` 可以进一步收窄工具白名单。

### 两种后端

| 后端 | 适合 | 依赖 |
| --- | --- | --- |
| `builtin` | 默认、离线、零依赖；工具白名单只碰本项目数据 | 无 |
| `claude-code` | 想用成熟 harness 自主规划、读写项目、运行本地命令 | 本机已安装并登录 Claude Code |

在「设置 → 本地代理 → 运行后端」切换，或直接改 `agent.backend`。Claude Code 后端的行为：

- 通过 `claude -p ... --output-format json --permission-mode dontAsk` 调用；
- 只放行 `Read`、`Write`、`Edit`、`Glob`、`Grep`，以及仅能执行 `python -m auto_journal ...` 的 `Bash`；
- 禁用 `WebSearch` / `WebFetch` / `Task`，避免联网与子代理扩散；
- `agent.claude_command`、`agent.claude_model`、`agent.claude_timeout`、`agent.claude_max_budget_usd` 控制命令位置、模型、超时与单次预算；
- 产物仍写回 `journal/` 与 SQLite；`agent_runs` 会记录轮数、成本与权限拒绝；
- 它拥有项目目录内的文件读写能力，建议在可信环境开启，随时可切回 `builtin`。

```bash
# 用 Claude Code 后端完成一次完整创作
python -m auto_journal agent "复盘今天，生成手账、封面和旋律" --backend claude-code --mode autonomous --yes
```

### 记忆

记忆存在本地 SQLite 的 `agent_memory` 表，按 `preference / habit / goal / fact / person` 分类，带重要度与检索。代理只应写入长期有用的事实；密码、Key、验证码、一次性统计不会被主动记忆。`agent.memory = false` 可关闭。

### 使用

```bash
# 只读分析
python -m auto_journal agent "看看我最近一周的作息，熬夜多吗？" --mode readonly

# 助手模式：每次写入前询问
python -m auto_journal agent "复盘今天，写手账、封面和一段旋律"

# 自主模式：在权限内直接完成
python -m auto_journal agent "复盘今天并生成全部创作物" --mode autonomous --yes

# 继续上一次会话
python -m auto_journal agent "把刚才那篇手账的语气再写温柔一点" --session <session_id>
```

网页「代理」页提供同样的能力，任务在后台队列执行，前端轮询进度与工具轨迹。API 为 `POST /api/agent/run`。

### 夜间自主

把 `agent.autonomous_daily` 设为 `true` 后，每天到 `schedule.daily_time`（默认 22:00），调度器不再直接把固定流水线当作唯一执行者，而是交给代理一个明确任务：先读当天统计，再生成文字手账与封面（开启 `features.daily_soundtrack` 时连同旋律），最后写一句总结。`builtin` 走内置工具 `daily_ritual`；`claude-code` 则由 Claude Code 自己决定调用 `create` / `journal`。会话 id 为 `daily-YYYY-MM-DD`，完整轨迹留在 `agent_runs`。生成成功后会按 `features.journal_notify` 弹一条系统通知。

为了保证「每晚一定有一篇」：

- 代理成功后写入 `job_runs`，当天不再重复生成；
- 代理失败或没有产出可用手账时，20 分钟内不重复调用模型，并当次立即回退到原有固定流水线；
- 未配置文本模型、`agent.enabled = false` 或开关关闭时，直接走固定流水线。

默认关闭，因为夜间自主会按天消耗模型调用额度；在「设置 → 本地代理」勾选「夜间自主手账」即可开启。

### 为什么不直接复制开源框架

- **依赖与打包**：LangChain / LangGraph / AutoGen 会引入大量依赖，和当前「零必需依赖、Windows 双击即用」冲突。
- **权限边界**：这些框架的工具执行通常默认信任模型，本项目需要把写入、媒体生成、记忆全部收口到白名单。
- **隐私**：会话、记忆、工具轨迹必须留在本机 SQLite，不希望引入云端 tracing。
- **可控性**：内置 runtime 只有几百行，出问题容易审计；未来可以加 `AgentBackend` 适配器接 LangGraph / Pydantic AI，而不改变工具与权限层。

---

## AI 与创作配置

### 完全离线也能用

默认 `ai.provider = "offline"`。内置的离线叙事引擎会根据当天数据，从多组标题、开头、高光、专注、音乐、天气、心情句与信件模板中组合出一篇连贯的中文手账；同时用纯标准库生成一张程序化风景封面（天空渐变、云、山、月光 / 星空 / 雨雪、颗粒与暗角）。

### 接入大模型

在网页「设置 → 大模型叙事」中填写，或直接改 `config.json`：

| 提供商 | `ai.provider` | `ai.base_url` | 说明 |
| --- | --- | --- | --- |
| 离线 | `offline` | — | 默认，无需 Key |
| DeepSeek | `openai` | `https://api.deepseek.com/v1` | OpenAI 兼容 |
| OpenAI | `openai` | `https://api.openai.com/v1` | OpenAI 兼容 |
| Ollama | `openai` | `http://localhost:11434/v1` | 本地模型，可不填 Key |
| Anthropic | `anthropic` | 留空使用官方地址 | 使用 `/v1/messages` |

环境变量也可以覆盖（不必写进文件）：

```bash
set AUTO_JOURNAL_AI_PROVIDER=openai
set AUTO_JOURNAL_AI_BASE=https://api.deepseek.com/v1
set AUTO_JOURNAL_AI_MODEL=deepseek-chat
set AUTO_JOURNAL_AI_KEY=sk-...
```

大模型只收到**聚合后的摘要**：应用名、类别、分钟数、关键词、歌曲、截图数量、复制的好句、天气、心情估值。**不会发送原始窗口标题**。

### 创作代理：一个文本模型，本地渲染图片与音乐

很多人看到 Claude Code 之类的 agent「用代码做图片、做音乐、做视频」，本质上不是模型直接吐出 PNG / WAV / MP4，而是**模型写代码或写结构化参数，再由本地运行时执行**。

浮生手账把这套思路收敛成更安全的形式：

```text
当天聚合摘要
      │
      ▼
一个文本大模型（DeepSeek / OpenAI / Claude / Ollama 都行）
      │  只输出受约束的 JSON：画面谱 / 音乐谱
      ▼
本地渲染器（纯标准库）
   ├─ 画面谱 → PNG 风景封面
   └─ 音乐谱 → WAV 环境音
```

模型不会拿到 shell，也不会直接执行任意 Python；它只能输出颜色、构图、和弦、音符这些受限参数，渲染器负责最后一步。这样既保留了「agent 创作」的灵活性，又不需要接入 Pollinations、OpenAI Images、Suno 之类的媒体 API。

| `image.provider` | 行为 |
| --- | --- |
| `agent` | 默认。同一个文本模型写画面谱，本地渲染；未配置模型时自动退回 `procedural` |
| `procedural` | 纯 Python 生成 1024×1280 PNG，完全离线，约 1–3 秒 |
| `pollinations` | 调用 Pollinations 免费生图，无需 Key，失败自动回退到程序化插画 |
| `openai` | 需要 `image.api_key`；失败同样回退 |

封面保存在 `journal/covers/YYYY-MM-DD.png`，按心情、天气与创作谱选择配色。

### 每日心情旋律（可选）

打开「设置 → 温柔的小动作 → 每日心情旋律」，或设置 `features.daily_soundtrack = true`。写手账时会用同一个文本模型再写一份音乐谱，本机合成一段 20–40 秒、无鼓点冲击的 ambient 环境音，存进 `journal/audio/YYYY-MM-DD.wav`，并在今日页与手账阅读器里直接播放。

- 没有配置大模型时，会使用一套按心情变化的确定性离线谱，依然能生成。
- 不调用任何音乐 API，不上传音频。
- 想单独生成某天的封面和旋律：`python -m auto_journal create --date 2026-12-10`。
- 视频也是同一思路：模型写逐帧动画谱，本地渲染成 GIF / APNG；真正 MP4 还需要编码器，所以暂不作为每日默认产物。

---

## 隐私设计

这是一个人电脑上的私人记录工具，默认以「不看见具体内容」为目标：

- **键盘只计数**：可选的低级键盘钩子只统计按键次数，从不保存按了什么键。
- **屏蔽应用**：`collect.blocked_apps` 里的应用完全跳过，窗口与音乐都不记录。
- **隐私应用**：`collect.private_apps` 只记录停留时长，不保存窗口标题，也不记录音乐歌曲。
- **标题屏蔽词**：窗口标题包含「密码 / 验证码 / 银行 / 私密」等词时，整个窗口跳过。
- **剪贴板过滤**：自动忽略过短 / 过长文本、纯 URL、邮箱、手机号、身份证、银行卡、疑似密码或验证码；同一内容一天只存一次。
- **只发摘要给大模型**：`builtin` 后端的叙事、画面谱、音乐谱都只收到聚合摘要，不发送原始窗口标题。
- **媒体不离开本机**：创作代理只输出 JSON 谱，PNG 与 WAV 都在本机生成；使用 `agent` 时不会把数据发给任何生图 / 音乐服务。
- **代理记忆可控**：长期记忆只存本地 `agent_memory`，可以关闭、搜索与删除；`builtin` 后端没有 shell 与网络工具，写入必须经过权限判断。
- **Claude Code 后端是显式选择**：切到 `agent.backend = claude-code` 后，任务与本地记忆会交给本机 `claude` 命令；该进程拥有项目目录读写权限，但 Bash 仅放行 `python -m auto_journal ...`，并禁用联网与子代理。默认 `builtin` 不执行任何 shell。
- **只监听本机**：Web 默认绑定 `127.0.0.1:8765`，不对局域网开放。
- **Key 脱敏**：页面只显示「已设置」，日志不打印 Key；配置文件权限由系统账户保护。
- **可控留存**：`storage.keep_days` 可定期清理原始采集数据；手账与报告永远保留。

如果连剪贴板也不想收集，设置 `collect.clipboard = false`；如果连窗口标题也不想保存，可把常用聊天应用加入 `private_apps`，或直接关闭 `collect.collect_titles`。

---

## 命令行

```bash
python -m auto_journal init [--nickname 小林 --city 杭州] [--ai-provider openai --ai-key ...]
python -m auto_journal run [--no-web] [--no-browser] [--no-collect] [--no-scheduler]
python -m auto_journal web [--no-browser]
python -m auto_journal collect [--minutes 30]
python -m auto_journal journal [--date 2026-12-10] [--force] [--no-image]
python -m auto_journal create [--date 2026-12-10] [--force] [--no-image] [--no-sound]
python -m auto_journal agent "看看我最近一周的作息" [--backend builtin|claude-code] [--mode readonly|assistant|autonomous] [--session ID] [--yes]
python -m auto_journal monthly [--month 2026-11] [--force]
python -m auto_journal weekly [--week 2026-W49] [--force]
python -m auto_journal yearly [--year 2025] [--force]
python -m auto_journal ask "我最近熬夜多吗？" [--days 30]   # 7–365 天
python -m auto_journal stats [--date 2026-12-10] [--json]
python -m auto_journal search "专注"
python -m auto_journal capsule --create "明年也要好好吃饭" --open-day 2027-01-01
python -m auto_journal capsule --open-id 1
python -m auto_journal prune --days 180
python -m auto_journal doctor
```

`run` 是常驻模式，同一时间只允许一个实例：重复启动会提示「已经有一个浮生手账在运行」，不会重复采集或占用端口。

`doctor` 会检查 Python、配置、数据库、采集器状态、可选依赖、截图目录、端口占用与大模型 / 创作方式就绪情况。

---

## 本地接口

网页前端调用的是一组只监听 `127.0.0.1` 的 JSON 接口，全部返回 `{"ok": true, "data": ...}`，出错时返回 `{"ok": false, "error": "..."}`。

| Method | Path | 说明 |
|--------|------|------|
| GET | `/api/status` | 心跳、版本、配置公开字段、数据库统计 |
| GET | `/api/overview?date=` | 今日聚合 + 手账 + 天气 + 胶囊 |
| GET | `/api/trends?days=` | 趋势序列（7–365 天） |
| GET | `/api/heatmap?year=` | 年热力图 |
| GET | `/api/journals?month=&limit=` | 手账列表 |
| GET | `/api/journal?date=` | 手账详情（html + markdown + meta） |
| GET | `/api/journal/raw?date=` | 手账 Markdown 原文下载 |
| GET | `/api/reports?kind=` / `/api/report?kind=&period=` | 报告列表 / 报告详情 |
| GET | `/api/report/raw?kind=&period=` | 报告 Markdown 原文下载 |
| GET | `/api/sharecard?period=` | 月报分享卡 SVG |
| GET | `/api/gallery?date=` | 截图列表 |
| GET | `/api/media/screenshot?id=` / `/api/media/cover?date=` | 媒体文件（白名单校验） |
| GET | `/api/quotes?limit=&days=` | 好句墙 |
| GET | `/api/achievements` | 徽章 + 进度 |
| GET | `/api/insights?days=` | 洞察 |
| GET | `/api/search?q=` | 全文检索 |
| GET | `/api/agent/memory` | 代理长期记忆 |
| GET | `/api/capsules` | 时间胶囊列表 |
| GET | `/api/jobs` / `/api/jobs/{id}` | 后台任务状态 |
| GET | `/api/logs?lines=` | 运行日志尾部 |
| GET | `/api/settings` | 配置公开字段（Key 只回 `key_set`） |
| GET | `/api/version` | 版本号 |
| POST | `/api/generate/journal` / `/api/generate/report` | 触发生成，返回 `job_id` |
| POST | `/api/agent/run` | 本地代理执行任务，返回 `job_id` |
| POST | `/api/ask` | 对话式回顾 |
| POST | `/api/settings` | 白名单配置保存 |
| POST | `/api/speak` | 朗读手账 |
| POST | `/api/capsule/create` / `/api/capsule/open` | 时间胶囊 |
| POST | `/api/notify` | 本地通知 |
| POST | `/api/cache/clear` | 清空界面缓存 |

完整的字段与降级约定见 [specs/001-auto-journal/plan.md](specs/001-auto-journal/plan.md) 第 6 节。

---

## 数据放在哪里

```text
E:\AI自动手账\
├─ config.json                 本地配置（首次运行生成）
├─ start.bat                   前台启动
├─ start_silent.vbs            静默启动
├─ auto_journal\               Python 包
│  └─ web\static\              无构建前端（HTML / CSS / JS / SVG）
├─ journal\
│  ├─ 2026-12-10.md            每日手账
│  ├─ covers\                  每日心情插画
│  ├─ audio\                   可选：每日环境音乐
│  └─ reports\                 月报 / 周报 / 年报 / 分享卡
├─ data\
│  ├─ journal.db               SQLite（WAL）
│  └─ logs\auto_journal.log   运行日志
└─ specs\                      SDD 文档
```

SQLite 表：`activity_minutes`、`window_sessions`、`music_plays`、`screenshots`、`clipboard_items`、`weather`、`journals`、`reports`、`achievements`、`job_runs`、`capsules`、`app_meta`；代理另有 `agent_memory`、`agent_sessions`、`agent_messages`、`agent_runs`。

窗口与音乐会话在跨午夜时会自动拆成两段；分钟级活动以批量 upsert 写入，降低磁盘与 CPU 开销。

---

## 配置说明

| 路径 | 说明 |
| --- | --- |
| `app.nickname` | 手账里对你的称呼 |
| `user.city` / `lat` / `lon` | 天气定位（Open-Meteo） |
| `schedule.*` | 每日手账、天气、月报、周报、年报、提醒的时间 |
| `collect.idle_threshold` | 超过多少秒无输入算空闲 |
| `collect.*_interval` | 各采集器的轮询间隔 |
| `collect.blocked_apps` | 完全屏蔽的应用（精确匹配小写 exe 名 / 进程名） |
| `collect.private_apps` | 只记时长的隐私应用 |
| `collect.blocked_title_keywords` | 标题命中即跳过 |
| `collect.screenshot_dirs` | 截图扫描目录，支持 `%USERPROFILE%` |
| `ai.*` | OpenAI 兼容 / Anthropic 配置；叙事与创作代理共用 |
| `image.provider` | agent / procedural / pollinations / openai |
| `image.*` | 画布尺寸、联网生图地址与 Key |
| `features.daily_soundtrack` | 每日环境音乐，默认关闭 |
| `agent.mode` | readonly / assistant / autonomous |
| `agent.confirm_write` | 助手模式写入前是否确认 |
| `agent.memory` | 是否启用长期记忆 |
| `agent.max_steps` / `agent.max_tokens` | 单次任务的工具步数与模型预算 |
| `agent.allowed_tools` | 工具白名单，留空表示按权限开放 |
| `agent.autonomous_daily` | 每日生成时间由代理自主完成，失败回退固定流水线 |
| `agent.backend` | builtin / claude-code |
| `agent.claude_*` | Claude Code 的命令、模型、超时、预算与工具白名单 |
| `features.journal_notify` | 每晚手账生成后弹 Windows 通知 |
| `web.host` / `port` / `open_browser` | 本地服务 |
| `features.tts` / `wallpaper` / `achievements` / `share_card` / `time_capsule` | 桌面与附加功能开关 |
| `storage.keep_days` | 原始采集数据保留天数，0 = 永久 |

改配置后保存即可生效；`collect.clipboard` 与 `collect.keyboard_counter` 在重启进程后生效。

---

## 性能与工程实现

- **零必需依赖**：`ctypes` 调 Win32 API；HTTP 用 `urllib`，有 `requests` 时自动使用；PNG 编码器手写；Web 用 `ThreadingHTTPServer`。
- **低占用**：采集线程 5 个，轮询间隔 2–30 秒；活动数据先在内存里累积，每 30 秒批量写库。
- **SQLite WAL + NORMAL**：读写并发友好，线程本地连接，`busy_timeout`，为常用查询建索引。
- **原子写入**：手账与配置先写临时文件再 `os.replace`，避免半截文件。
- **任务队列**：AI / 生图 / Agent 等长任务进单线程后台队列，Web 请求只返回 `job_id`，前端轮询状态。
- **Agent 预算**：工具白名单 + 最大步数 + 上下文字符预算 + 每次工具结果截断，避免一次任务无限膨胀。
- **缓存**：概览 15 秒、洞察 60 秒、搜索 30 秒、热力图 120 秒；生成后主动失效。
- **静态资源**：ETag + 304；API JSON 在大于 1KB 时 gzip。
- **前端无构建**：原生 JS、哈希路由、手写 SVG 图表、CSS 变量明暗主题；不依赖 CDN，断网可用。
- **降级路径**：没有网 → 天气缺失、生图回退；没有模型 → 离线叙事与离线旋律；创作谱不合法 → 程序化封面；没有 `winsdk` → 窗口标题解析音乐；没有截图 → 空状态。
- **跨午夜安全**：会话写入时按日期拆分。
- **调度幂等**：文件存在与 `job_runs` 双重判断；手账 / 报告被删掉后会自动补回，启动补齐最近 3 天，失败按间隔重试。

性能目标：空闲时 CPU < 1%，常驻内存 < 80MB，生成一篇离线手账通常在数秒内完成（封面 1–3 秒）；创作代理多一次文本模型调用，画面谱渲染约 1–3 秒，环境音乐合成约 2–4 秒。

---

## 一些自己长出来的功能

除了最初的需求，还补了这些：

- **时间胶囊**：写给未来的自己，到期才能打开；年报会自动埋一枚。
- **月度分享卡**：1080×1440 SVG，渐变山丘、心情点阵、六格数据、关键词与短句，适合打印或分享。
- **问问你的手账**：自然语言问答；LLM 与离线规则双通道。
- **情绪花园**：17 枚徽章，不施压，只做路标。
- **摘抄墙**：剪贴板好句 + AI 短句，可一键重新复制。
- **天气观察**：雨天 / 晴天的平均活跃与心情对比。
- **年度热力图**：一眼看见哪段时间在屏幕前停留最久。
- **安静模式**：`start_silent.vbs`，无控制台后台运行。
- **本机体检**：`doctor` 一次检查环境、端口、目录和数据。
- **全离线封面**：不联网也能每天有一张不同的抽象风景。
- **创作代理**：同一个文本模型写画面谱 / 音乐谱，本机渲染封面与每日环境音，不接媒体 API。
- **今日旋律**：把当天情绪变成一段可播放的 WAV，存进 `journal/audio/`。
- **本地代理**：上下文、工具调用、长期记忆、权限与审计齐全；可自主完成文字、封面、音频与报告。

---

## SDD 文档

项目按 Spec-Driven Development 组织：

- [specs/constitution.md](specs/constitution.md) — 原则与性能预算
- [specs/001-auto-journal/spec.md](specs/001-auto-journal/spec.md) — 69 条功能需求、非功能需求与人工验收清单
- [specs/001-auto-journal/plan.md](specs/001-auto-journal/plan.md) — 架构、线程模型、库表、隐私矩阵、降级矩阵、接口契约、UI 设计
- [specs/001-auto-journal/tasks.md](specs/001-auto-journal/tasks.md) — 任务拆解

---

## 常见问题

**Q：为什么今天的手账是空的？**
A：如果没有采集到活跃数据，默认跳过。可以点「生成今天的手账」强制写一篇留白手账，或先确认程序处于运行状态。

**Q：音乐识别不到？**
A：优先使用系统媒体会话（可选安装 `winsdk`）；否则从播放器窗口标题解析。浏览器播放时，标题需包含 `-`、`|`、`·` 等常见分隔符。也可以把播放器窗口保持在任务栏。

**Q：封面和旋律是怎么来的？**
A：默认 `image.provider = "agent"`。如果配置了文本大模型，它会写一份 JSON 画面谱，本机渲染 PNG；如果没配模型，就直接用程序化风景。旋律同理：模型写音符 / 和弦谱，本机合成 WAV。两边都不调用生图或音乐 API。

**Q：为什么没有真正生成 MP4 视频？**
A：视频需要逐帧渲染和编码。用纯标准库可以先做 GIF / APNG 动态封面，但真正 MP4 需要 ffmpeg 之类的编码器。当前优先保证每日手账稳定、离线可用，所以没有把视频作为默认产物。

**Q：封面一直是程序化插画？**
A：如果你没有配置文本模型，`agent` 会自动退回程序化。配置模型后重新生成；想试联网生图，把 `image.provider` 改为 `pollinations`，失败仍会自动回退。

**Q：端口被占用？**
A：改 `config.json` 的 `web.port`，或运行 `python -m auto_journal doctor` 查看提示。

**Q：想换电脑带走数据？**
A：复制 `config.json`、`journal/` 和 `data/journal.db` 即可；手账 `.md` 与封面在文件系统里始终可直接阅读。

**Q：会不会上传我的数据？**
A：默认不会。只有在你配置了大模型或联网生图时，程序才会把**聚合摘要**（不含原始窗口标题）发送给对应服务；天气只发送经纬度。创作代理只把摘要发给你的文本模型，拿回 JSON 谱后在本机画图 / 合成音频。所有手账、封面、音频与截图都留在本机。

---

## 使用边界

- 本项目用于记录**你自己的**电脑生活。请只在获得授权的设备上运行，不要用它监控他人。
- 采集默认只保留聚合统计与少量标题样本；可以通过 `blocked_apps`、`private_apps`、`blocked_title_keywords` 进一步收紧。
- `claude-code` 后端是显式 opt-in，会让本机 `claude` 进程读写项目目录；如果不接受这一点，请保持 `agent.backend = "builtin"`。
- 本项目不提供云同步、账号体系或多人协作；数据默认只在此电脑。

## 开发

```bash
# 克隆后无需安装依赖即可运行
python -m auto_journal init --nickname 你 --city 北京
python -m auto_journal run

# 只做静态检查（项目按用户要求不包含自动化测试）
python -m compileall -q auto_journal
node --check auto_journal/web/static/app.js
```

开发遵循 [Spec-Driven Development](specs/README.md)：先改 `spec.md`，再改 `plan.md` 与 `tasks.md`，最后实现并人工核对。欢迎提 Issue 或 PR，但请先确认改动对应的 `FR-xx`。

## License

[MIT](LICENSE) © 2026 Fusheng Journal

---

*浮生手账 · 把零散的日子，轻轻收好。*
