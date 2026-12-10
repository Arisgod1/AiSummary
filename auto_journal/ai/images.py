"""封面插画：Pollinations / OpenAI Images / 纯标准库程序化风景。"""
from __future__ import annotations

import base64
import math
import random
import re
import urllib.parse
from pathlib import Path
from typing import Any

from ..context import AppContext
from ..utils import (
    atomic_write_bytes,
    download_bytes,
    get_logger,
    http_post_json,
    stable_seed,
    write_png,
)
from .creative import CreativeAgent

logger = get_logger("image")

RAIN_CODES = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99}
SNOW_CODES = {71, 73, 75, 77, 85, 86}
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")

MOOD_PALETTES: dict[int, dict[str, Any]] = {
    1: {
        "sky_top": (26, 30, 44),
        "sky_bottom": (96, 104, 118),
        "hills": [(52, 62, 74), (42, 50, 62), (32, 40, 50), (22, 28, 36)],
        "glow": (150, 165, 185),
        "sun": (205, 212, 224),
        "stars": (200, 210, 230),
        "accent": (110, 120, 140),
    },
    2: {
        "sky_top": (44, 40, 58),
        "sky_bottom": (164, 142, 128),
        "hills": [(102, 84, 78), (82, 68, 64), (62, 52, 50), (44, 38, 38)],
        "glow": (210, 180, 150),
        "sun": (235, 205, 175),
        "stars": (220, 210, 200),
        "accent": (160, 130, 120),
    },
    3: {
        "sky_top": (96, 128, 140),
        "sky_bottom": (226, 214, 190),
        "hills": [(112, 130, 110), (88, 108, 92), (66, 86, 74), (46, 62, 54)],
        "glow": (255, 235, 195),
        "sun": (255, 240, 205),
        "stars": (235, 240, 235),
        "accent": (150, 160, 130),
    },
    4: {
        "sky_top": (62, 82, 104),
        "sky_bottom": (244, 192, 140),
        "hills": [(118, 94, 80), (96, 76, 66), (74, 60, 54), (52, 44, 40)],
        "glow": (255, 190, 120),
        "sun": (255, 215, 150),
        "stars": (235, 230, 220),
        "accent": (210, 150, 100),
    },
    5: {
        "sky_top": (80, 112, 136),
        "sky_bottom": (252, 205, 166),
        "hills": [(150, 105, 90), (124, 88, 78), (98, 72, 66), (72, 54, 50)],
        "glow": (255, 180, 130),
        "sun": (255, 225, 170),
        "stars": (245, 235, 220),
        "accent": (230, 150, 110),
    },
}


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        int(a[0] + (b[0] - a[0]) * t),
        int(a[1] + (b[1] - a[1]) * t),
        int(a[2] + (b[2] - a[2]) * t),
    )


def _night_palette(palette: dict) -> dict:
    dark = (10, 14, 26)
    result = dict(palette)
    result["sky_top"] = _mix(palette["sky_top"], dark, 0.55)
    result["sky_bottom"] = _mix(palette["sky_bottom"], dark, 0.62)
    result["hills"] = [_mix(c, dark, 0.55) for c in palette["hills"]]
    result["glow"] = _mix(palette["glow"], (140, 155, 190), 0.6)
    result["sun"] = (222, 226, 238)
    result["accent"] = _mix(palette["accent"], (90, 100, 130), 0.5)
    return result


def _weather_palette(palette: dict, rain: bool, snow: bool) -> dict:
    result = dict(palette)
    if rain:
        grey = (95, 105, 118)
        result["sky_top"] = _mix(palette["sky_top"], grey, 0.3)
        result["sky_bottom"] = _mix(palette["sky_bottom"], grey, 0.25)
        result["hills"] = [_mix(c, grey, 0.2) for c in palette["hills"]]
    elif snow:
        pale = (225, 232, 238)
        result["sky_top"] = _mix(palette["sky_top"], pale, 0.2)
        result["sky_bottom"] = _mix(palette["sky_bottom"], pale, 0.35)
        result["hills"] = [_mix(c, pale, 0.12) for c in palette["hills"]]
    return result


def _hex_rgb(value: Any, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    text = str(value or "").strip()
    if re.fullmatch(r"#?[0-9a-fA-F]{6}", text):
        text = text.lstrip("#")
        return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
    return fallback


def _unit(value: Any, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(0.0, min(1.0, number))


def _normalize_art_spec(
    spec: dict,
    *,
    mood_score: int,
    night: bool,
    rain: bool,
    snow: bool,
) -> dict:
    """把模型输出的画面谱收敛到渲染器能安全执行的范围内。"""
    palette = dict(MOOD_PALETTES.get(int(mood_score), MOOD_PALETTES[3]))
    if night:
        palette = _night_palette(palette)
    if rain or snow:
        palette = _weather_palette(palette, rain, snow)
    comp: dict[str, Any] = {
        "horizon": 0.72,
        "light_x": 0.66,
        "light_y": 0.26,
        "light_radius": 0.075,
        "glow_strength": 0.30,
        "cloud": 0.55,
        "stars": 150 if night else 0,
        "rain": 160 if rain else 0,
        "snow": 180 if snow else 0,
        "fog": 0.10,
        "grain": 1.0,
        "vignette": 0.16,
        "ridge_amp": 1.0,
        "ridge_rough": 0.45,
        "night": night,
    }

    raw_palette = spec.get("palette")
    if isinstance(raw_palette, dict):
        for key in ("sky_top", "sky_bottom", "glow", "sun", "accent", "stars"):
            if key in raw_palette:
                palette[key] = _hex_rgb(raw_palette.get(key), palette[key])
        hills = raw_palette.get("hills")
        if isinstance(hills, list) and len(hills) >= 4:
            palette["hills"] = [
                _hex_rgb(hills[index], palette["hills"][index])
                for index in range(4)
            ]

    raw_comp = spec.get("composition")
    if isinstance(raw_comp, dict):
        comp["horizon"] = max(0.45, min(0.85, _safe_float(raw_comp.get("horizon"), 0.72)))
        comp["light_x"] = max(0.05, min(0.95, _safe_float(raw_comp.get("light_x"), 0.66)))
        comp["light_y"] = max(0.05, min(0.95, _safe_float(raw_comp.get("light_y"), 0.26)))
        comp["light_radius"] = max(
            0.03, min(0.14, _safe_float(raw_comp.get("light_radius"), 0.075))
        )
        comp["glow_strength"] = max(
            0.0, min(0.55, _safe_float(raw_comp.get("glow_strength"), 0.30))
        )
        comp["cloud"] = _unit(raw_comp.get("cloud"), 0.55)
        comp["fog"] = max(0.0, min(0.4, _safe_float(raw_comp.get("fog"), 0.10)))
        comp["grain"] = max(0.0, min(2.0, _safe_float(raw_comp.get("grain"), 1.0)))
        comp["vignette"] = max(
            0.0, min(0.4, _safe_float(raw_comp.get("vignette"), 0.16))
        )
        comp["ridge_amp"] = max(
            0.4, min(1.8, _safe_float(raw_comp.get("ridge_amp"), 1.0))
        )
        comp["ridge_rough"] = max(
            0.0, min(1.2, _safe_float(raw_comp.get("ridge_rough"), 0.45))
        )
        stars = raw_comp.get("stars")
        if isinstance(stars, bool):
            comp["stars"] = 150 if stars else 0
        elif stars is not None:
            comp["stars"] = int(max(0, min(300, _safe_float(stars, 0))))
        storm = raw_comp.get("rain")
        if isinstance(storm, bool):
            comp["rain"] = 160 if storm else 0
        elif storm is not None:
            comp["rain"] = int(max(0, min(220, _safe_float(storm, 0))))
        snow_count = raw_comp.get("snow")
        if isinstance(snow_count, bool):
            comp["snow"] = 180 if snow_count else 0
        elif snow_count is not None:
            comp["snow"] = int(max(0, min(220, _safe_float(snow_count, 0))))
        if isinstance(raw_comp.get("night"), bool):
            comp["night"] = bool(raw_comp.get("night"))
    return {"palette": palette, "composition": comp}


def _safe_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def render_procedural_cover(
    path: Path,
    *,
    seed_text: str,
    mood_score: int = 3,
    night: bool = False,
    rain: bool = False,
    snow: bool = False,
    width: int = 1024,
    height: int = 1280,
    spec: dict | None = None,
) -> None:
    """生成一张抽象风景封面，纯标准库，约 1-3 秒。

    spec 是创作代理输出的受限画面谱；为空时保持原来的确定性程序化风景。
    """
    width = max(512, min(1536, int(width)))
    height = max(512, min(1920, int(height)))
    seed = stable_seed(seed_text, "cover")
    rng = random.Random(seed)
    normalized = (
        _normalize_art_spec(
            spec,
            mood_score=int(mood_score),
            night=night,
            rain=rain,
            snow=snow,
        )
        if isinstance(spec, dict) and spec
        else None
    )
    if normalized:
        palette = normalized["palette"]
        comp = normalized["composition"]
        night = bool(comp.get("night", night))
        rain = int(comp.get("rain") or 0) > 0
        snow = int(comp.get("snow") or 0) > 0
    else:
        palette = dict(MOOD_PALETTES.get(int(mood_score), MOOD_PALETTES[3]))
        if night:
            palette = _night_palette(palette)
        if rain or snow:
            palette = _weather_palette(palette, rain, snow)
        comp = {
            "horizon": 0.72,
            "light_x": 0.66 + rng.uniform(-0.05, 0.05),
            "light_y": 0.26 + rng.uniform(-0.03, 0.03),
            "light_radius": 0.075 + rng.uniform(-0.01, 0.01),
            "glow_strength": 0.30,
            "cloud": 0.55,
            "stars": 150 if night else 0,
            "rain": 160 if rain else 0,
            "snow": 180 if snow else 0,
            "fog": 0.10,
            "grain": 1.0,
            "vignette": 0.16,
            "ridge_amp": 1.0,
            "ridge_rough": 0.45,
            "night": night,
        }

    sky_top = palette["sky_top"]
    sky_bottom = palette["sky_bottom"]
    hills = palette["hills"]
    glow = palette["glow"]
    sun_color = palette["sun"]
    accent = palette["accent"]
    stars_color = palette["stars"]

    pixels = bytearray(width * height * 3)
    sx = width * float(comp["light_x"])
    sy = height * float(comp["light_y"])
    sun_r = width * float(comp["light_radius"])
    glow_r = sun_r * 4.2
    glow_strength = float(comp["glow_strength"])
    cloud_threshold = 1.0 - 0.8 * float(comp["cloud"])
    sky_end = height * float(comp["horizon"])

    # 预计算山脊
    ridge_layers: list[list[int]] = []
    phase_base = rng.uniform(0, math.tau)
    ridge_amp = float(comp["ridge_amp"])
    ridge_rough = float(comp["ridge_rough"])
    for layer in range(4):
        base_y = height * (0.56 + 0.105 * layer)
        amp = height * (0.032 + 0.016 * layer) * ridge_amp
        freq = 0.0022 + 0.0012 * layer
        phase = phase_base + layer * 1.7
        ridge: list[int] = []
        for x in range(width):
            y = (
                base_y
                + amp * math.sin(x * freq + phase)
                + amp * ridge_rough * math.sin(x * freq * 2.3 + phase * 1.4)
            )
            ridge.append(int(y))
        ridge_layers.append(ridge)

    cloud_x = [
        math.sin(x * 0.0042 + phase_base * 0.7)
        + 0.5 * math.sin(x * 0.011 + phase_base * 1.9)
        for x in range(width)
    ]
    cloud_y = [
        math.sin(y * 0.010 + phase_base * 0.4)
        + 0.4 * math.sin(y * 0.024 + phase_base * 2.2)
        for y in range(height)
    ]

    inv_w = 1.0 / width
    inv_h = 1.0 / height
    glow_r2 = glow_r * glow_r
    sun_r2 = sun_r * sun_r

    for y in range(height):
        # 天空基础色
        t = min(1.0, y / max(1.0, sky_end))
        t = t * t * (3 - 2 * t)
        base = _mix(sky_top, sky_bottom, t)
        cy = cloud_y[y]
        row_base = y * width * 3
        # 地平线暖光
        horizon_glow = max(0.0, 1.0 - abs(y - sky_end * 0.92) / (height * 0.22))
        if horizon_glow > 0:
            base = _mix(base, accent, float(comp["fog"]) * horizon_glow)
        for x in range(width):
            r, g, b = base
            # 云
            cloud = cloud_x[x] * cy
            if cloud > cloud_threshold and y < sky_end:
                f = min(0.10, (cloud - cloud_threshold) * 0.16)
                r = int(r + (238 - r) * f)
                g = int(g + (238 - g) * f)
                b = int(b + (240 - b) * f)
            # 日 / 月与辉光
            dx = x - sx
            dy = y - sy
            d2 = dx * dx + dy * dy
            if d2 < glow_r2:
                f = 1.0 - d2 / glow_r2
                f = f * f
                r = int(r + glow[0] * f * glow_strength)
                g = int(g + glow[1] * f * glow_strength)
                b = int(b + glow[2] * f * glow_strength)
            if d2 < sun_r2:
                f = 0.9
                r = int(r + (sun_color[0] - r) * f)
                g = int(g + (sun_color[1] - g) * f)
                b = int(b + (sun_color[2] - b) * f)
                if night:
                    # 偏心阴影形成月牙
                    mx = x - (sx + sun_r * 0.45)
                    my = y - (sy - sun_r * 0.25)
                    if mx * mx + my * my < sun_r2 * 0.9:
                        r, g, b = base
            # 山峦
            if y >= ridge_layers[0][x]:
                layer = 0
                for idx in range(3, -1, -1):
                    if y >= ridge_layers[idx][x]:
                        layer = idx
                        break
                color = hills[layer]
                depth = min(1.0, (y - ridge_layers[layer][x]) / (height * 0.18))
                shade = 1.0 - 0.10 * depth
                r = int(color[0] * shade)
                g = int(color[1] * shade)
                b = int(color[2] * shade)
                # 山脊薄雾
                if y - ridge_layers[layer][x] < 3:
                    r = int(r + (base[0] - r) * 0.18)
                    g = int(g + (base[1] - g) * 0.18)
                    b = int(b + (base[2] - b) * 0.18)
            # 颗粒
            n = (x * 73856093) ^ (y * 19349663) ^ seed
            n = (n >> 13) ^ n
            grain = ((n & 0xFF) - 128) / 30.0 * float(comp["grain"])
            r += grain
            g += grain
            b += grain
            # 暗角
            vx = (x - width * 0.5) * inv_w
            vy = (y - height * 0.5) * inv_h
            vignette = 1.0 - float(comp["vignette"]) * (vx * vx + vy * vy)
            r = int(max(0, min(255, r * vignette)))
            g = int(max(0, min(255, g * vignette)))
            b = int(max(0, min(255, b * vignette)))
            idx = row_base + x * 3
            pixels[idx] = r
            pixels[idx + 1] = g
            pixels[idx + 2] = b

    def blend_px(x: int, y: int, color: tuple[int, int, int], alpha: float) -> None:
        if 0 <= x < width and 0 <= y < height:
            idx = (y * width + x) * 3
            pixels[idx] = int(pixels[idx] + (color[0] - pixels[idx]) * alpha)
            pixels[idx + 1] = int(pixels[idx + 1] + (color[1] - pixels[idx + 1]) * alpha)
            pixels[idx + 2] = int(pixels[idx + 2] + (color[2] - pixels[idx + 2]) * alpha)

    # 星空
    for _ in range(int(comp["stars"])):
        x = rng.randrange(0, width)
        y = rng.randrange(0, max(1, int(sky_end * 0.75)))
        brightness = rng.uniform(0.35, 0.95)
        color = tuple(int(c * brightness) for c in stars_color)
        blend_px(x, y, color, 0.8)
        if rng.random() < 0.25:
            blend_px(x + 1, y, color, 0.25)
            blend_px(x, y + 1, color, 0.25)

    if int(comp["rain"]) > 0:
        for _ in range(int(comp["rain"])):
            x = rng.randrange(-40, width)
            y = rng.randrange(0, int(height * 0.8))
            length = rng.randrange(10, 36)
            for step in range(length):
                blend_px(x + step // 3, y + step, (210, 220, 235), 0.055)
    elif int(comp["snow"]) > 0:
        for _ in range(int(comp["snow"])):
            x = rng.randrange(0, width)
            y = rng.randrange(0, int(height * 0.85))
            radius = 1 if rng.random() < 0.8 else 2
            for oy in range(-radius, radius + 1):
                for ox in range(-radius, radius + 1):
                    blend_px(x + ox, y + oy, (245, 248, 252), 0.22)

    write_png(path, width, height, bytes(pixels))


class ImageService:
    def __init__(self, ctx: AppContext):
        self.ctx = ctx

    # ------------------------------------------------------------------
    def existing(self, day: str) -> Path | None:
        for ext in IMAGE_EXTS:
            path = self.ctx.config.covers_dir / f"{day}{ext}"
            if path.exists() and path.stat().st_size > 1024:
                return path
        return None

    def _rel(self, path: Path) -> str:
        try:
            return path.relative_to(self.ctx.config.journal_dir).as_posix()
        except Exception:
            return path.name

    def _save_image(self, day: str, data: bytes) -> tuple[Path | None, str]:
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            ext = ".png"
        elif data[:3] == b"\xff\xd8\xff":
            ext = ".jpg"
        elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            ext = ".webp"
        else:
            return None, "返回内容不是有效图片"
        if len(data) < 8192:
            return None, "图片过小"
        path = self.ctx.config.covers_dir / f"{day}{ext}"
        for other in IMAGE_EXTS:
            old = self.ctx.config.covers_dir / f"{day}{other}"
            if old != path and old.exists():
                try:
                    old.unlink()
                except OSError:
                    pass
        atomic_write_bytes(path, data)
        return path, ""

    def generate(
        self,
        day: str,
        prompt: str,
        *,
        stats: dict | None = None,
        force: bool = False,
    ) -> dict:
        stats = stats or {}
        existing = self.existing(day)
        if existing and not force:
            return {
                "path": str(existing),
                "rel": self._rel(existing),
                "provider": "cached",
                "error": "",
            }
        provider = self.ctx.config.image_ready()
        error = ""
        if provider == "agent":
            try:
                spec = CreativeAgent(self.ctx.config).art_spec(stats)
            except Exception as exc:
                spec = None
                error = str(exc)
            if spec:
                width = int(self.ctx.config.get("image.width", 1024) or 1024)
                height = int(self.ctx.config.get("image.height", 1280) or 1280)
                path = self.ctx.config.covers_dir / f"{day}.png"
                for other in IMAGE_EXTS:
                    old = self.ctx.config.covers_dir / f"{day}{other}"
                    if old != path and old.exists():
                        try:
                            old.unlink()
                        except OSError:
                            pass
                try:
                    render_procedural_cover(
                        path,
                        seed_text=day,
                        mood_score=int((stats.get("mood") or {}).get("score") or 3),
                        night=bool(stats.get("night_owl")),
                        width=width,
                        height=height,
                        spec=spec,
                    )
                    return {
                        "path": str(path),
                        "rel": self._rel(path),
                        "provider": "agent",
                        "error": error,
                    }
                except Exception as exc:
                    error = str(exc)
            else:
                error = error or "创作代理没有返回画面谱"
        elif provider == "pollinations":
            try:
                data, err = self._pollinations(prompt, day)
            except Exception as exc:
                data, err = None, str(exc)
            if data:
                try:
                    path, save_err = self._save_image(day, data)
                except Exception as exc:
                    path, save_err = None, str(exc)
                if path:
                    return {
                        "path": str(path),
                        "rel": self._rel(path),
                        "provider": "pollinations",
                        "error": "",
                    }
                error = save_err
            else:
                error = err or "Pollinations 生成失败"
        elif provider == "openai":
            try:
                data, err = self._openai(prompt)
            except Exception as exc:
                data, err = None, str(exc)
            if data:
                try:
                    path, save_err = self._save_image(day, data)
                except Exception as exc:
                    path, save_err = None, str(exc)
                if path:
                    return {
                        "path": str(path),
                        "rel": self._rel(path),
                        "provider": "openai",
                        "error": "",
                    }
                error = save_err
            else:
                error = err or "OpenAI Images 生成失败"

        # 程序化兜底（始终可用）
        mood = int((stats.get("mood") or {}).get("score") or 3)
        night = bool(stats.get("night_owl"))
        weather = stats.get("weather_summary") or ""
        code = 0
        try:
            weather_data = (stats.get("weather") or {}).get("payload") or {}
            code = int(((weather_data.get("current") or {}).get("code")) or 0)
            is_day = (weather_data.get("current") or {}).get("is_day")
            if is_day is False:
                night = True
        except Exception:
            pass
        rain = code in RAIN_CODES or "雨" in weather
        snow = code in SNOW_CODES or "雪" in weather
        if not night:
            import datetime

            hour = datetime.datetime.now().hour
            night = hour >= 19 or hour < 6
        width = int(self.ctx.config.get("image.width", 1024) or 1024)
        height = int(self.ctx.config.get("image.height", 1280) or 1280)
        path = self.ctx.config.covers_dir / f"{day}.png"
        for other in IMAGE_EXTS:
            old = self.ctx.config.covers_dir / f"{day}{other}"
            if old != path and old.exists():
                try:
                    old.unlink()
                except OSError:
                    pass
        try:
            render_procedural_cover(
                path,
                seed_text=day,
                mood_score=mood,
                night=night,
                rain=rain,
                snow=snow,
                width=width,
                height=height,
            )
            return {
                "path": str(path),
                "rel": self._rel(path),
                "provider": "procedural",
                "error": error,
            }
        except Exception as exc:
            logger.error("程序化封面生成失败: %s", exc)
            return {"path": "", "rel": "", "provider": "procedural", "error": str(exc)}

    # ------------------------------------------------------------------
    def _pollinations(self, prompt: str, day: str) -> tuple[bytes | None, str]:
        base = str(
            self.ctx.config.get("image.base_url", "https://image.pollinations.ai") or ""
        ).strip().rstrip("/") or "https://image.pollinations.ai"
        encoded = urllib.parse.quote(prompt[:1500], safe="")
        if base.endswith("/prompt"):
            url = f"{base}/{encoded}"
        else:
            url = f"{base}/prompt/{encoded}"
        params = {
            "width": int(self.ctx.config.get("image.width", 1024) or 1024),
            "height": int(self.ctx.config.get("image.height", 1280) or 1280),
            "model": str(self.ctx.config.get("image.model", "flux") or "flux"),
            "nologo": "true",
            "enhance": "false",
            "seed": stable_seed(day, "pollinations") % 1000000,
        }
        url += "?" + urllib.parse.urlencode(params)
        timeout = float(self.ctx.config.get("image.timeout", 180) or 180)
        data, error = download_bytes(url, timeout=timeout)
        if data:
            return data, ""
        return None, error or "下载失败"

    def _openai(self, prompt: str) -> tuple[bytes | None, str]:
        base = str(self.ctx.config.get("image.base_url", "")).strip().rstrip("/")
        if not base or "pollinations.ai" in base:
            base = "https://api.openai.com/v1"
        url = base if base.endswith("/images/generations") else base + "/images/generations"
        key = str(self.ctx.config.get("image.api_key", "")).strip()
        if not key:
            return None, "未配置生图 Key"
        width = int(self.ctx.config.get("image.width", 1024) or 1024)
        height = int(self.ctx.config.get("image.height", 1280) or 1280)
        if height > width * 1.2:
            size = "1024x1536"
        elif width > height * 1.2:
            size = "1536x1024"
        else:
            size = "1024x1024"
        model = str(self.ctx.config.get("image.model", "") or "").strip()
        # 默认模型名是给 Pollinations 用的，切到官方 OpenAI 生图时换成有效模型
        if not model or (
            "api.openai.com" in base and model.lower() in {"flux", "turbo", "kontext"}
        ):
            model = "gpt-image-1"
        payload = {
            "model": model,
            "prompt": prompt[:3000],
            "n": 1,
            "size": size,
        }
        data, status, error = http_post_json(
            url,
            payload,
            headers={"Authorization": f"Bearer {key}"},
            timeout=float(self.ctx.config.get("image.timeout", 180) or 180),
        )
        if not data or status >= 400:
            return None, f"HTTP {status} {error}"[:200]
        try:
            item = data["data"][0]
            if item.get("b64_json"):
                return base64.b64decode(item["b64_json"]), ""
            if item.get("url"):
                image, err = download_bytes(item["url"], timeout=120)
                return image, err
        except Exception as exc:
            return None, f"响应解析失败: {exc}"
        return None, "响应中没有图片"
