# 浮生手账 · 任务清单

> 状态标记：`[x]` 已实现；本项目按用户要求不编写自动化测试，验收以 `spec.md` 的人工核对清单为准。

## M1 基础

- [x] T01 项目章程、需求规格、技术方案（SDD）
- [x] T02 `config.py`：默认配置、深合并、环境变量覆盖、原子保存
- [x] T03 `utils.py`：时区/时间格式化、中文时长、HTTP 客户端、原子写、PNG 编码、哈希
- [x] T04 `db.py`：建表、索引、WAL、批量 upsert、查询封装
- [x] T05 `winsys.py`：前台窗口、空闲时长、剪贴板、键盘计数钩子、壁纸、进程名
- [x] T06 `categories.py`：应用分类规则与浏览器标题启发式
- [x] T07 `runtime.py` + `context.py`：心跳、任务队列、依赖容器

## M2 采集

- [x] T10 活跃/空闲采集器（分钟聚合、键盘计数）
- [x] T11 前台窗口会话采集器（跨午夜切分、隐私过滤）
- [x] T12 音乐采集器（播放器标题解析 + winsdk 可选）
- [x] T13 截图扫描采集器（多目录、去重）
- [x] T14 剪贴板好句采集器（序列号、长度/敏感词过滤、哈希）
- [x] T15 天气采集器（Open-Meteo、中文映射、缓存）
- [x] T16 采集器管理器：独立线程、异常自愈、优雅退出

## M3 生成核心

- [x] T20 `stats.py`：日聚合（活跃、打字、类别、应用、专注段、音乐、截图、好句、关键词、48 段曲线）
- [x] T21 `stats.py`：月/周/年聚合、连续天数、个人纪录
- [x] T22 `ai/prompts.py`：人设、JSON 输出契约、封面提示词
- [x] T23 `ai/llm.py`：OpenAI 兼容 + Anthropic、重试、JSON 解析、Key 缺失检测
- [x] T24 `ai/offline.py`：日期种子模板、情绪估值、金句池
- [x] T25 `ai/images.py`：Pollinations、OpenAI Images、程序化风景 PNG（纯标准库）
- [x] T26 `report/journal.py`：流水线、Markdown 模板、原子写、幂等
- [x] T27 `report/achievements.py`：17 枚徽章定义、进度、结算
- [x] T28 `report/monthly.py`：月报 + AI/离线叙事
- [x] T29 `report/weekly.py`：周报
- [x] T30 `report/yearly.py`：年报 + 时间胶囊
- [x] T31 `report/sharecard.py`：1080×1440 SVG 分享卡
- [x] T32 `report/capsules.py`：胶囊到期查询/开启

## M4 调度

- [x] T40 `scheduler.py`：每日 22:00、天气、月初月报、周日周报、年初年报、补跑
- [x] T41 熬夜提醒 / 久坐提醒（可选）
- [x] T42 心跳与任务运行去重（job_runs）

## M5 Web

- [x] T50 `web/server.py`：路由、JSON、gzip、缓存、静态文件、安全校验
- [x] T51 `web/markdown.py`：受控 Markdown 渲染
- [x] T52 API：status/overview/trends/heatmap/journals/journal/reports/report/gallery/media/quotes/achievements/insights/search/ask/settings/speak/capsule/jobs
- [x] T53 前端框架：hash 路由、主题、组件、fetch 缓存、骨架/空/错误态
- [x] T54 今日页视觉与图表
- [x] T55 手账页（热力图、卡片流、阅读层、搜索）
- [x] T56 报告页（月/周/年、分享卡）
- [x] T57 洞察页（趋势、星期、天气、纪录、词云、战歌榜）
- [x] T58 花园页（金句墙、成就、胶囊）
- [x] T59 设置页（配置保存、状态、日志）
- [x] T60 无障碍与响应式、打印样式、减少动效

## M6 创新

- [x] T70 有声手账（Windows SAPI）
- [x] T71 心情壁纸（SystemParametersInfoW）
- [x] T72 对话式回顾（LLM + 本地规则引擎）
- [x] T73 关键词云（标题 + AI 标签 + 剪贴板）
- [x] T74 全文检索（手账 + 好句）
- [x] T75 Windows Toast 提醒
- [x] T76 时间胶囊展示、创建与到期开启（API + CLI + 网页）
- [x] T77 今日一句 / 换一句
- [x] T78 手账纯文本复制 / Markdown 下载 / 打印
- [x] T79 本机 Host / Origin 校验与 CSP 防护（防 DNS rebinding、跨站读取）
- [x] T79b 静默启动（`start_silent.vbs`）与 `.gitignore` 隐私交付
- [x] T79c 创作代理：同一文本模型输出 JSON 画面谱，本地渲染 PNG（`ai/creative.py` + `ai/images.py`）
- [x] T79d 每日心情旋律：JSON 音乐谱 + 纯标准库 WAV 合成、今日页播放器与 `create` 子命令（`ai/sound.py`）
- [x] T79e 本地 Agent：上下文 / 原生 tool calling / 工具白名单 / 三档权限 / SQLite 记忆 / 会话 / 审计 / CLI `agent` / 网页代理页（`agent/`）
- [x] T79f 夜间自主手账：`agent.autonomous_daily` 让调度器在每日生成时间调用 `daily_ritual`，成功写 job_runs，失败当次回退固定流水线（`scheduler.py`）
- [x] T79g 可切换后端：`agent.backend = builtin | claude-code`，Claude Code CLI 受限工具、预算、JSON 结果解析与 `agent_runs` 审计（`agent/backends.py`）
- [x] T79h 生成后推送：每日手账成功写入后发送 Windows Toast，可在设置关闭（`scheduler.py`）

## M7 交付

- [x] T80 `cli.py` 子命令（init/run/web/collect/journal/create/monthly/weekly/yearly/ask/stats/doctor）
- [x] T81 `config.example.json` + 首次运行自动生成
- [x] T82 `README.md`（安装、配置、隐私、常见问题）
- [x] T83 `start.bat` 一键启动
- [x] T84 静态语法检查（`py_compile`，非功能测试）
- [x] T85 最终隐私与性能复核清单
