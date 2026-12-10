"""命令行入口：初始化、常驻运行、生成、查询与体检。"""
from __future__ import annotations

import argparse
import json
import socket
import sys
import time
from importlib.util import find_spec
from pathlib import Path
from urllib.parse import quote

from . import APP_NAME, APP_VERSION
from .agent import create_agent
from .ai.images import ImageService
from .ai.sound import SoundService
from .collectors import CollectorManager
from .context import AppContext
from .extras import ask as ask_ext
from .report import achievements as achievements_report
from .report import capsules as capsules_report
from .report import journal as journal_report
from .report import monthly as monthly_report
from .report import weekly as weekly_report
from .report import yearly as yearly_report
from .report.stats import daily as daily_stats
from .scheduler import Scheduler
from .utils import fmt_duration, get_logger, http_get_json, parse_day, today_str
from .web import server as web_server

logger = get_logger("cli")


# ---------------------------------------------------------------------------
def _print_header(text: str) -> None:
    print()
    print(text)
    print("─" * min(58, max(12, len(text) * 2)))


def _ok(text: str) -> None:
    print(f"  ✓ {text}")


def _warn(text: str) -> None:
    print(f"  ! {text}")


def _info(text: str) -> None:
    print(f"  · {text}")


def _build_ctx(args) -> AppContext:
    return AppContext.build(getattr(args, "root", None))


def _ensure_dirs(ctx: AppContext) -> None:
    for path in (
        ctx.config.data_dir,
        ctx.config.journal_dir,
        ctx.config.covers_dir,
        ctx.config.reports_dir,
        ctx.config.logs_dir,
    ):
        path.mkdir(parents=True, exist_ok=True)


def _geocode(city: str) -> tuple[float, float] | None:
    city = (city or "").strip()
    if not city:
        return None
    url = (
        "https://geocoding-api.open-meteo.com/v1/search?"
        f"name={quote(city)}&count=1&language=zh&format=json"
    )
    try:
        data, status = http_get_json(url, timeout=12)
    except Exception:
        # 初始化时没有网络也要能继续，经纬度稍后可手动补
        return None
    if not isinstance(data, dict):
        return None
    results = data.get("results") or []
    if not results:
        return None
    first = results[0]
    try:
        return float(first.get("latitude")), float(first.get("longitude"))
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
def cmd_init(args) -> int:
    ctx = _build_ctx(args)
    _ensure_dirs(ctx)
    cfg = ctx.config
    if args.nickname:
        cfg.set("app.nickname", args.nickname.strip())
    if args.city:
        cfg.set("user.city", args.city.strip())
        if args.lat is None and args.lon is None:
            point = _geocode(args.city)
            if point:
                cfg.set("user.lat", round(point[0], 4))
                cfg.set("user.lon", round(point[1], 4))
                _ok(f"已定位「{args.city.strip()}」：{point[0]:.4f}, {point[1]:.4f}")
            else:
                _warn("没能自动查到经纬度，可稍后在设置页手动填写。")
    if args.lat is not None:
        cfg.set("user.lat", args.lat)
    if args.lon is not None:
        cfg.set("user.lon", args.lon)
    if args.ai_provider:
        cfg.set("ai.provider", args.ai_provider)
    if args.ai_model:
        cfg.set("ai.model", args.ai_model)
    if args.ai_base:
        cfg.set("ai.base_url", args.ai_base)
    if args.ai_key:
        cfg.set("ai.api_key", args.ai_key)
    cfg.set("app.first_run", False)
    cfg.save()
    _print_header(f"{APP_NAME} · 初始化完成")
    _ok(f"配置：{cfg.path}")
    _ok(f"数据：{cfg.data_dir}")
    _ok(f"手账：{cfg.journal_dir}")
    print()
    print("  接下来：")
    print("    1. 运行  python -m auto_journal run        （采集 + 自动生成 + 网页）")
    print("    2. 打开  http://127.0.0.1:8765/")
    print("    3. 想接大模型：在网页「设置」里填 API Key，或运行 init 时加 --ai-key")
    print()
    return 0


def cmd_run(args) -> int:
    from .winsys import acquire_instance_lock

    if not acquire_instance_lock():
        _print_header(f"{APP_NAME} · 常驻模式")
        _warn("已经有一个浮生手账在运行，先关掉它再启动吧。")
        return 1
    ctx = _build_ctx(args)
    _ensure_dirs(ctx)
    manager = None
    scheduler = None
    _print_header(f"{APP_NAME} · 常驻模式")
    _info(f"数据目录：{ctx.config.data_dir}")
    _info(f"大模型：{ctx.config.get('ai.provider', 'offline')} · {'已就绪' if ctx.config.llm_ready() else '离线叙事'}")
    if not args.no_collect:
        manager = CollectorManager(ctx)
        manager.start()
        _ok("采集器已启动（窗口 / 活动 / 音乐 / 截图 / 剪贴板）")
    else:
        _info("--no-collect：跳过采集")
    if not args.no_scheduler:
        scheduler = Scheduler(ctx)
        scheduler.start()
        _ok("调度器已启动（每日 22:00 手账 · 天气 · 月报 / 周报 / 年报 · 提醒）")
    else:
        _info("--no-scheduler：跳过定时任务")
    try:
        if args.no_web:
            _info("Web 已关闭，按 Ctrl+C 退出。")
            while True:
                time.sleep(1)
        else:
            web_server.serve(ctx, open_browser=not args.no_browser)
    except KeyboardInterrupt:
        print("\n  收到退出信号，正在收尾…")
    finally:
        if scheduler is not None:
            try:
                scheduler.stop()
            except Exception:
                pass
        if manager is not None:
            manager.stop()
        try:
            ctx.shutdown()
        except Exception:
            pass
    return 0


def cmd_web(args) -> int:
    ctx = _build_ctx(args)
    _ensure_dirs(ctx)
    _print_header(f"{APP_NAME} · 仅网页")
    _info("这个模式不启动采集与调度；适合查看已经生成的手账。")
    try:
        web_server.serve(ctx, open_browser=not args.no_browser)
    except KeyboardInterrupt:
        print("\n  网页服务已停止。")
    finally:
        try:
            ctx.shutdown()
        except Exception:
            pass
    return 0


def cmd_collect(args) -> int:
    ctx = _build_ctx(args)
    _ensure_dirs(ctx)
    manager = CollectorManager(ctx)
    _print_header(f"{APP_NAME} · 只采集")
    manager.start()
    minutes = max(0.0, float(args.minutes or 0))
    deadline = time.time() + minutes * 60 if minutes else None
    try:
        while deadline is None or time.time() < deadline:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n  停止采集…")
    finally:
        manager.stop()
        snap = manager.snapshot()
        print()
        for key, state in snap.items():
            _info(f"{key}: {state.get('state', '—')}")
        counts = ctx.db.counts()
        _ok(f"当前累计：{counts.get('activity_minutes', 0)} 分钟活动 · "
            f"{counts.get('window_sessions', 0)} 段窗口 · "
            f"{counts.get('screenshots', 0)} 张截图 · "
            f"{counts.get('clipboard_items', 0)} 条剪贴板")
        ctx.shutdown()
    return 0


def cmd_journal(args) -> int:
    ctx = _build_ctx(args)
    _ensure_dirs(ctx)
    day = parse_day(args.date)
    _print_header(f"{APP_NAME} · 写 {day} 的手账")
    result = journal_report.generate(
        ctx,
        day,
        force=bool(args.force),
        no_image=bool(args.no_image),
        desktop_effects=not bool(args.no_effects),
    )
    status = result.get("status")
    if status == "exists":
        _ok(f"已经写过：{result.get('title', '')}")
    elif status == "skipped":
        _warn(result.get("reason") or "没有采集到数据")
    else:
        _ok(f"写好了：{result.get('title', '')}")
        _ok(f"情绪：{result.get('mood', '')} · 来源：{result.get('source', '')}")
        if result.get("cover"):
            _ok(f"封面：{ctx.config.journal_dir / result['cover']}")
        if result.get("image_error"):
            _info(f"封面回退原因：{result['image_error']}")
        if result.get("sound"):
            _ok(f"旋律：{ctx.config.journal_dir / result['sound']}（{result.get('sound_provider', '')}）")
        elif result.get("sound_error"):
            _info(f"旋律回退原因：{result['sound_error']}")
    _info(f"文件：{result.get('path') or '—'}")
    for badge in result.get("achievements") or []:
        print(f"  ✦ 解锁徽章：{badge.get('icon', '')} {badge.get('name', '')}")
    ctx.shutdown()
    return 0


def cmd_create(args) -> int:
    """只生成创作物：封面画面 + 本地环境音乐。"""
    ctx = _build_ctx(args)
    _ensure_dirs(ctx)
    day = parse_day(args.date)
    stats = daily_stats(ctx, day)
    _print_header(f"{APP_NAME} · 创作 {day}")
    if not args.no_image:
        cover = ImageService(ctx).generate(day, "", stats=stats, force=bool(args.force))
        if cover.get("path"):
            _ok(f"封面：{cover['path']}（{cover.get('provider', '')}）")
        else:
            _warn(f"封面没有生成：{cover.get('error', '')}")
    if not args.no_sound:
        sound = SoundService(ctx).generate(day, stats, force=bool(args.force))
        if sound.get("path"):
            _ok(f"旋律：{sound['path']}（{sound.get('provider', '')}）")
        else:
            _warn(f"旋律没有生成：{sound.get('error', '')}")
    _info("创作代理只输出画面谱 / 音乐谱，渲染全在本机完成，不调用媒体 API。")
    ctx.shutdown()
    return 0


def cmd_agent(args) -> int:
    ctx = _build_ctx(args)
    _ensure_dirs(ctx)
    task = " ".join(args.task).strip()
    if not task:
        _warn("请告诉代理要做什么，例如：看看我最近一周的状态，写一篇手账。")
        ctx.shutdown()
        return 1
    mode = args.mode or str(ctx.config.get("agent.mode", "assistant"))
    if mode not in ("readonly", "assistant", "autonomous"):
        mode = "assistant"

    def confirm(name: str, tool_args: dict) -> bool:
        if args.yes or mode == "autonomous":
            return True
        detail = json.dumps(tool_args or {}, ensure_ascii=False)
        print(f"\n  代理想调用：{name}")
        print(f"  参数：{detail[:400]}")
        try:
            answer = input("  允许写入 / 生成吗？[y/N] ").strip().lower()
        except EOFError:
            return False
        return answer in ("y", "yes", "是", "好")

    _print_header(f"{APP_NAME} · 本地代理")
    print(f"  任务：{task}")
    print(f"  模式：{mode}")
    result = create_agent(
        ctx, mode=mode, confirm=confirm, backend=getattr(args, "backend", None)
    ).run(task, session_id=args.session)
    print()
    if result.steps:
        print("  工具轨迹：")
        for step in result.steps:
            symbol = "✓" if step.status == "ok" else ("·" if step.status == "denied" else "!")
            print(f"    {symbol} {step.tool}  {step.result or step.error}")
        print()
    if result.error:
        _warn(result.error)
    if result.answer:
        print(f"  {APP_NAME}：{result.answer}")
    _info(f"会话：{result.session_id} · 状态：{result.status}")
    if args.json:
        print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
    ctx.shutdown()
    return 0 if result.status in ("ok", "max_steps") else 1


def cmd_monthly(args) -> int:
    ctx = _build_ctx(args)
    _ensure_dirs(ctx)
    _print_header(f"{APP_NAME} · 月度报告")
    result = monthly_report.generate(
        ctx,
        args.month,
        force=bool(args.force),
        share_card=not bool(args.no_share_card),
    )
    _report_result(result)
    ctx.shutdown()
    return 0


def cmd_weekly(args) -> int:
    ctx = _build_ctx(args)
    _ensure_dirs(ctx)
    _print_header(f"{APP_NAME} · 周报")
    result = weekly_report.generate(ctx, args.week, force=bool(args.force))
    _report_result(result)
    ctx.shutdown()
    return 0


def cmd_yearly(args) -> int:
    ctx = _build_ctx(args)
    _ensure_dirs(ctx)
    _print_header(f"{APP_NAME} · 年度报告")
    result = yearly_report.generate(ctx, args.year, force=bool(args.force))
    _report_result(result)
    ctx.shutdown()
    return 0


def _report_result(result: dict) -> None:
    if result.get("status") == "exists":
        _ok(f"已经生成过：{result.get('period')}")
    elif result.get("status") == "skipped":
        _warn(result.get("reason") or "区间内数据不足")
    else:
        _ok(f"{result.get('period', '')} 报告完成")
    _info(f"文件：{result.get('path') or '—'}")
    for line in result.get("highlights") or []:
        print(f"  ✦ {line}")
    if result.get("sharecard"):
        _info(f"分享卡：{result['sharecard']}")


def cmd_ask(args) -> int:
    ctx = _build_ctx(args)
    question = " ".join(args.question).strip()
    if not question:
        _warn("请写下一个问题，例如：我最近熬夜多吗？")
        return 1
    result = ask_ext.answer(ctx, question, days=int(args.days or 30))
    _print_header("问问你的手账")
    print(f"  你：{question}")
    print()
    print(f"  {APP_NAME}：{result.get('answer', '')}")
    print()
    _info(f"回答方式：{'大模型' if result.get('mode') == 'llm' else '离线规则'} · 依据最近 {result.get('days', 30)} 天")
    ctx.shutdown()
    return 0


def cmd_stats(args) -> int:
    ctx = _build_ctx(args)
    day = parse_day(args.date)
    stats = daily_stats(ctx, day)
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2, default=str))
        ctx.shutdown()
        return 0
    _print_header(f"{day} · 一天的数据")
    _ok(f"活跃 {fmt_duration(stats.get('active_seconds', 0))} · 打字 {stats.get('typing_minutes', 0)} 分钟 · 专注最长 {stats.get('longest_focus_minutes', 0)} 分钟")
    _ok(f"娱乐社交 {fmt_duration(stats.get('slacking_seconds', 0))} · 切换 {stats.get('context_switches', 0)} 次")
    music = stats.get("music") or {}
    _ok(f"音乐 {music.get('count', 0)} 段 · 截图 {(stats.get('screenshots') or {}).get('count', 0)} 张 · 好句 {(stats.get('quotes') or {}).get('count', 0)} 条")
    _ok(f"心情 {stats.get('mood', {}).get('label', '—')} · 连续记录 {stats.get('streak_days', 0)} 天")
    print()
    print("  类别：")
    for cat in (stats.get("categories") or [])[:8]:
        print(f"    {cat.get('category', '—'):<6} {fmt_duration(cat.get('seconds', 0)):>10}  {round(float(cat.get('share', 0)) * 100)}%")
    apps = stats.get("apps") or []
    if apps:
        print("  应用：")
        for app in apps[:8]:
            print(f"    {app.get('app', '—'):<22} {fmt_duration(app.get('seconds', 0)):>10}")
    ctx.shutdown()
    return 0


def cmd_search(args) -> int:
    ctx = _build_ctx(args)
    query = " ".join(args.query).strip()
    if not query:
        _warn("请输入要搜索的词。")
        return 1
    _print_header(f"搜索：{query}")
    hits = 0
    for row in ctx.db.list_journals(limit=500):
        path = Path(row.get("path") or "")
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        index = text.casefold().find(query.casefold())
        if index < 0:
            continue
        snippet = " ".join(text[max(0, index - 45): index + len(query) + 65].split())
        print(f"  {row.get('day')} · {row.get('title', '')}")
        print(f"    …{snippet}…")
        hits += 1
        if hits >= 15:
            break
    for row in ctx.db.clipboard_search(query, limit=10):
        print(f"  摘抄 · {row.get('day', '')}")
        print(f"    {str(row.get('text') or '')[:120]}")
        hits += 1
    if not hits:
        _warn("没有找到。")
    else:
        _info(f"共 {hits} 条相关结果")
    ctx.shutdown()
    return 0


def cmd_capsule(args) -> int:
    ctx = _build_ctx(args)
    if args.create:
        open_day = (args.open_day or "").strip()
        if open_day:
            parsed_day = parse_day(open_day)
            if parsed_day != open_day or parsed_day <= today_str():
                _warn("开启日期需要是未来的某一天，格式 YYYY-MM-DD。")
                ctx.shutdown()
                return 1
        capsule_id = capsules_report.create(ctx, args.create, open_day or None)
        if capsule_id:
            _ok(f"时间胶囊 #{capsule_id} 已埋下，开启日 {open_day or '一年后'}")
        else:
            _warn("胶囊内容为空。")
        ctx.shutdown()
        return 0 if capsule_id else 1
    if args.open_id:
        opened = capsules_report.open_capsule(ctx, args.open_id)
        row = ctx.db.fetch_one("SELECT * FROM capsules WHERE id=?", (args.open_id,))
        if not row:
            _warn("胶囊不存在。")
        elif opened:
            try:
                achievements_report.evaluate(ctx)
            except Exception:
                pass
            _ok("胶囊打开了：")
            print(f"  {row.get('content', '')}")
        else:
            _warn("胶囊已经打开过，或还没到开启日。")
        ctx.shutdown()
        return 0
    _print_header("时间胶囊")
    rows = capsules_report.list_all(ctx)
    if not rows:
        _info("还没有胶囊。可以用 --create 埋一枚。")
    for row in rows:
        state = "已打开" if row.get("opened") else ("可开启" if row.get("is_due") else "未到期")
        print(f"  #{row.get('id')} · {row.get('open_day')} · {state}")
        if row.get("opened") or row.get("is_due"):
            print(f"    {str(row.get('content') or '')[:100]}")
    ctx.shutdown()
    return 0


def cmd_prune(args) -> int:
    ctx = _build_ctx(args)
    days = max(1, int(args.days))
    deleted = ctx.db.prune(days)
    _ok(f"清理了 {deleted} 条早于 {days} 天的原始采集记录。手账与报告不受影响。")
    ctx.shutdown()
    return 0


def cmd_doctor(args) -> int:
    ctx = _build_ctx(args)
    cfg = ctx.config
    _print_header(f"{APP_NAME} {APP_VERSION} · 本机体检")
    _ok(f"Python {sys.version.split()[0]} · {sys.platform}")
    _ok(f"程序目录：{ctx.root}")
    _ok(f"配置文件：{cfg.path}")
    _ok(f"数据库：{cfg.db_path}（{ctx.db.db_size() / 1024 / 1024:.1f} MB）")
    counts = ctx.db.counts()
    _info(
        f"数据：{counts.get('journals', 0)} 篇手账 · {counts.get('reports', 0)} 份报告 · "
        f"{counts.get('activity_minutes', 0)} 分钟活动 · {counts.get('screenshots', 0)} 张截图"
    )
    journals = ctx.db.list_journals(limit=1)
    if journals:
        _ok(f"最近手账：{journals[0].get('day')} · {journals[0].get('title', '')}")
    else:
        _warn("还没有手账，先运行 journal 或 run。")
    print()
    optional = {
        "requests": "更稳的 HTTP 客户端（可选）",
        "winsdk": "系统媒体会话（可选）",
        "PIL": "图片处理（可选）",
        "psutil": "进程信息（可选）",
    }
    for module, desc in optional.items():
        _ok(f"{module}: 已安装 · {desc}") if find_spec(module) else _info(f"{module}: 未安装 · {desc}")
    from .winsys import IS_WINDOWS, platform_name

    _ok(f"系统窗口接口：{platform_name()}") if IS_WINDOWS else _warn("非 Windows，窗口/活动采集会降级")
    print()
    _ok(f"大模型：{cfg.get('ai.provider')} · {'就绪' if cfg.llm_ready() else '离线叙事'}")
    _ok(f"封面：{cfg.image_ready()}")
    _ok(
        "环境音乐："
        + ("开启" if bool(cfg.get("features.daily_soundtrack", False)) else "关闭")
    )
    _ok(
        "本地代理："
        + (
            f"{cfg.get('agent.backend', 'builtin')} · {cfg.get('agent.mode', 'assistant')}"
            if bool(cfg.get("agent.enabled", True))
            else "已关闭"
        )
    )
    _ok(
        "夜间自主手账："
        + (
            "开启（失败回退固定流水线）"
            if bool(cfg.get("agent.autonomous_daily", False)) and cfg.llm_ready()
            else "关闭"
        )
    )
    print()
    for directory in cfg.screenshot_dirs():
        if directory.exists():
            _ok(f"截图目录可读：{directory}")
        else:
            _info(f"截图目录不存在（可忽略）：{directory}")
    host = str(cfg.get("web.host", "127.0.0.1"))
    port = int(cfg.get("web.port", 8765) or 8765)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, port))
        _ok(f"端口可用：{host}:{port}")
    except OSError:
        _warn(f"端口被占用：{host}:{port}，可修改 config.json 的 web.port")
    print()
    _info("隐私：窗口标题只在本机使用；剪贴板会过滤密码、链接、手机号等敏感内容。")
    ctx.shutdown()
    return 0


def cmd_version(args) -> int:
    print(f"{APP_NAME} {APP_VERSION}")
    return 0


# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fushou",
        description=f"{APP_NAME}：零输入的全自动 AI 每日生活手账。",
    )
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {APP_VERSION}")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=None, help="程序根目录（默认自动识别）")
    sub = parser.add_subparsers(dest="command", title="命令")

    p = sub.add_parser("init", parents=[common], help="初始化配置与目录")
    p.add_argument("--nickname", default="", help="手账里对你的称呼")
    p.add_argument("--city", default="", help="城市名，会自动尝试定位")
    p.add_argument("--lat", type=float, default=None, help="纬度")
    p.add_argument("--lon", type=float, default=None, help="经度")
    p.add_argument("--ai-provider", choices=["offline", "openai", "anthropic"], default="")
    p.add_argument("--ai-model", default="")
    p.add_argument("--ai-base", default="")
    p.add_argument("--ai-key", default="")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("run", parents=[common], help="常驻：采集 + 调度 + 网页")
    p.add_argument("--no-web", action="store_true", help="不启动网页")
    p.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    p.add_argument("--no-collect", action="store_true", help="不启动采集器")
    p.add_argument("--no-scheduler", action="store_true", help="不启动定时任务")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("web", parents=[common], help="只启动网页查看手账")
    p.add_argument("--no-browser", action="store_true")
    p.set_defaults(func=cmd_web)

    p = sub.add_parser("collect", parents=[common], help="只运行采集器")
    p.add_argument("--minutes", type=float, default=0, help="运行多少分钟后自动停止，0 为一直运行")
    p.set_defaults(func=cmd_collect)

    p = sub.add_parser("journal", parents=[common], help="生成指定日期的手账")
    p.add_argument("--date", default=None, help="YYYY-MM-DD，默认今天")
    p.add_argument("--force", action="store_true", help="重写已有手账")
    p.add_argument("--no-image", action="store_true", help="跳过封面生成")
    p.add_argument("--no-effects", action="store_true", help="跳过朗读/壁纸等桌面效果")
    p.set_defaults(func=cmd_journal)

    p = sub.add_parser("create", parents=[common], help="用创作代理生成封面与本地环境音乐")
    p.add_argument("--date", default=None, help="YYYY-MM-DD，默认今天")
    p.add_argument("--force", action="store_true", help="重新生成已有封面 / 旋律")
    p.add_argument("--no-image", action="store_true", help="只生成旋律")
    p.add_argument("--no-sound", action="store_true", help="只生成封面")
    p.set_defaults(func=cmd_create)

    p = sub.add_parser("agent", parents=[common], help="让本地代理自主调用工具、记忆与创作")
    p.add_argument("task", nargs="+", help="用自然语言描述任务")
    p.add_argument("--mode", choices=["readonly", "assistant", "autonomous"], default=None)
    p.add_argument(
        "--backend",
        choices=["builtin", "claude-code"],
        default=None,
        help="本次使用的后端，默认读 agent.backend",
    )
    p.add_argument("--session", default=None, help="继续已有会话 ID")
    p.add_argument("--yes", action="store_true", help="自动允许写入 / 生成媒体")
    p.add_argument("--json", action="store_true", help="输出完整 JSON")
    p.set_defaults(func=cmd_agent)

    p = sub.add_parser("monthly", parents=[common], help="生成月度报告")
    p.add_argument("--month", default=None, help="YYYY-MM，默认上个月")
    p.add_argument("--force", action="store_true")
    p.add_argument("--no-share-card", action="store_true")
    p.set_defaults(func=cmd_monthly)

    p = sub.add_parser("weekly", parents=[common], help="生成周报")
    p.add_argument("--week", default=None, help="YYYY-Www，默认本周")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_weekly)

    p = sub.add_parser("yearly", parents=[common], help="生成年度报告")
    p.add_argument("--year", default=None, help="YYYY，默认上一年")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_yearly)

    p = sub.add_parser("ask", parents=[common], help="问问你的手账")
    p.add_argument("question", nargs="+")
    p.add_argument("--days", type=int, default=30)
    p.set_defaults(func=cmd_ask)

    p = sub.add_parser("stats", parents=[common], help="查看某天的统计数据")
    p.add_argument("--date", default=None)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser("search", parents=[common], help="搜索手账与摘抄")
    p.add_argument("query", nargs="+")
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("capsule", parents=[common], help="时间胶囊")
    p.add_argument("--create", default="", help="埋下一句话")
    p.add_argument("--open-day", default=None, help="开启日期 YYYY-MM-DD，默认一年后")
    p.add_argument("--open-id", type=int, default=0, help="打开指定胶囊")
    p.set_defaults(func=cmd_capsule)

    p = sub.add_parser("prune", parents=[common], help="清理过期的原始采集数据")
    p.add_argument("--days", type=int, default=180)
    p.set_defaults(func=cmd_prune)

    p = sub.add_parser("doctor", parents=[common], help="检查本机环境与数据")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("version", parents=[common], help="显示版本")
    p.set_defaults(func=cmd_version)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        print()
        print(f"  从 `python -m auto_journal init` 开始。")
        return 0
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("\n  已退出。")
        return 130
    except Exception as exc:
        logger.exception("命令执行失败: %s", exc)
        print(f"\n  出错了：{exc}", file=sys.stderr)
        print("  可以把上面这段错误发给我，或看看 data/logs/auto_journal.log。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
