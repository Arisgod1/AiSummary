"""月度分享卡：1080×1440 SVG，无需任何生图依赖。"""
from __future__ import annotations

import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from ..context import AppContext
from ..utils import atomic_write_text, get_logger, month_display
from .stats import mood_from_score

logger = get_logger("sharecard")

SERIF = "'Noto Serif SC','Songti SC','STSong',Georgia,serif"
SANS = "'Noto Sans SC','Microsoft YaHei','PingFang SC',sans-serif"
INK = "#1c1a17"
PAPER = "#f6f1e8"


def _wrap(text: str, max_chars: int, max_lines: int) -> list[str]:
    text = (text or "").strip().replace("\n", " ")
    lines: list[str] = []
    current = ""
    for ch in text:
        current += ch
        if len(current) >= max_chars:
            lines.append(current)
            current = ""
            if len(lines) >= max_lines:
                break
    if current and len(lines) < max_lines:
        lines.append(current)
    if lines and len("".join(lines)) < len(text):
        lines[-1] = lines[-1].rstrip("，。；、") + "…"
    return lines or [""]


def _fit(text: str, max_chars: int) -> str:
    text = str(text or "")
    return text if len(text) <= max_chars else text[: max_chars - 1] + "…"


def generate_monthly_card(
    ctx: AppContext,
    stats: dict,
    narrative: dict,
    month: str,
    path: Path | None = None,
) -> str:
    """生成 SVG 分享卡，返回相对 journal 目录的路径。"""
    path = path or (ctx.config.reports_dir / f"{month}-share.svg")
    mood_avg = (stats.get("mood") or {}).get("avg")
    mood = mood_from_score(mood_avg if mood_avg is not None else 3)
    accent = mood.get("color") or "#d6a15f"
    display = month_display(month)
    title_lines = _wrap(str(narrative.get("title") or ""), 15, 2)
    quote_lines = _wrap(
        str(narrative.get("quote") or narrative.get("summary") or ""), 26, 3
    )
    active_hours = round((stats.get("active_seconds") or 0) / 3600, 1)
    days_active = int(stats.get("days_active") or 0)
    days_total = int(stats.get("days_total") or 0)
    longest = (stats.get("focus") or {}).get("longest") or {}
    night_days = int(stats.get("night_owl_days") or 0)
    screenshots = (stats.get("screenshots") or {}).get("count", 0)
    quotes_count = (stats.get("quotes") or {}).get("count", 0)
    top_song = (stats.get("music") or {}).get("top_song") or {}
    keywords = [
        k.get("word") for k in (stats.get("keywords") or [])[:3] if k.get("word")
    ]

    width, height = 1080, 1440
    parts: list[str] = []
    parts.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="月度分享卡">'
    )
    parts.append(
        """<defs>
  <linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#fcf8f0"/>
    <stop offset="1" stop-color="#efe6d5"/>
  </linearGradient>
  <radialGradient id="glow" cx="0.5" cy="0.5" r="0.5">
    <stop offset="0" stop-color="%s" stop-opacity="0.38"/>
    <stop offset="1" stop-color="%s" stop-opacity="0"/>
  </radialGradient>
  <linearGradient id="hill1" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="%s" stop-opacity="0.20"/>
    <stop offset="1" stop-color="%s" stop-opacity="0.04"/>
  </linearGradient>
  <filter id="grain">
    <feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" stitchTiles="stitch"/>
    <feColorMatrix type="saturate" values="0"/>
    <feComponentTransfer><feFuncA type="linear" slope="0.035"/></feComponentTransfer>
  </filter>
</defs>"""
        % (accent, accent, accent, accent)
    )
    parts.append(f'<rect width="{width}" height="{height}" fill="url(#bg)"/>')
    parts.append(
        f'<rect width="{width}" height="{height}" filter="url(#grain)" opacity="0.7"/>'
    )
    parts.append(f'<circle cx="835" cy="250" r="300" fill="url(#glow)"/>')
    parts.append(
        f'<path d="M0,1190 C220,1110 380,1240 600,1170 C820,1100 950,1190 1080,1140 L1080,1440 L0,1440 Z" fill="url(#hill1)"/>'
    )
    parts.append(
        f'<path d="M0,1280 C260,1200 430,1330 700,1250 C900,1192 1000,1260 1080,1230 L1080,1440 L0,1440 Z" fill="{accent}" fill-opacity="0.10"/>'
    )

    # 品牌
    parts.append(
        f'<text x="84" y="96" font-family="{SANS}" font-size="24" fill="{INK}" fill-opacity="0.62" letter-spacing="4">浮生手账 · MONTHLY</text>'
    )
    parts.append(
        f'<text x="996" y="96" text-anchor="end" font-family="{SANS}" font-size="22" fill="{INK}" fill-opacity="0.45">{escape(month)}</text>'
    )
    parts.append(
        f'<line x1="84" y1="122" x2="996" y2="122" stroke="{INK}" stroke-opacity="0.12"/>'
    )

    # 月份与标题
    parts.append(
        f'<text x="84" y="190" font-family="{SANS}" font-size="28" fill="{accent}" letter-spacing="2">{escape(display)}</text>'
    )
    y = 268
    for line in title_lines:
        parts.append(
            f'<text x="84" y="{y}" font-family="{SERIF}" font-size="58" font-weight="600" fill="{INK}">{escape(line)}</text>'
        )
        y += 74

    # 主数字
    parts.append(
        f'<text x="84" y="520" font-family="{SERIF}" font-size="132" font-weight="600" fill="{INK}">{active_hours}</text>'
    )
    parts.append(
        f'<text x="86" y="566" font-family="{SANS}" font-size="30" fill="{INK}" fill-opacity="0.6">小时 · 活跃时间</text>'
    )
    parts.append(
        f'<text x="86" y="610" font-family="{SANS}" font-size="26" fill="{INK}" fill-opacity="0.45">{days_total} 天里有 {days_active} 天在场</text>'
    )

    # 心情点
    mood_score = int(round(float(mood_avg or 3)))
    for i in range(5):
        fill = accent if i < mood_score else INK
        opacity = "1" if i < mood_score else "0.12"
        parts.append(
            f'<circle cx="{790 + i * 38}" cy="470" r="12" fill="{fill}" fill-opacity="{opacity}"/>'
        )
    label = mood.get("label") or "平静"
    parts.append(
        f'<text x="790" y="522" font-family="{SERIF}" font-size="32" fill="{INK}" fill-opacity="0.75">{escape(label)}</text>'
    )
    parts.append(
        f'<text x="790" y="558" font-family="{SANS}" font-size="22" fill="{INK}" fill-opacity="0.45">本月平均心情</text>'
    )

    parts.append(
        f'<line x1="84" y1="650" x2="996" y2="650" stroke="{INK}" stroke-opacity="0.12"/>'
    )

    # 数据卡片
    cards = [
        ("在场天数", f"{days_active} 天", "在屏幕前出现"),
        ("最长专注", f"{longest.get('minutes', 0)} 分", longest.get("app") or "还没有深潜"),
        ("熬夜天数", f"{night_days} 天", "23:30 后仍活跃"),
        ("截图", f"{screenshots} 张", "给日子夹的书签"),
        ("好句", f"{quotes_count} 条", "从生活里捡到的话"),
        (
            "本月战歌",
            _fit(top_song.get("song", "—") if top_song else "—", 12),
            _fit(top_song.get("artist", "") if top_song else "", 18),
        ),
    ]
    card_w, card_h, gap = 432, 140, 24
    for index, (label_text, value, sub) in enumerate(cards):
        col = index % 2
        row = index // 2
        x = 84 + col * (card_w + gap)
        cy = 690 + row * (card_h + gap)
        parts.append(
            f'<rect x="{x}" y="{cy}" width="{card_w}" height="{card_h}" rx="22" '
            f'fill="#ffffff" fill-opacity="0.46" stroke="{INK}" stroke-opacity="0.09"/>'
        )
        parts.append(
            f'<text x="{x + 26}" y="{cy + 40}" font-family="{SANS}" font-size="21" fill="{INK}" fill-opacity="0.5">{escape(label_text)}</text>'
        )
        value_size = 46 if len(str(value)) <= 7 else 34
        parts.append(
            f'<text x="{x + 26}" y="{cy + 100}" font-family="{SERIF}" font-size="{value_size}" font-weight="600" fill="{INK}">{escape(str(value))}</text>'
        )
        if sub:
            parts.append(
                f'<text x="{x + 26}" y="{cy + 124}" font-family="{SANS}" font-size="18" fill="{INK}" fill-opacity="0.4">{escape(str(sub))}</text>'
            )

    # 关键词
    if keywords:
        keyword_text = "  ·  ".join(keywords)
        parts.append(
            f'<text x="84" y="1152" font-family="{SANS}" font-size="22" fill="{INK}" fill-opacity="0.5">{escape(keyword_text)}</text>'
        )

    # 金句
    quote_y = 1204
    for line in quote_lines:
        parts.append(
            f'<text x="84" y="{quote_y}" font-family="{SERIF}" font-size="32" fill="{INK}" fill-opacity="0.82">{escape(line)}</text>'
        )
        quote_y += 46

    parts.append(
        f'<text x="84" y="1370" font-family="{SANS}" font-size="20" fill="{INK}" fill-opacity="0.38">由浮生手账自动生成 · {datetime.date.today().isoformat()}</text>'
    )
    parts.append(
        f'<text x="996" y="1370" text-anchor="end" font-family="{SANS}" font-size="20" fill="{INK}" fill-opacity="0.38">你的今天，值得被温柔记住</text>'
    )
    parts.append("</svg>")

    atomic_write_text(path, "".join(parts))
    try:
        return path.relative_to(ctx.config.journal_dir).as_posix()
    except Exception:
        return path.name
