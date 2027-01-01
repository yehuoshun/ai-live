#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""可选 LLM 回复客户端（B 线）：OpenAI 兼容 /chat/completions，最小实现。

key 来源：环境变量（AI_LIVE_LLM_KEY / DEEPSEEK_API_KEY / OPENAI_API_KEY）或
config/ 下 key 文件（llm_key.txt / llm_api_key.txt / deepseek_key.txt / openai_key.txt）。
拿不到 key 时 from_env 返回 None，引擎自动用规则版；任何调用失败都返回 None 降级，
绝不因 LLM 故障影响直播。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

# ---- 允许两种运行方式：python bots/xxx.py 与 python -m bots.xxx
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from reply_rules import DEFAULT_CONFIG_DIR, normalize_text  # noqa: E402
else:
    from .reply_rules import DEFAULT_CONFIG_DIR, normalize_text  # noqa: F401

SYSTEM_PROMPT = (
    "你在 B 站直播间扮演一位亲切、简短、有梗的虚拟主播。"
    "请只输出一句中文回复，不超过 40 个字；不要加引号、不要解释、不要换行。"
)

_KEY_ENV_NAMES = ("AI_LIVE_LLM_KEY", "DEEPSEEK_API_KEY", "OPENAI_API_KEY")
_KEY_FILE_NAMES = ("llm_key.txt", "llm_api_key.txt", "deepseek_key.txt", "openai_key.txt")

_TRAILING_QUOTES = ('"', "'", "“", "”", "「", "」")


def _extract_key(raw: str) -> str:
    """从 key 文件里取出真正的 key：支持纯 key / key=xxx / api_key: xxx。"""
    for line in (raw or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            line = line.split("=", 1)[1].strip()
        elif ":" in line:
            line = line.split(":", 1)[1].strip()
        line = line.strip().strip('"').strip("'")
        if line:
            return line
    return ""


class LLMReplyGenerator:
    """最小可用的 OpenAI 兼容客户端。失败一律返回 None，由引擎降级规则版。"""

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://api.deepseek.com/v1",
        model: str = "deepseek-chat",
        timeout: float = 8.0,
        logger: Any = None,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = float(timeout)
        self.log = logger
        self._session: Any = None

    @classmethod
    def from_env(
        cls,
        *,
        config_dir: Path | None = None,
        logger: Any = None,
    ) -> "LLMReplyGenerator | None":
        for env_name in _KEY_ENV_NAMES:
            value = (os.environ.get(env_name) or "").strip()
            if value:
                if logger:
                    logger.info("检测到环境变量 %s，启用 LLM 回复", env_name)
                return cls(value, logger=logger)
        directory = Path(config_dir) if config_dir else Path(
            os.environ.get("AI_LIVE_CONFIG_DIR") or DEFAULT_CONFIG_DIR
        )
        for file_name in _KEY_FILE_NAMES:
            path = directory / file_name
            try:
                if not path.is_file():
                    continue
                key = _extract_key(path.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            if key:
                if logger:
                    logger.info("已读取 config/%s（%d 字节），启用 LLM 回复", file_name, len(key))
                return cls(key, logger=logger)
        if logger:
            logger.info("未找到 LLM key（环境变量 / config 均无），使用规则回复")
        return None

    async def reply(self, user: str, text: str) -> str | None:
        import aiohttp  # 延迟导入：没有 aiohttp 也能用规则版

        if self._session is None:
            self._session = aiohttp.ClientSession()
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": "观众【%s】说：%s" % (user, text)},
            ],
            "temperature": 0.9,
            "max_tokens": 80,
        }
        headers = {"Authorization": "Bearer " + self.api_key, "Content-Type": "application/json"}
        try:
            async with self._session.post(
                self.base_url + "/chat/completions",
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=self.timeout),
            ) as resp:
                if resp.status != 200:
                    if self.log:
                        self.log.warning("LLM 接口返回 HTTP %s，降级规则回复", resp.status)
                    return None
                data = await resp.json(content_type=None)
        except Exception as exc:
            if self.log:
                self.log.warning("LLM 请求异常（%s: %s），降级规则回复", type(exc).__name__, exc)
            return None
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            return None
        content = normalize_text(str(content or ""))
        for mark in _TRAILING_QUOTES:
            content = content.strip(mark)
        return content or None

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None
