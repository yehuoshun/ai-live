#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""回复规则与文本工具（B 线）：常量表、黑名单、归一化与截断。

纯数据 + 纯函数，从 reply_engine.py 按职责拆出；导入本模块无副作用。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Sequence

MAX_REPLY_LEN = 60
DEFAULT_MIN_INTERVAL = 3.0
DEFAULT_DEDUPE_WINDOW = 60.0
DEFAULT_USER_COOLDOWN = 5.0
DEFAULT_CONFIG_DIR = Path(r"D:\DeepseekWork\config")
DEFAULT_GUEST_NAME = "观众"

# 命中即不回（广告 / 引流 / 违规）；大小写不敏感
BLACKLIST_WORDS: tuple[str, ...] = (
    "加群", "私聊", "私我", "领福利", "免费领", "扫码", "优惠码", "代充",
    "刷单", "月入", "兼职", "外挂", "开挂", "赌博", "博彩", "裸聊",
    "加v", "加qq", "加微信", "v我", "带赚",
)

# (关键词组, 候选回复)；按书写顺序匹配，越具体的越靠前
KEYWORD_RULES: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (
        ("你好", "您好", "hi", "hello", "嗨", "哈喽", "在吗", "晚上好", "早上好", "下午好"),
        (
            "你好呀{name}，欢迎来直播间～",
            "嗨{name}，我在的，今天想聊点什么？",
            "欢迎欢迎，{name}随便聊，我听着呢",
        ),
    ),
    (
        ("666", "牛", "厉害", "好强", "太强", "棒", "赞", "爱了", "好看", "好听"),
        (
            "谢谢{name}！被夸到了，我嘴角压不住了",
            "哈哈{name}过奖，我再努力营业一下",
            "{name}这句夸得我 CPU 都暖了",
        ),
    ),
    (
        ("歌", "bgm", "音乐", "曲子", "唱"),
        (
            "{name}问的是 BGM 吧？这首我也挺喜欢的",
            "歌名我回头确认一下再告诉你{name}",
            "{name}耳朵真尖，这段是我特意挑的",
        ),
    ),
    (
        ("你是谁", "叫什么", "名字", "怎么称呼", "真人", "机器人", "是ai", "是 AI"),
        (
            "我是这间直播间的 AI 分身，{name}可以随便叫我",
            "一个会接弹幕的 AI 主播，{name}多指教",
            "{name}好，我是皮套后面那个 AI，负责陪聊",
        ),
    ),
    (
        ("下播", "再见", "拜拜", "晚安", "走了", "下次见"),
        (
            "{name}慢走～下次开播记得回来",
            "晚安{name}，路上小心",
            "拜拜{name}，我在这儿等你",
        ),
    ),
    (
        ("关注", "点赞", "三连", "投喂"),
        (
            "谢谢{name}，关注了我下次开播你就能收到提醒",
            "{name}这一手太够意思了",
            "收到{name}的支持，我记小本本上了",
        ),
    ),
    (
        ("上班", "工作", "加班", "下班", "打工人"),
        (
            "{name}也别太拼，累了就来直播间坐会儿",
            "打工人共鸣了，{name}今天辛苦了",
            "{name}先喝口水，工作的事明天再说",
        ),
    ),
    (
        ("游戏", "上分", "开黑", "玩什么"),
        (
            "{name}想看我打游戏？我手可能有点抖",
            "游戏我菜，但{name}可以教我",
            "{name}说的这游戏我记下了，回头研究研究",
        ),
    ),
    (
        ("吃", "饿", "外卖", "晚饭", "午饭", "宵夜"),
        (
            "{name}一说我也饿了，可惜我吃不了",
            "{name}记得吃点好的，别老对付",
            "宵夜警告，{name}你这是在馋我",
        ),
    ),
)

FALLBACK_TEMPLATES: tuple[str, ...] = (
    "收到～{name}说的这个我记下了",
    "嗯嗯，{name}这话有道理",
    "哈哈，{name}真会聊",
    "{name}说得对，我也是这么想的",
    "这个话题有意思，{name}再多说两句？",
    "我在听呢，{name}继续～",
    "{name}这条我看到了，先给你点个赞",
)

_TRAILING_QUOTES = ('"', "'", "“", "”", "「", "」")


def normalize_text(text: str) -> str:
    """压掉换行 / 多空格，去掉首尾空白。"""
    return re.sub(r"\s+", " ", (text or "")).strip()


def truncate_reply(text: str, limit: int = MAX_REPLY_LEN) -> str:
    """按字符数截断（超长加省略号），保证不超过 limit。"""
    text = normalize_text(text)
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)].rstrip() + "…"


def contains_blacklist(text: str, words: Sequence[str] = BLACKLIST_WORDS) -> str | None:
    """返回命中的黑名单词；没命中返回 None。"""
    low = (text or "").lower()
    for word in words:
        if word.lower() in low:
            return word
    return None
