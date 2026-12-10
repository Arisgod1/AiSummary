"""本地环境音乐合成：文本模型写谱，标准库合成 WAV。

不依赖 numpy / ffmpeg / 音乐 API。谱面是一小组受约束的音符与和弦，
渲染器用正弦波、包络、延迟混响合成一段安静的环境音乐。
"""
from __future__ import annotations

import array
import math
import os
import random
import re
import wave
from pathlib import Path
from typing import Any

from ..context import AppContext
from ..utils import get_logger, stable_seed
from .creative import CreativeAgent

logger = get_logger("sound")

SAMPLE_RATE = 22050
NOTE_RE = re.compile(r"^([A-Ga-g])([#b]?)(-?\d)?$")
CHORD_RE = re.compile(r"^([A-Ga-g])([#b]?)(.*)$")
NOTE_BASE = {
    "C": 0,
    "C#": 1,
    "DB": 1,
    "D": 2,
    "D#": 3,
    "EB": 3,
    "E": 4,
    "F": 5,
    "F#": 6,
    "GB": 6,
    "G": 7,
    "G#": 8,
    "AB": 8,
    "A": 9,
    "A#": 10,
    "BB": 10,
    "B": 11,
}


def _pc(name: str) -> int | None:
    value = (name or "").strip().upper().replace("♯", "#").replace("♭", "b")
    return NOTE_BASE.get(value)


def note_midi(name: str, default: int = 64) -> int:
    text = (name or "").strip().replace("♯", "#").replace("♭", "b")
    match = NOTE_RE.match(text)
    if not match:
        return default
    pc = _pc(match.group(1) + match.group(2))
    if pc is None:
        return default
    octave = int(match.group(3)) if match.group(3) is not None else 4
    return max(12, min(108, 12 * (octave + 1) + pc))


def midi_freq(midi: int) -> float:
    return 440.0 * (2.0 ** ((midi - 69) / 12.0))


def chord_midis(name: str, octave: int = 3) -> list[int]:
    text = (name or "").strip().replace("♯", "#").replace("♭", "b")
    match = CHORD_RE.match(text)
    if not match:
        return [48, 52, 55]
    pc = _pc(match.group(1) + match.group(2))
    if pc is None:
        return [48, 52, 55]
    quality = match.group(3).lower()
    if "dim" in quality or "°" in quality:
        intervals = [0, 3, 6]
    elif "sus2" in quality:
        intervals = [0, 2, 7]
    elif "sus4" in quality:
        intervals = [0, 5, 7]
    elif quality.startswith("m") and not quality.startswith("maj"):
        intervals = [0, 3, 7, 10] if "7" in quality else [0, 3, 7]
    else:
        intervals = [0, 4, 7, 10] if "7" in quality else [0, 4, 7]
    root = 12 * (octave + 1) + pc
    return [root + interval for interval in intervals]


def _clamp(value: Any, low: float, high: float, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def offline_sound_spec(stats: dict) -> dict:
    """没有大模型时，也能按心情合成一段确定性的环境音。"""
    mood = stats.get("mood") or {}
    score = int(mood.get("score") or 3)
    night = bool(stats.get("night_owl")) or bool(stats.get("late_night"))
    seed = stable_seed(str(stats.get("date") or stats.get("day") or ""), "sound")
    rng = random.Random(seed)
    presets = {
        1: (48, "minor", ["Am", "F", "Dm", "E"], ["A4", "C5", "E5", "D5"], 0.25),
        2: (54, "minor", ["Dm", "Bb", "F", "C"], ["D5", "F5", "A5", "G5"], 0.35),
        3: (60, "major", ["C", "G", "Am", "F"], ["E5", "G5", "C5", "D5"], 0.5),
        4: (64, "major", ["F", "C", "G", "Am"], ["A5", "G5", "E5", "C5"], 0.62),
        5: (70, "major", ["C", "G", "F", "G"], ["G5", "E5", "C5", "D5"], 0.75),
    }
    bpm, scale, chords, pool, brightness = presets.get(score, presets[3])
    if night:
        bpm = max(42, bpm - 8)
        brightness = max(0.2, brightness - 0.18)
    melody = []
    for index in range(10):
        note = pool[index % len(pool)]
        if rng.random() < 0.45:
            note = pool[(index + 1) % len(pool)]
        melody.append({"note": note, "beats": rng.choice([1.0, 1.5, 2.0, 3.0])})
    return {
        "title": "今天的背景音",
        "bpm": bpm,
        "key": "C",
        "scale": scale,
        "duration": 26,
        "chords": chords,
        "melody": melody,
        "texture": 0.45 if not night else 0.65,
        "percussion": 0.0 if night else 0.10,
        "brightness": brightness,
    }


def normalize_sound_spec(spec: dict | None, stats: dict) -> dict:
    base = offline_sound_spec(stats)
    if not isinstance(spec, dict):
        return base
    result = dict(base)
    result["title"] = str(spec.get("title") or base["title"])[:24]
    result["bpm"] = _clamp(spec.get("bpm"), 40, 90, base["bpm"])
    result["duration"] = _clamp(spec.get("duration"), 18, 40, base["duration"])
    key = str(spec.get("key") or base["key"]).strip().upper().replace("♯", "#")
    if _pc(key) is not None:
        result["key"] = key
    scale = str(spec.get("scale") or base["scale"]).strip().lower()
    if scale in {"major", "minor", "pentatonic", "dorian"}:
        result["scale"] = scale
    chords = [
        str(item).strip()
        for item in (spec.get("chords") or [])
        if isinstance(item, (str, int, float)) and str(item).strip()
    ][:8]
    if len(chords) >= 3:
        result["chords"] = chords
    melody: list[dict] = []
    for item in (spec.get("melody") or [])[:24]:
        if not isinstance(item, dict):
            continue
        note = str(item.get("note") or "").strip()
        if not NOTE_RE.match(note):
            continue
        melody.append(
            {
                "note": note,
                "beats": _clamp(item.get("beats"), 0.5, 4.0, 1.5),
            }
        )
    if len(melody) >= 4:
        result["melody"] = melody
    result["texture"] = _clamp(spec.get("texture"), 0.0, 1.0, base["texture"])
    result["percussion"] = _clamp(
        spec.get("percussion"), 0.0, 1.0, base["percussion"]
    )
    result["brightness"] = _clamp(
        spec.get("brightness"), 0.0, 1.0, base["brightness"]
    )
    return result


def _envelope(t: float, duration: float, attack: float, release: float) -> float:
    if t < 0 or t >= duration:
        return 0.0
    if t < attack:
        return t / max(1e-6, attack)
    if t > duration - release:
        return max(0.0, (duration - t) / max(1e-6, release))
    return 1.0


def render_soundtrack(path: Path, spec: dict) -> None:
    """把音乐谱合成成单声道 16-bit WAV。"""
    duration = max(1.0, float(spec.get("duration") or 26))
    bpm = max(30.0, float(spec.get("bpm") or 60))
    beat_sec = 60.0 / bpm
    total = int(SAMPLE_RATE * duration)
    if total <= 0:
        raise ValueError("音乐时长无效")
    buffer = array.array("f", [0.0]) * total
    brightness = _clamp(spec.get("brightness"), 0.0, 1.0, 0.5)
    texture = _clamp(spec.get("texture"), 0.0, 1.0, 0.5)
    percussion = _clamp(spec.get("percussion"), 0.0, 1.0, 0.1)

    # 和弦铺底：每个和弦 4 拍，循环铺满整段
    chords = [chord_midis(name) for name in (spec.get("chords") or ["C", "G", "Am", "F"])]
    if not chords:
        chords = [[48, 52, 55]]
    chord_beats = 4.0
    chord_sec = chord_beats * beat_sec
    index = 0
    cursor = 0.0
    while cursor < duration and index < 64:
        notes = chords[index % len(chords)]
        start = int(cursor * SAMPLE_RATE)
        end = min(total, int((cursor + chord_sec) * SAMPLE_RATE))
        for note_index, midi in enumerate(notes):
            freq = midi_freq(midi)
            detune = freq * (1.0007 + 0.0003 * note_index)
            amp = (0.045 + 0.012 * texture) / max(1, len(notes))
            phase = note_index * 1.3
            for sample in range(start, end):
                t = (sample - start) / SAMPLE_RATE
                env = _envelope(t, chord_sec, 1.1, 1.4)
                if env <= 0:
                    continue
                lfo = 0.72 + 0.28 * math.sin(2 * math.pi * 0.07 * t + phase)
                value = (
                    math.sin(2 * math.pi * freq * t)
                    + 0.35 * math.sin(2 * math.pi * detune * t + 0.7)
                )
                buffer[sample] += value * amp * env * lfo
        # 低音
        root = notes[0] - 12
        freq = midi_freq(max(24, root))
        amp = 0.055 + 0.02 * texture
        for sample in range(start, end):
            t = (sample - start) / SAMPLE_RATE
            env = _envelope(t, chord_sec, 0.8, 1.6)
            buffer[sample] += math.sin(2 * math.pi * freq * t) * amp * env
        cursor += chord_sec
        index += 1

    # 旋律：顺序播放，超出后从头循环，但不叠加
    melody = spec.get("melody") or []
    if melody:
        melody_beats = sum(float(item.get("beats") or 1.5) for item in melody)
        melody_sec = max(0.1, melody_beats * beat_sec)
        repeats = int(duration / melody_sec) + 1
        base_amp = 0.085 + 0.04 * brightness
        for repeat in range(min(repeats, 12)):
            cursor = repeat * melody_sec
            for item in melody:
                midi = note_midi(str(item.get("note") or ""), 64)
                beats = float(item.get("beats") or 1.5)
                note_dur = max(0.12, beats * beat_sec)
                start = int(cursor * SAMPLE_RATE)
                end = min(total, int((cursor + note_dur) * SAMPLE_RATE))
                if start >= total:
                    break
                freq = midi_freq(midi)
                for sample in range(start, end):
                    t = (sample - start) / SAMPLE_RATE
                    env = _envelope(t, note_dur, 0.035, min(0.55, note_dur * 0.45))
                    if env <= 0:
                        continue
                    value = (
                        math.sin(2 * math.pi * freq * t)
                        + 0.24 * math.sin(2 * math.pi * freq * 2 * t)
                        + 0.10 * math.sin(2 * math.pi * freq * 3 * t)
                    )
                    buffer[sample] += value * base_amp * env * (0.8 + 0.2 * texture)
                cursor += note_dur

    # 轻微呼吸感打击：每拍一次低通噪声
    if percussion > 0.001:
        rng = random.Random(stable_seed(str(spec.get("title") or ""), "perc"))
        beat_count = int(duration / beat_sec) + 1
        for beat in range(min(beat_count, 256)):
            start = int(beat * beat_sec * SAMPLE_RATE)
            length = min(total - start, int(0.09 * SAMPLE_RATE))
            if length <= 0:
                continue
            smoothed = 0.0
            for offset in range(length):
                noise = rng.uniform(-1.0, 1.0)
                smoothed = smoothed * 0.94 + noise * 0.06
                env = math.exp(-offset / (0.022 * SAMPLE_RATE))
                buffer[start + offset] += smoothed * env * 0.07 * percussion

    # 简单延迟混响
    wet = array.array("f", [0.0]) * total
    for delay, gain in ((0.11, 0.22), (0.23, 0.13), (0.37, 0.07)):
        offset = int(delay * SAMPLE_RATE)
        if offset >= total:
            continue
        for sample in range(offset, total):
            wet[sample] += buffer[sample - offset] * gain

    # 淡入淡出 + 归一化
    fade_in = int(0.7 * SAMPLE_RATE)
    fade_out = int(1.6 * SAMPLE_RATE)
    peak = 0.0
    for sample in range(total):
        value = buffer[sample] + wet[sample] * 0.75
        if sample < fade_in:
            value *= sample / max(1, fade_in)
        if sample > total - fade_out:
            value *= max(0.0, (total - sample) / max(1, fade_out))
        buffer[sample] = value
        peak = max(peak, abs(value))
    scale = 0.82 / peak if peak > 1e-6 else 1.0
    pcm = array.array(
        "h",
        (
            int(max(-1.0, min(1.0, buffer[sample] * scale)) * 32767)
            for sample in range(total)
        ),
    )

    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    with wave.open(str(temp), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(pcm.tobytes())
    os.replace(temp, path)


class SoundService:
    def __init__(self, ctx: AppContext):
        self.ctx = ctx
        self.folder = ctx.config.journal_dir / "audio"

    def existing(self, day: str) -> Path | None:
        path = self.folder / f"{day}.wav"
        try:
            if path.is_file() and path.stat().st_size > 2048:
                return path
        except OSError:
            pass
        return None

    def _rel(self, path: Path) -> str:
        try:
            return path.relative_to(self.ctx.config.journal_dir).as_posix()
        except Exception:
            return path.name

    def generate(
        self,
        day: str,
        stats: dict,
        *,
        force: bool = False,
    ) -> dict:
        existing = self.existing(day)
        if existing and not force:
            return {
                "path": str(existing),
                "rel": self._rel(existing),
                "provider": "cached",
                "title": "今天的背景音",
                "error": "",
            }
        spec = None
        provider = "offline"
        error = ""
        try:
            agent = CreativeAgent(self.ctx.config)
            if agent.ready():
                spec = agent.sound_spec(stats)
                if spec:
                    provider = "agent"
        except Exception as exc:
            error = str(exc)
        normalized = normalize_sound_spec(spec, stats)
        path = self.folder / f"{day}.wav"
        try:
            render_soundtrack(path, normalized)
        except Exception as exc:
            logger.warning("环境音乐合成失败: %s", exc)
            return {
                "path": "",
                "rel": "",
                "provider": provider,
                "title": normalized.get("title", ""),
                "error": str(exc),
            }
        return {
            "path": str(path),
            "rel": self._rel(path),
            "provider": provider,
            "title": str(normalized.get("title") or ""),
            "error": error,
        }
