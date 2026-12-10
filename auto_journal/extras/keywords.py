"""轻量关键词提取：不依赖分词库，利用窗口标题的结构化分隔符。"""
from __future__ import annotations

import re
from collections import Counter

STOPWORDS = {
    "google",
    "chrome",
    "microsoft",
    "edge",
    "firefox",
    "brave",
    "visual",
    "studio",
    "code",
    "visual studio code",
    "新标签页",
    "新建标签页",
    "百度",
    "搜索",
    "文档",
    "文件",
    "未命名",
    "无标题",
    "记事本",
    "微信",
    "wechat",
    "qq",
    "设置",
    "开始",
    "任务管理器",
    "文件资源管理器",
    "照片",
    "图片",
    "计算器",
    "日历",
    "邮箱",
    "outlook",
    "gmail",
    "网易云音乐",
    "qq音乐",
    "哔哩哔哩",
    "bilibili",
    "youtube",
    "google 搜索",
    "and",
    "the",
    "for",
    "with",
    "from",
    "this",
    "that",
    "your",
    "http",
    "https",
    "www",
    "com",
    "html",
    "index",
    "untitled",
    "document",
    "file",
    "new tab",
    "localhost",
    "dashboard",
    "admin",
    "login",
    "home",
}

APP_SUFFIX_RE = re.compile(
    r"\s*[-–—|·]\s*(google chrome|microsoft edge|mozilla firefox|brave|opera|"
    r"visual studio code|visual studio|pycharm|intellij idea|webstorm|"
    r"notepad\+\+|notepad|sublime text|cursor|typora|obsidian|"
    r"网易云音乐|qq音乐|酷狗音乐|酷我音乐|spotify|foobar2000|"
    r"文件资源管理器|任务管理器|word|excel|powerpoint|wps)\s*$",
    re.I,
)
SPLIT_RE = re.compile(r"[-–—|·_/\\:()\[\]{}<>\"“”‘’]+")
EN_RE = re.compile(r"[A-Za-z][A-Za-z0-9+#.]{1,24}")
CN_RE = re.compile(r"[一-鿿]{2,16}")
VERSION_RE = re.compile(r"^v?\d+(\.\d+)*$")


def _clean_title(title: str) -> str:
    t = (title or "").strip()
    t = APP_SUFFIX_RE.sub("", t)
    return t


def _candidate_tokens(text: str) -> list[str]:
    tokens: list[str] = []
    title = _clean_title(text)
    if not title:
        return tokens
    for chunk in SPLIT_RE.split(title):
        chunk = chunk.strip(" \t.,，。!！?？~～")
        if not chunk:
            continue
        for cn in CN_RE.findall(chunk):
            if 2 <= len(cn) <= 12:
                tokens.append(cn)
        for en in EN_RE.findall(chunk):
            low = en.lower().strip(".")
            if len(low) < 3 or VERSION_RE.match(low):
                continue
            tokens.append(en if len(en) <= 24 else en[:24])
    return tokens


def extract_keywords(texts: list[str], top: int = 12) -> list[dict]:
    counter: Counter[str] = Counter()
    display: dict[str, str] = {}
    for text in texts or []:
        for token in _candidate_tokens(text):
            low = token.lower()
            if low in STOPWORDS or len(low) < 2:
                continue
            if low.isdigit():
                continue
            counter[low] += 1
            if low not in display or token[0].isupper():
                display[low] = token
    ranked = counter.most_common(max(1, top * 3))
    result: list[dict] = []
    for low, count in ranked:
        if count < 1:
            continue
        word = display.get(low, low)
        # 去掉被更长、同频词包含的碎片
        redundant = any(
            low != item["_low"]
            and low in item["_low"]
            and item["count"] >= count
            and len(item["_low"]) - len(low) <= 4
            for item in result
        )
        if redundant:
            continue
        result.append({"word": word, "count": count, "_low": low})
        if len(result) >= top:
            break
    return [{"word": item["word"], "count": item["count"]} for item in result]
