#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""回复生成引擎（B 线）。

默认走规则版：关键词命中表 + 兜底模板（随机化，避免同一规则连续用同一句话）。
若环境变量或 config/ 下能找到 LLM key，则自动启用 LLM 回复；任何调用失败都会
静默降级回规则版，绝不因为 LLM 挂掉而漏回。

内置约束：
  * 全局限速：默认每 3 秒最多回 1 条（min_interval）；
  * 同一用户去重：同一用户同一句话在 dedupe_window（默认 60s）内只回一次；
  * 同一用户冷却：user_cooldown（默认 5s），避免一个刷屏用户占满限速；
  * 回复长度上限 max_len（默认 60 字，超了截断加省略号）；
  * 黑名单词过滤：入站弹幕命中不回，出站回复命中整条丢弃。

按职责拆分（本文件是兼容门面，规则表与文本工具重导出自 reply_rules.py）：
  reply_rules.py    关键词表 / 兜底模板 / 黑名单 / 归一化与截断（纯数据 + 纯函数）
  reply_llm.py      可选 LLM 客户端（OpenAI 兼容 /chat/completions，失败自动降级）

导入本模块无副作用（不建日志、不读凭据、不发请求）。
"""

from __future__ import annotations

import random
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

# ---- 允许两种运行方式：python bots/danmaku_client.py 与 python -m bots.danmaku_client
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from reply_llm import LLMReplyGenerator, SYSTEM_PROMPT  # noqa: E402,F401
    from reply_rules import (  # noqa: E402,F401
        BLACKLIST_WORDS,
        DEFAULT_CONFIG_DIR,
        DEFAULT_DEDUPE_WINDOW,
        DEFAULT_GUEST_NAME,
        DEFAULT_MIN_INTERVAL,
        DEFAULT_USER_COOLDOWN,
        FALLBACK_TEMPLATES,
        KEYWORD_RULES,
        MAX_REPLY_LEN,
        contains_blacklist,
        normalize_text,
        truncate_reply,
    )
else:
    from .reply_llm import LLMReplyGenerator, SYSTEM_PROMPT  # noqa: F401
    from .reply_rules import (  # noqa: F401
        BLACKLIST_WORDS,
        DEFAULT_CONFIG_DIR,
        DEFAULT_DEDUPE_WINDOW,
        DEFAULT_GUEST_NAME,
        DEFAULT_MIN_INTERVAL,
        DEFAULT_USER_COOLDOWN,
        FALLBACK_TEMPLATES,
        KEYWORD_RULES,
        MAX_REPLY_LEN,
        contains_blacklist,
        normalize_text,
        truncate_reply,
    )


@dataclass(frozen=True)
class ReplyDecision:
    """一次回复决策的结果。text 为 None 表示这条弹幕不回。"""

    text: str | None
    reason: str = "ok"
    source: str = "rule"  # rule / llm

    @property
    def skipped(self) -> bool:
        return self.text is None


class ReplyEngine:
    """规则版回复引擎，可选 LLM。"""

    def __init__(
        self,
        *,
        min_interval: float = DEFAULT_MIN_INTERVAL,
        max_len: int = MAX_REPLY_LEN,
        dedupe_window: float = DEFAULT_DEDUPE_WINDOW,
        user_cooldown: float = DEFAULT_USER_COOLDOWN,
        blacklist: Sequence[str] = BLACKLIST_WORDS,
        llm: Any = None,
        logger: Any = None,
        rng: random.Random | None = None,
        clock=time.monotonic,
    ) -> None:
        self.min_interval = max(0.0, float(min_interval))
        self.max_len = max(1, int(max_len))
        self.dedupe_window = max(0.0, float(dedupe_window))
        self.user_cooldown = max(0.0, float(user_cooldown))
        self.blacklist = tuple(blacklist)
        self.llm = llm
        self.log = logger
        self.rng = rng or random.Random()
        self._clock = clock
        self._last_sent_at = float("-inf")
        self._seen: dict[tuple[str, str], float] = {}
        self._user_last: dict[str, float] = {}
        self._last_by_rule: dict[str, str] = {}

    # ---- 闸门（限速 / 去重 / 冷却 / 黑名单） --------------------------------
    def gate(self, user: str, text: str, now: float | None = None) -> str | None:
        """放行返回 None，否则返回拒绝原因（给人看的中文短语）。"""
        now = self._clock() if now is None else now
        clean = normalize_text(text)
        if not clean:
            return "空弹幕"
        hit = contains_blacklist(clean, self.blacklist)
        if hit:
            return "命中黑名单词「%s」" % hit
        key = (user or "", clean.lower())
        if now - self._seen.get(key, float("-inf")) < self.dedupe_window:
            return "同一条弹幕重复（%.0fs 内去重）" % self.dedupe_window
        if now - self._user_last.get(user or "", float("-inf")) < self.user_cooldown:
            return "同一用户冷却中（%.0fs）" % self.user_cooldown
        if now - self._last_sent_at < self.min_interval:
            return "全局限速中（每 %.1fs 最多 1 条）" % self.min_interval
        return None

    # ---- 规则生成 -----------------------------------------------------------
    def rule_reply(self, text: str, name: str = DEFAULT_GUEST_NAME) -> str:
        low = (text or "").lower()
        for keywords, replies in KEYWORD_RULES:
            for keyword in keywords:
                if keyword.lower() in low:
                    return self._pick(keyword, replies).format(name=name)
        return self._pick("__fallback__", FALLBACK_TEMPLATES).format(name=name)

    def _pick(self, key: str, options: Sequence[str]) -> str:
        last = self._last_by_rule.get(key)
        pool = [item for item in options if item != last] or list(options)
        choice = self.rng.choice(pool)
        self._last_by_rule[key] = choice
        return choice

    # ---- 对外主入口 ---------------------------------------------------------
    async def generate(self, user: str, text: str) -> ReplyDecision:
        now = self._clock()
        reason = self.gate(user, text, now)
        if reason:
            return ReplyDecision(None, reason)
        name = normalize_text(user)[:8] or DEFAULT_GUEST_NAME
        reply: str | None = None
        source = "rule"
        if self.llm is not None:
            try:
                reply = await self.llm.reply(name, normalize_text(text))
                if reply:
                    source = "llm"
            except Exception as exc:  # 任何 LLM 故障都降级，不影响直播
                if self.log:
                    self.log.warning("LLM 调用失败（%s: %s），降级为规则回复", type(exc).__name__, exc)
                reply = None
        if not reply:
            reply = self.rule_reply(text, name)
            source = "rule"
        hit = contains_blacklist(reply, self.blacklist)
        if hit:
            if self.log:
                self.log.warning("生成的回复命中黑名单词「%s」，整条丢弃", hit)
            return ReplyDecision(None, "回复命中黑名单词「%s」" % hit)
        reply = truncate_reply(reply, self.max_len)
        self._last_sent_at = now
        self._seen[(user or "", normalize_text(text).lower())] = now
        self._user_last[user or ""] = now
        self._prune(now)
        return ReplyDecision(reply, "ok", source)

    def _prune(self, now: float) -> None:
        if len(self._seen) > 800:
            for key, ts in list(self._seen.items()):
                if now - ts > self.dedupe_window:
                    self._seen.pop(key, None)
        if len(self._user_last) > 800:
            for key, ts in list(self._user_last.items()):
                if now - ts > max(self.user_cooldown, self.dedupe_window):
                    self._user_last.pop(key, None)


# --------------------------------------------------------------------------
# 可选 LLM 客户端见 reply_llm.py（LLMReplyGenerator.from_env / reply / close）；
# build_engine 负责装配：能拿到 LLM key 就用 LLM，否则纯规则。
# --------------------------------------------------------------------------
def build_engine(
    *,
    min_interval: float = DEFAULT_MIN_INTERVAL,
    max_len: int = MAX_REPLY_LEN,
    use_llm: bool = True,
    logger: Any = None,
) -> ReplyEngine:
    """按配置装配引擎：能拿到 LLM key 就用 LLM，否则纯规则。"""
    llm = None
    if use_llm:
        llm = LLMReplyGenerator.from_env(logger=logger)
    return ReplyEngine(min_interval=min_interval, max_len=max_len, llm=llm, logger=logger)
