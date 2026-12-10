"""应用分类、友好名称与隐私判定。"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

CATEGORIES = ["工作", "学习", "娱乐", "社交", "摸鱼", "系统", "私密", "其他"]

CATEGORY_COLORS = {
    "工作": "#5b7fa6",
    "学习": "#7d9b76",
    "娱乐": "#c98b5a",
    "社交": "#b0728a",
    "摸鱼": "#d0a54d",
    "系统": "#8d8a84",
    "私密": "#6f6a86",
    "其他": "#9a958c",
}

# 进程名（不含 .exe，小写）→ 中文名
APP_NAMES = {
    "code": "VS Code",
    "cursor": "Cursor",
    "devenv": "Visual Studio",
    "pycharm64": "PyCharm",
    "idea64": "IntelliJ IDEA",
    "webstorm64": "WebStorm",
    "goland64": "GoLand",
    "sublime_text": "Sublime Text",
    "notepad++": "Notepad++",
    "notepad": "记事本",
    "windowsterminal": "Windows Terminal",
    "wt": "Windows Terminal",
    "conhost": "终端",
    "cmd": "命令提示符",
    "powershell": "PowerShell",
    "pwsh": "PowerShell",
    "bash": "终端",
    "mintty": "终端",
    "wechat": "微信",
    "weixin": "微信",
    "wechatappex": "微信",
    "qq": "QQ",
    "tim": "TIM",
    "dingtalk": "钉钉",
    "feishu": "飞书",
    "lark": "飞书",
    "telegram": "Telegram",
    "discord": "Discord",
    "slack": "Slack",
    "teams": "Teams",
    "zoom": "Zoom",
    "ms-teams": "Teams",
    "chrome": "Chrome",
    "msedge": "Edge",
    "firefox": "Firefox",
    "brave": "Brave",
    "opera": "Opera",
    "vivaldi": "Vivaldi",
    "explorer": "文件资源管理器",
    "taskmgr": "任务管理器",
    "control": "设置",
    "systemsettings": "设置",
    "applicationframehost": "系统应用",
    "searchapp": "搜索",
    "shellexperiencehost": "系统界面",
    "startmenuexperiencehost": "开始菜单",
    "winword": "Word",
    "excel": "Excel",
    "powerpnt": "PowerPoint",
    "wps": "WPS",
    "et": "WPS 表格",
    "wpp": "WPS 演示",
    "acrobat": "Acrobat",
    "acrord32": "Acrobat Reader",
    "foxitreader": "福昕阅读器",
    "sumatrapdf": "SumatraPDF",
    "obsidian": "Obsidian",
    "notion": "Notion",
    "typora": "Typora",
    "cloudmusic": "网易云音乐",
    "qqmusic": "QQ音乐",
    "kugou": "酷狗音乐",
    "kwmusic": "酷我音乐",
    "spotify": "Spotify",
    "foobar2000": "foobar2000",
    "musicbee": "MusicBee",
    "aimp": "AIMP",
    "itunes": "iTunes",
    "music.ui": "媒体播放器",
    "wmplayer": "Windows Media Player",
    "potplayermini64": "PotPlayer",
    "potplayermini": "PotPlayer",
    "mpc-hc64": "MPC-HC",
    "vlc": "VLC",
    "steam": "Steam",
    "wegame": "WeGame",
    "epicgameslauncher": "Epic",
    "battle.net": "战网",
    "thunder": "迅雷",
    "baidunetdisk": "百度网盘",
    "aliyundrive": "阿里云盘",
    "photoshop": "Photoshop",
    "illustrator": "Illustrator",
    "figma": "Figma",
    "blender": "Blender",
    "xmind": "XMind",
    "mindmaster": "亿图脑图",
    "snipaste": "Snipaste",
    "sharex": "ShareX",
    "listary": "Listary",
    "everything": "Everything",
}

BROWSERS = {"chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "chromium", "iexplore"}

MUSIC_APPS = {
    "cloudmusic": "网易云音乐",
    "qqmusic": "QQ音乐",
    "kugou": "酷狗音乐",
    "kwmusic": "酷我音乐",
    "spotify": "Spotify",
    "foobar2000": "foobar2000",
    "musicbee": "MusicBee",
    "aimp": "AIMP",
    "itunes": "iTunes",
    "music.ui": "媒体播放器",
    "wmplayer": "Windows Media Player",
    "potplayermini64": "PotPlayer",
    "potplayermini": "PotPlayer",
    "mpc-hc64": "MPC-HC",
    "vlc": "VLC",
}

# 进程名 → 类别
APP_CATEGORIES = {
    "工作": [
        "code",
        "cursor",
        "devenv",
        "pycharm64",
        "idea64",
        "webstorm64",
        "goland64",
        "sublime_text",
        "notepad++",
        "windowsterminal",
        "wt",
        "cmd",
        "powershell",
        "pwsh",
        "bash",
        "mintty",
        "winword",
        "excel",
        "powerpnt",
        "wps",
        "et",
        "wpp",
        "notion",
        "obsidian",
        "typora",
        "xmind",
        "mindmaster",
        "figma",
        "photoshop",
        "illustrator",
        "acrobat",
        "acrord32",
        "foxitreader",
        "sumatrapdf",
        "thunder",
        "baidunetdisk",
        "aliyundrive",
        "everything",
        "listary",
        "snipaste",
        "sharex",
    ],
    "社交": [
        "wechat",
        "weixin",
        "wechatappex",
        "qq",
        "tim",
        "dingtalk",
        "feishu",
        "lark",
        "telegram",
        "discord",
        "slack",
        "teams",
        "zoom",
        "ms-teams",
    ],
    "娱乐": [
        "steam",
        "wegame",
        "epicgameslauncher",
        "battle.net",
        "potplayermini64",
        "potplayermini",
        "mpc-hc64",
        "vlc",
        "wmplayer",
        "cloudmusic",
        "qqmusic",
        "kugou",
        "kwmusic",
        "spotify",
        "foobar2000",
        "musicbee",
        "aimp",
        "itunes",
        "music.ui",
        "blender",
    ],
    "系统": [
        "explorer",
        "taskmgr",
        "control",
        "systemsettings",
        "applicationframehost",
        "searchapp",
        "shellexperiencehost",
        "startmenuexperiencehost",
    ],
}

# 浏览器标题关键词（小写子串）。顺序即优先级。
TITLE_RULES: list[tuple[str, str, list[str]]] = [
    (
        "工作",
        "工作",
        [
            "github",
            "gitlab",
            "stack overflow",
            "stackoverflow",
            "jira",
            "confluence",
            "notion",
            "figma",
            "gmail",
            "outlook",
            "飞书",
            "钉钉",
            "后台",
            "控制台",
            "dashboard",
            "api",
            "文档",
            "docs",
            "localhost",
            "127.0.0.1",
            "pull request",
            "merge request",
            "issues",
            "代码",
            "coding",
        ],
    ),
    (
        "学习",
        "学习",
        [
            "coursera",
            "udemy",
            "leetcode",
            "力扣",
            "刷题",
            "教程",
            "课程",
            "公开课",
            "论文",
            "arxiv",
            "知网",
            "researchgate",
            "wikipedia",
            "维基百科",
            "mdn",
            "w3school",
            "菜鸟教程",
            "学习",
            "单词",
            "词典",
            "考试",
        ],
    ),
    (
        "娱乐",
        "娱乐",
        [
            "bilibili",
            "哔哩哔哩",
            "youtube",
            "netflix",
            "爱奇艺",
            "优酷",
            "腾讯视频",
            "芒果tv",
            "电影",
            "动漫",
            "直播",
            "twitch",
            "music.163.com",
            "youtube music",
            "spotify",
            "网易云音乐",
            "qq音乐",
            "游戏",
        ],
    ),
    (
        "摸鱼",
        "摸鱼",
        [
            "微博",
            "weibo",
            "知乎",
            "zhihu",
            "小红书",
            "xiaohongshu",
            "抖音",
            "douyin",
            "tiktok",
            "贴吧",
            "虎扑",
            "淘宝",
            "taobao",
            "京东",
            "jd.com",
            "拼多多",
            "闲鱼",
            "购物",
            "八卦",
            "热搜",
        ],
    ),
    (
        "社交",
        "社交",
        [
            "twitter",
            "x.com",
            "facebook",
            "instagram",
            "reddit",
            "discord",
            "telegram",
            "whatsapp",
            "微信",
            "朋友圈",
        ],
    ),
]


@dataclass
class Classification:
    app: str
    category: str
    private: bool = False
    blocked: bool = False


def _stem(app: str, exe: str) -> str:
    raw = (exe or app or "").strip()
    name = os.path.basename(raw.replace("\\", "/"))
    if name.lower().endswith(".exe"):
        name = name[:-4]
    return name.strip().lower()


def friendly_name(app: str, exe: str) -> str:
    stem = _stem(app, exe)
    return APP_NAMES.get(stem) or (app or stem or "未知应用")


def is_browser(app: str, exe: str) -> bool:
    return _stem(app, exe) in BROWSERS


def _title_category(title: str) -> str | None:
    low = (title or "").lower()
    if not low:
        return None
    for _label, category, keywords in TITLE_RULES:
        if any(str(keyword).lower() in low for keyword in keywords):
            return category
    return None


def _app_category(stem: str) -> str | None:
    for category, names in APP_CATEGORIES.items():
        if stem in names:
            return category
    return None


def _matches(rule_match: str, haystack: str) -> bool:
    try:
        import re

        return re.search(rule_match, haystack, re.I) is not None
    except Exception:
        return rule_match.lower() in haystack.lower()


def privacy_decision(
    app: str, exe: str, title: str, config: Any
) -> str | None:
    """返回 'block'（完全不记录）、'private'（仅记时长）或 None。"""
    stem = _stem(app, exe)
    def _norm_apps(values) -> list[str]:
        result = []
        for value in values or []:
            raw = str(value).strip().replace("\\", "/")
            if not raw:
                continue
            name = os.path.basename(raw).lower()
            result.append(name.removesuffix(".exe"))
        return result

    blocked_apps = _norm_apps(config.get("collect.blocked_apps", []))
    private_apps = _norm_apps(config.get("collect.private_apps", []))
    if stem in blocked_apps:
        return "block"
    title_low = (title or "").lower()
    for keyword in config.get("collect.blocked_title_keywords", []) or []:
        keyword = str(keyword).strip().lower()
        if keyword and keyword in title_low:
            return "block"
    if stem in private_apps:
        return "private"
    return None


def classify(app: str, exe: str, title: str, config: Any) -> Classification:
    stem = _stem(app, exe)
    decision = privacy_decision(app, exe, title, config)
    if decision == "block":
        return Classification(app="", category="", blocked=True)
    if decision == "private":
        return Classification(app="私密应用", category="私密", private=True)

    display = friendly_name(app, exe)
    # 用户自定义规则优先
    for rule in config.get("categories.rules", []) or []:
        try:
            match = str(rule.get("match", ""))
            category = str(rule.get("category", "")).strip()
            if match and category and _matches(match, f"{stem} {app} {title}"):
                return Classification(app=display, category=category)
        except Exception:
            continue

    if is_browser(stem, exe):
        category = _title_category(title) or "其他"
        return Classification(app=display, category=category)

    category = _app_category(stem)
    if category:
        return Classification(app=display, category=category)

    title_cat = _title_category(title)
    if title_cat:
        return Classification(app=display, category=title_cat)
    return Classification(app=display, category="其他")


def music_app_name(app: str, exe: str) -> str:
    stem = _stem(app, exe)
    return MUSIC_APPS.get(stem) or friendly_name(app, exe)


def is_music_app(app: str, exe: str) -> bool:
    return _stem(app, exe) in MUSIC_APPS
