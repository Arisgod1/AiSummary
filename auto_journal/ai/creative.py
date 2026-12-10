"""创作代理：用一个文本模型写「画面谱 / 音乐谱」，本地渲染，不接生图或音乐 API。

Claude Code 之类的 agent 能做图片、音乐、视频，本质上不是模型直接吐出
PNG / WAV / MP4，而是模型写代码或写结构化参数，再由本地运行时执行。
这里采用更安全、可审计的版本：模型只输出受约束的 JSON 谱，渲染器负责真正
画图与合成音频。这样只有一处文本模型接口，没有额外的媒体 API。
"""
from __future__ import annotations

import json
from typing import Any

from ..config import Config
from .llm import LLMClient

ART_SYSTEM = """你是「浮生手账」的视觉创作代理。
你不调用任何生图 API，而是把用户一天的生活摘要翻译成一份 JSON 画面谱，
交给本地程序化渲染器画成一张无文字、无字母的竖版风景插画。
画面要安静、有呼吸感，像纸上的记忆，不要赛博朋克，不要商业海报。
只输出 JSON，不要解释。"""

SOUND_SYSTEM = """你是「浮生手账」的声音创作代理。
你不调用任何音乐 API，而是把用户一天的生活摘要翻译成一份 JSON 音乐谱，
交给本地合成器生成一段 20-40 秒的、无鼓点冲击的 ambient 环境音乐。
音乐要克制、温暖、留白，适合夜晚写作时轻轻播放。
只输出 JSON，不要解释。"""


def _brief(stats: dict) -> str:
    """只给聚合数据，不发送原始窗口标题。"""
    mood = stats.get("mood") or {}
    weather = stats.get("weather_summary") or ""
    if not weather:
        try:
            current = ((stats.get("weather") or {}).get("payload") or {}).get("current") or {}
            weather = str(current.get("text") or current.get("summary") or "")
        except Exception:
            weather = ""
    categories = [
        {
            "name": c.get("category"),
            "minutes": round(float(c.get("seconds") or 0) / 60),
        }
        for c in (stats.get("categories") or [])[:6]
    ]
    apps = [
        {"name": a.get("app"), "minutes": round(float(a.get("seconds") or 0) / 60)}
        for a in (stats.get("apps") or [])[:6]
    ]
    music = stats.get("music") or {}
    top_song = music.get("top_song") or {}
    keywords = [
        str(k.get("word") if isinstance(k, dict) else k)
        for k in (stats.get("keywords") or [])[:10]
    ]
    brief = {
        "日期": stats.get("display") or stats.get("day") or "",
        "心情": {
            "词": mood.get("label") or mood.get("mood") or "平静",
            "分数": mood.get("score") or 3,
            "颜色": mood.get("color") or "",
        },
        "天气": weather,
        "活跃分钟": round(float(stats.get("active_seconds") or 0) / 60),
        "深度专注分钟": round(float((stats.get("focus") or {}).get("deep_seconds") or 0) / 60),
        "类别": categories,
        "常用应用": apps,
        "音乐": {
            "播放次数": music.get("count") or music.get("plays") or 0,
            "最常听": top_song.get("song") or "",
            "歌手": top_song.get("artist") or "",
        },
        "截图张数": (stats.get("screenshots") or {}).get("count") or 0,
        "好句条数": (stats.get("quotes") or {}).get("count") or 0,
        "关键词": keywords,
        "熬夜": bool(stats.get("night_owl")),
        "深夜活跃": bool(stats.get("late_night")),
    }
    return json.dumps(brief, ensure_ascii=False, indent=1)


def art_user_prompt(stats: dict) -> str:
    return f"""今天的数据摘要：
{_brief(stats)}

请写一份竖版风景画面谱，严格输出 JSON：
{{
  "mood": "两个字的心情词",
  "scene": "一句英文场景描述，例如 quiet lake at dusk",
  "palette": {{
    "sky_top": "#1a1e2c",
    "sky_bottom": "#60687a",
    "glow": "#96a5b9",
    "sun": "#cdd4e0",
    "accent": "#6e788c",
    "hills": ["#343e4a", "#2a323e", "#202830", "#161c24"]
  }},
  "composition": {{
    "horizon": 0.72,
    "light_x": 0.66,
    "light_y": 0.26,
    "light_radius": 0.075,
    "glow_strength": 0.30,
    "cloud": 0.55,
    "stars": 0,
    "rain": 0,
    "snow": 0,
    "fog": 0.10,
    "grain": 1.0,
    "vignette": 0.16,
    "ridge_amp": 1.0,
    "ridge_rough": 0.45
  }}
}}

约束：
- 所有颜色必须是 #RRGGBB；hills 必须正好 4 个颜色，从远到近依次变深。
- horizon 在 0.45-0.85；light_x / light_y 在 0.05-0.95；light_radius 在 0.03-0.14。
- stars 在 0-300；rain / snow 是雨丝或雪花的数量，0-220，通常只开一个。
- 画面里不要出现文字、字母、人物、logo、建筑细节；只做抽象风景。
- 如果今天很安静，就让画面更空；如果今天很热闹，可以让云和光更丰富。
只输出 JSON。"""


def sound_user_prompt(stats: dict) -> str:
    return f"""今天的数据摘要：
{_brief(stats)}

请写一份 20-40 秒的环境音乐谱，严格输出 JSON：
{{
  "title": "不超过 12 个字的曲名",
  "bpm": 60,
  "key": "C",
  "scale": "minor",
  "duration": 26,
  "chords": ["Am", "F", "C", "G"],
  "melody": [
    {{"note": "E5", "beats": 2}},
    {{"note": "D5", "beats": 1.5}},
    {{"note": "C5", "beats": 3}}
  ],
  "texture": 0.5,
  "percussion": 0.12,
  "brightness": 0.45
}}

约束：
- bpm 40-90；duration 18-40 秒；key 用 C/C#/D/D#/E/F/F#/G/G#/A/A#/B。
- scale 只能是 major / minor / pentatonic / dorian。
- chords 3-8 个，用常见和弦名，如 Am、F、C、G、Dm、Em、Bb、E。
- melody 6-20 个音，note 用 A4 / C#5 / Eb4 这种写法，beats 0.5-4。
- texture / percussion / brightness 都是 0-1；夜晚、疲惫时更低，雀跃时可以稍亮。
只输出 JSON。"""


class CreativeAgent:
    """同一个文本模型，负责写画面谱与音乐谱。"""

    def __init__(self, config: Config):
        self.config = config
        self.llm = LLMClient(config)

    def ready(self) -> bool:
        return self.llm.ready()

    def art_spec(self, stats: dict) -> dict | None:
        if not self.ready():
            return None
        return self.llm.chat_json(
            ART_SYSTEM,
            art_user_prompt(stats),
            max_tokens=900,
            temperature=0.95,
        )

    def sound_spec(self, stats: dict) -> dict | None:
        if not self.ready():
            return None
        return self.llm.chat_json(
            SOUND_SYSTEM,
            sound_user_prompt(stats),
            max_tokens=900,
            temperature=0.9,
        )
