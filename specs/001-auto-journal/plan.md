# 浮生手账 · 技术方案（Plan）

## 1. 总体架构

```
┌─────────────────────────────────────────────────────────────────┐
│                        python -m auto_journal run               │
│                                                                 │
│  ┌──────────────┐   ┌──────────────┐   ┌────────────────────┐   │
│  │  Collectors  │   │  Scheduler   │   │   Web Server       │   │
│  │  (threads)   │   │  (thread)    │   │ (ThreadingHTTPServer)│ │
│  └──────┬───────┘   └──────┬───────┘   └─────────┬──────────┘   │
│         │                  │                     │              │
│         ▼                  ▼                     ▼              │
│  ┌───────────────────────────────────────────────────────────┐  │
│  │           SQLite (WAL)  data/journal.db                   │  │
│  └───────────────────────────────────────────────────────────┘  │
│         │                  │                     │              │
│         ▼                  ▼                     ▼              │
│  ┌────────────┐   ┌────────────────┐   ┌─────────────────────┐  │
│  │  Stats     │──▶│ Journal/Report │──▶│ journal/*.md        │  │
│  │  Engine    │   │  Generator     │   │ journal/covers/*.png│  │
│  └────────────┘   └───────┬────────┘   │ journal/reports/*   │  │
│                           │            └─────────────────────┘  │
│                           ▼                                     │
│            ┌─────────────────────────────┐                      │
│            │ LLM / Image / Weather APIs  │  （全部可降级）       │
│            └─────────────────────────────┘                      │
└─────────────────────────────────────────────────────────────────┘
```

**线程模型**

| 线程 | 数量 | 职责 | 退出方式 |
|------|------|------|----------|
| activity | 1 | 键鼠空闲采样 + 键盘计数 | Event |
| window | 1 | 前台应用会话 | Event |
| music | 1 | 音乐会话 | Event |
| clipboard | 1 | 剪贴板好句 | Event |
| screenshots | 1 | 截图目录扫描 | Event |
| scheduler | 1 | 定时任务、心跳 | Event |
| web | 1 + 每请求 | HTTP | KeyboardInterrupt |

统一 `StopEvent`，`start()` / `stop()` 幂等；Web 与采集可在同一进程，也可分开运行（心跳落库）。

## 2. 目录结构

```
auto_journal/
├── __main__.py           # python -m 入口
├── cli.py                # 子命令
├── context.py            # AppContext（config + db + runtime）
├── config.py             # 深度合并、环境变量覆盖、保存
├── db.py                 # SQLite 封装、WAL、批量写入、索引
├── utils.py              # 时间、文本、HTTP、原子写、PNG 编码
├── winsys.py             # ctypes：前台窗口/空闲/剪贴板/键盘计数/壁纸
├── categories.py         # 应用分类与标题启发式
├── runtime.py            # 进程内状态、心跳、任务管理
├── collectors/
│   ├── activity.py  window.py  music.py
│   ├── clipboard.py screenshots.py weather.py
├── ai/
│   ├── llm.py            # OpenAI 兼容 + Anthropic + 重试
│   ├── prompts.py        # 人设与 JSON 契约
│   ├── offline.py        # 离线叙事引擎
│   ├── creative.py       # 文本模型 → JSON 画面谱 / 音乐谱
│   ├── images.py         # 创作代理/程序化 PNG，可选 Pollinations/OpenAI
│   └── sound.py          # JSON 音乐谱 → 纯标准库 WAV
├── report/
│   ├── stats.py          # 日/月/周/年聚合
│   ├── journal.py        # 每日手账
│   ├── monthly.py  weekly.py  yearly.py
│   ├── achievements.py   # 徽章结算
│   ├── sharecard.py      # SVG 分享卡
│   └── capsules.py       # 时间胶囊
├── agent/
│   ├── runtime.py        # 上下文 → tool calling → 权限 → 审计
│   ├── backends.py       # builtin / claude-code 可切换后端
│   ├── tools.py          # 白名单工具与 JSON Schema
│   ├── store.py          # 记忆 / 会话 / 运行记录
│   ├── context.py        # 人设、记忆注入、上下文裁剪
│   └── types.py          # ToolSpec / Policy / Result
├── extras/
│   ├── desktop.py        # SAPI 朗读 / Toast / 壁纸
│   ├── ask.py            # 对话式回顾
│   ├── keywords.py       # 关键词云
│   └── insights.py       # 星期/天气相关性、个人纪录
├── web/
│   ├── server.py         # 路由、API、静态文件、gzip
│   ├── markdown.py       # 受控 Markdown → HTML
│   └── static/           # index.html / style.css / app.js（零依赖）
├── scheduler.py          # 定时任务；autonomous_daily 时优先调用 agent，失败回退固定流水线
```

## 3. 数据模型

```sql
activity_minutes(minute PK, day, active_seconds, idle_seconds, keystrokes)
window_sessions(id PK, start_ts, end_ts, seconds, day, app, exe, title, category, private)
music_plays(id PK, start_ts, end_ts, seconds, day, app, title, artist, song)
screenshots(id PK, path UNIQUE, ts, day, folder, size)
clipboard_items(id PK, ts, day, text, hash UNIQUE, app, title)
weather(day PK, fetched_ts, payload, summary, temp_max, temp_min, code)
journals(day PK, path, cover, title, mood, mood_score, summary, tags, data, created_ts, status)
reports(id PK, kind, period, path, created_ts, mood_score, data, UNIQUE(kind, period))
achievements(code PK, earned_ts, meta)
job_runs(job, run_key PK, ts)
capsules(id PK, created_ts, open_day, content, opened)
app_meta(key PK, value)
agent_memory(id PK, kind, text UNIQUE, tags, importance, created_ts, updated_ts, last_used_ts)
agent_sessions(id PK, title, summary, created_ts, updated_ts)
agent_messages(id PK, session_id, role, content, created_ts)
agent_runs(id PK, session_id, task, mode, status, steps, answer, detail, created_ts)
```

- 索引：`window_sessions(day)`, `music_plays(day)`, `clipboard_items(day)`, `screenshots(day)`, `activity_minutes(day)`。
- 日界：写入时按本地时区切分跨午夜会话，统计不再做复杂 overlap。
- 60 秒内存批处理活跃数据；会话在切换/停止时落库。
- 剪贴板哈希：`sha1(text)` 去重，保留原文仅本地。

## 4. 采集策略与隐私

| 采集 | 机制 | 频率 | 隐私处理 |
|------|------|------|----------|
| 前台窗口 | `GetForegroundWindow` + `QueryFullProcessImageNameW` | 4s | 黑名单应用/标题直接丢弃，仅保留最近 1 条标题样本 |
| 活跃/空闲 | `GetLastInputInfo` | 5s | 只记时长 |
| 打字 | `WH_KEYBOARD_LL` 计数（默认开启，可关） | 事件 | 只加 1，不存键值；不判断内容 |
| 音乐 | 播放器窗口标题解析（可选 winsdk） | 15s | 只存歌名/歌手 |
| 截图 | 目录增量扫描 | 30s | 只存路径/大小，不复制 |
| 剪贴板 | `GetClipboardSequenceNumber` + CF_UNICODETEXT | 2s | 长度过滤、URL/敏感词过滤、哈希去重 |
| 天气 | Open-Meteo | 每日 | 仅经纬度 |

**降级矩阵**

| 依赖 | 不可用时 |
|------|----------|
| LLM | 离线叙事引擎（完整手账） |
| 生图 | 创作代理画面谱 → 本地 PNG；无模型/谱非法 → 程序化 PNG（始终可用） |
| 环境音 | 创作代理音乐谱 → 本地 WAV；无模型 → 确定性离线谱 |
| 天气 | 跳过天气字段，文案不引用天气 |
| winsdk | 窗口标题解析 |
| requests | urllib |
| PowerShell | 朗读/通知静默失败，不影响生成 |
| 键盘钩子 | 打字分钟以活跃分钟近似，并标注 |

## 5. 生成流水线

```
generate(day, force):
  1. 读 journals，已存在且 !force → 返回既有
  2. stats.daily(day) → 聚合
  3. 数据为空且 !force → 记录 skipped
  4. weather.ensure(day)（缺失则抓取，失败忽略）
  5. mode = llm configured ? llm : offline
     llm → 结构化 JSON；异常/校验失败 → offline
  6. 心情分：llm.mood_score 或启发式，clamp 1..5
  7. cover 缺失 → images.generate(image_prompt, mood)
     失败 → procedural
  8. 渲染 Markdown → 原子写入 journal/YYYY-MM-DD.md
  9. journals upsert
 10. achievements.evaluate(day)
 11. 可选 TTS / 壁纸
```

**Markdown 模板**（节选）

```markdown
---
date: 2026-12-09
mood: 松弛
mood_score: 4
tags: ["专注", "晚风", "咖啡"]
weather: "多云 3~10℃"
cover: "covers/2026-12-09.png"
---

# {title}

> 2026年12月9日 · 星期三 · 多云 3~10℃

![今日心情](covers/2026-12-09.png)

## 今日总览
| 指标 | 数据 |
| --- | --- |
| 活跃时长 | 6 小时 12 分 |
| 打字分钟 | 118 分钟 |
| 摸鱼时长 | 1 小时 03 分 |
| 深度专注 | 3 段 · 最长 52 分钟 |
| 音乐 | 14 首 |
| 截图 | 9 张 |
| 好句 | 3 条 |
...
```

## 6. Web API 契约

| Method | Path | 说明 |
|--------|------|------|
| GET | `/api/status` | 心跳、版本、配置公开字段、数据库统计 |
| GET | `/api/overview?date=` | 今日聚合 + 手账 + 天气 + 胶囊 |
| GET | `/api/trends?days=30` | 趋势序列 |
| GET | `/api/heatmap?year=` | 年热力图 |
| GET | `/api/journals?month=&limit=` | 手账列表 |
| GET | `/api/journal?date=` | 手账详情（html+markdown+meta） |
| GET | `/api/journal/raw?date=` | 手账 Markdown 原文下载 |
| GET | `/api/reports?kind=` / `/api/report?kind=&period=` | 报告 |
| GET | `/api/report/raw?kind=&period=` | 报告 Markdown 原文下载 |
| GET | `/api/sharecard?period=` | 月报分享卡 SVG |
| GET | `/api/gallery?date=` | 截图列表 |
| GET | `/api/media/screenshot?id=` / `/api/media/cover?date=` | 媒体（白名单校验） |
| GET | `/api/quotes?limit=&days=` | 好句墙 |
| GET | `/api/achievements` | 徽章 + 进度 |
| GET | `/api/insights?days=` | 洞察 |
| GET | `/api/search?q=` | 全文检索 |
| GET | `/api/agent/memory` | 代理长期记忆 |
| GET | `/api/capsules` | 时间胶囊列表 |
| GET | `/api/jobs` / `/api/jobs/{id}` | 任务队列状态 |
| GET | `/api/logs?lines=` | 运行日志尾部 |
| GET | `/api/settings` | 配置公开字段 |
| GET | `/api/version` | 版本号 |
| POST | `/api/ask` | 对话式回顾 |
| POST | `/api/generate/journal|report` | 触发生成（任务队列） |
| POST | `/api/agent/run` | 本地代理执行任务 |
| POST | `/api/settings` | 白名单配置保存 |
| POST | `/api/speak` | 朗读今日手账 |
| POST | `/api/capsule/create` / `/api/capsule/open` | 时间胶囊 |
| POST | `/api/notify` | 本地通知（调试/提醒） |
| POST | `/api/cache/clear` | 清空界面缓存 |

**任务队列**：`runtime.JobManager`，字段 `{id, kind, state(pending/running/done/error), message, result, created_ts, updated_ts}`；单线程 worker，最多保留 50 条历史。

## 7. 前端设计

### 7.1 视觉语言

- 品牌名：**浮生手账**；副标题「你的今天，值得被温柔记住」。
- 纸感：暖米白 `#f6f1e8` / 墨黑 `#1c1a17`，深色模式 `#16140f`；纸张颗粒用 CSS 渐变 + noise（SVG data-URI）叠加。
- 强调色随心情流动：低 `#7d8a93` → 平静 `#87a58f` → 松弛 `#d6a15f` → 雀跃 `#e07a5f`；渐变用于 hero 与图表。
- 字体：标题 `"Noto Serif SC", "Songti SC", "STSong", Georgia, serif`；正文系统无衬线；数字使用 `tabular-nums`。
- 动效：进入 400ms 淡入上移，卡片 hover 轻微抬升；遵循 `prefers-reduced-motion`。
- 布局：左侧 232px 竖向导航（桌面）→ 底部 tab（移动）；主区最大 1180px；卡片 18px 圆角、1px 描边、极轻阴影。

### 7.2 信息架构

```
今日 Today     hero / 数据胶囊 / 活跃曲线 / 类别与应用 / 音乐 / 截图 / 好句 / 专注时间线
手账 Journal   年热力图 / 月份筛选 / 卡片流 / 阅读弹层 / 搜索
报告 Reports   月报·周报·年报 / 分享卡 / 生成
洞察 Insights  趋势 / 星期规律 / 天气相关 / 纪录 / 关键词云 / 战歌榜
花园 Garden    金句墙 / 成就 / 时间胶囊
设置 Settings  基本 / 生成 / AI / 生图 / 隐私 / 状态
```

### 7.3 技术选择

- 单页原生 JS（无框架、无打包、无 CDN）。
- SVG 手写图表：环形图、面积图、柱状图、日历热力图。
- Hash 路由 + `fetch` + 内存缓存（60s），页面切换不重复请求。
- 所有文本经后端转义或以 `textContent` 渲染，Markdown 由后端安全转换。
- 空状态用真实引导文案；加载态用骨架屏；错误态可重试。
- 打印样式 `@media print` 隐藏导航，手账转纸感。

## 8. 性能方案

1. **采集**：事件驱动剪贴板（序列号），目录扫描仅 `scandir` 元数据；空闲时窗口轮询自动降频；SQLite 批量 upsert。
2. **存储**：WAL、`synchronous=NORMAL`、`cache_size=-8000`、索引覆盖查询；日志滚动（5MB × 3）。
3. **统计**：日聚合一次 SQL + Python 合并；月聚合用 `GROUP BY day`；概览 TTL 缓存 30s；趋势接口只查必要列。
4. **网络**：连接超时/读超时分离，指数退避 3 次；LLM 与生图不持锁；图片下载后校验 magic。
5. **Web**：静态资源 `Cache-Control: max-age=86400`、ETag；JSON gzip > 1KB；媒体流式分块；首屏只请求 status + overview。
6. **文件**：手账/报告临时文件 + `os.replace`；封面按日期缓存，重复生成复用。
7. **内存**：会话对象只保留当前一条；任务历史上限 50；Web 端只缓存当前页数据。
8. **启动**：不预加载全部手账；DB 懒连接；采集器独立线程，任一失败不阻塞启动。

## 9. 错误处理与可观测

- 统一 `loguru` 风格的轻量日志器（stdlib `logging`）：`data/logs/auto_journal.log`，按大小滚动。
- 每个采集器 `try/except` 循环，异常后 sleep 5s 重启。
- 生成失败写 `journals.status='error'` 与错误日志；Web 显示「上次失败原因」。
- 心跳表：`app_meta` 中 `collector_heartbeat`、`collector_pid`、`last_journal_day`。
- 任务队列状态供前端轮询。

## 10. 安全

- 仅绑定回环地址；`/api/media/*` 必须命中 DB 且路径位于允许目录；封面日期白名单正则。
- 所有 HTML 输出转义；Markdown 渲染器仅支持受控子集，链接仅允许 http(s)。
- 配置文件中的 Key 在 API 中掩码；日志不打印 Key。
- 剪贴板过滤密码/验证码/邮箱验证链接模式；黑名单应用直接跳过。
- 不做任何遥测、不上传日志。

## 11. 里程碑

| 阶段 | 内容 | 状态 |
|------|------|------|
| M1 | SDD 文档、配置、DB、工具、Windows API | ✅ |
| M2 | 六个采集器 + 分类 | ✅ |
| M3 | 统计、离线/LLM 叙事、创作代理封面、程序化封面、环境音乐 | ✅ |
| M4 | 每日手账、月/周/年报、分享卡、成就、胶囊 | ✅ |
| M5 | Web 服务 + 前端六页 | ✅ |
| M6 | 创新特性（朗读/壁纸/问答/关键词/检索/提醒） | ✅ |
| M7 | README、启动脚本、性能与隐私复核 | ✅ |
