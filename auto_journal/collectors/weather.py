"""天气服务：Open-Meteo（免 Key）。"""
from __future__ import annotations

import time
import urllib.parse

from ..utils import get_logger, http_get_json, safe_float, safe_int, today_str, now_ts

logger = get_logger("weather")

WEATHER_CODES: dict[int, tuple[str, str]] = {
    0: ("☀️", "晴朗"),
    1: ("🌤️", "大部晴朗"),
    2: ("⛅", "多云"),
    3: ("☁️", "阴天"),
    45: ("🌫️", "有雾"),
    48: ("🌫️", "雾凇"),
    51: ("🌦️", "毛毛雨"),
    53: ("🌦️", "小雨"),
    55: ("🌧️", "细雨"),
    56: ("🌧️", "冻毛毛雨"),
    57: ("🌧️", "冻雨"),
    61: ("🌧️", "小雨"),
    63: ("🌧️", "中雨"),
    65: ("🌧️", "大雨"),
    66: ("🌧️", "冻雨"),
    67: ("🌧️", "强冻雨"),
    71: ("🌨️", "小雪"),
    73: ("🌨️", "中雪"),
    75: ("❄️", "大雪"),
    77: ("❄️", "米雪"),
    80: ("🌦️", "阵雨"),
    81: ("🌧️", "强阵雨"),
    82: ("⛈️", "暴雨"),
    85: ("🌨️", "阵雪"),
    86: ("❄️", "强阵雪"),
    95: ("⛈️", "雷阵雨"),
    96: ("⛈️", "雷雨冰雹"),
    99: ("⛈️", "强雷雨冰雹"),
}


def describe(code: int) -> tuple[str, str]:
    return WEATHER_CODES.get(int(code or 0), ("🌡️", "天气未知"))


class WeatherService:
    def __init__(self, ctx):
        self.ctx = ctx

    def ensure(self, day: str | None = None, force: bool = False) -> dict | None:
        day = day or today_str()
        existing = self.ctx.db.get_weather(day)
        if existing and not force:
            age = now_ts() - int(existing.get("fetched_ts") or 0)
            if age < 6 * 3600:
                return existing
        fetched = self.fetch(day)
        return fetched or existing

    def fetch(self, day: str | None = None) -> dict | None:
        day = day or today_str()
        lat = safe_float(self.ctx.config.get("user.lat", 39.9042), 39.9042)
        lon = safe_float(self.ctx.config.get("user.lon", 116.4074), 116.4074)
        params = {
            "latitude": lat,
            "longitude": lon,
            "current": "temperature_2m,relative_humidity_2m,apparent_temperature,is_day,precipitation,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset,precipitation_probability_max,uv_index_max",
            "timezone": "auto",
            "forecast_days": 1,
            "temperature_unit": "celsius",
            "wind_speed_unit": "ms",
        }
        url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(params)
        try:
            data, status = http_get_json(url, timeout=15)
        except Exception as exc:
            logger.warning("天气请求失败: %s", exc)
            return None
        if not isinstance(data, dict):
            logger.warning("天气获取失败（HTTP %s）", status)
            return None
        try:
            current = data.get("current", {}) or {}
            daily = data.get("daily", {}) or {}
            if not isinstance(current, dict) or current.get("weather_code") is None:
                logger.warning("天气响应缺少 current.weather_code，忽略本次结果")
                return None
            code = safe_int(current.get("weather_code", 0), 0)
            emoji, text = describe(code)
            raw_max = (daily.get("temperature_2m_max") or [None])[0]
            raw_min = (daily.get("temperature_2m_min") or [None])[0]
            # 0℃ 是合法温度，不能因为 falsy 就当成缺测
            temp_max = None if raw_max is None else safe_float(raw_max, 0)
            temp_min = None if raw_min is None else safe_float(raw_min, 0)
            pop = safe_int((daily.get("precipitation_probability_max") or [0])[0], 0)
            pieces = [f"{emoji} {text}"]
            if temp_min is not None and temp_max is not None:
                pieces.append(f"{round(temp_min)}~{round(temp_max)}℃")
            if pop >= 60:
                pieces.append(f"降雨 {pop}%")
            summary = " · ".join(pieces)
            payload = {
                "city": self.ctx.config.get("user.city", ""),
                "current": {
                    "temperature": safe_float(current.get("temperature_2m"), 0),
                    "apparent": safe_float(current.get("apparent_temperature"), 0),
                    "humidity": safe_int(current.get("relative_humidity_2m"), 0),
                    "precipitation": safe_float(current.get("precipitation"), 0),
                    "wind_speed": safe_float(current.get("wind_speed_10m"), 0),
                    "is_day": bool(safe_int(current.get("is_day"), 1)),
                    "code": code,
                },
                "daily": {
                    "temp_max": temp_max,
                    "temp_min": temp_min,
                    "precipitation_probability": pop,
                    "sunrise": (daily.get("sunrise") or [""])[0],
                    "sunset": (daily.get("sunset") or [""])[0],
                    "uv_index": safe_float((daily.get("uv_index_max") or [0])[0], 0),
                },
                "summary": summary,
                "fetched_at": int(time.time()),
            }
            self.ctx.db.set_weather(day, payload, summary, temp_max, temp_min, code)
            self.ctx.runtime.status.set(
                "weather", "running", summary=summary, code=code
            )
            return self.ctx.db.get_weather(day)
        except Exception as exc:
            logger.warning("解析天气数据失败: %s", exc)
            return None
