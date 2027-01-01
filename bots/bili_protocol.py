#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B 站弹幕协议编解码（纯函数，无 IO）：常量、wbi 签名、包编解码、弹幕解析。

从 danmaku_client.py 按职责拆出；导入本模块无副作用（不发请求、不读凭据、不建日志）。
"""

from __future__ import annotations

import hashlib
import logging
import struct
import time
import urllib.parse
import zlib
from dataclasses import dataclass
from typing import Any, Iterator

try:  # 有 brotli 就能吃 protover=3；没有也不影响默认的 protover=2
    import brotli as _brotli  # type: ignore
except Exception:  # pragma: no cover - 环境相关
    try:
        import brotlicffi as _brotli  # type: ignore
    except Exception:  # pragma: no cover - 环境相关
        _brotli = None

BROTLI_AVAILABLE = _brotli is not None

# ---- 协议常量 ------------------------------------------------------------
HEADER_LEN = 16
OP_HEARTBEAT = 2
OP_HEARTBEAT_REPLY = 3
OP_MESSAGE = 5
OP_AUTH = 7
OP_AUTH_REPLY = 8

DANMU_MSG_CMD = "DANMU_MSG"  # 普通弹幕的 cmd 前缀（也可能是 DANMU_MSG:4:0:2:2:2:0）

HEARTBEAT_INTERVAL = 30.0
MIN_BACKOFF = 1.0
MAX_BACKOFF = 60.0

# 2026-11 起 getDanmuInfo 不带 wbi 签名会直接吃风控 code=-352（本机实测：带签名 -> code=0）
WBI_MIXIN_KEY_ENC_TAB = (
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
    27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
    37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
    22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52,
)

_WARNED: set[str] = set()


def _warn_once(log: logging.Logger | None, key: str, msg: str, *args: Any) -> None:
    if key in _WARNED or log is None:
        return
    _WARNED.add(key)
    log.warning(msg, *args)


# ---- wbi 签名 -------------------------------------------------------------
def _wbi_key_from_url(url: Any) -> str:
    """从 wbi_img 的 url 里取文件名主体（不带扩展名）当密钥片段。"""
    name = str(url or "").rsplit("/", 1)[-1]
    return name.split(".")[0]


def wbi_mixin_key(img_key: str, sub_key: str) -> str:
    raw = img_key + sub_key
    return "".join(raw[i] for i in WBI_MIXIN_KEY_ENC_TAB if i < len(raw))[:32]


def wbi_sign(params: dict[str, Any], mixin_key: str) -> dict[str, Any]:
    """给请求参数补 wts + w_rid（B 站 wbi 签名，参数按 key 排序后 md5）。"""
    signed = dict(params)
    signed["wts"] = int(time.time())
    items = sorted(signed.items())
    query = urllib.parse.urlencode(
        [(k, "".join(ch for ch in str(v) if ch not in "!'()*")) for k, v in items]
    )
    signed["w_rid"] = hashlib.md5((query + mixin_key).encode("utf-8")).hexdigest()
    return signed


# ---- 包编解码 -------------------------------------------------------------
def make_packet(op: int, body: bytes = b"", *, protover: int = 1, seq: int = 1) -> bytes:
    """拼一个 B 站弹幕协议包：4B 长度 + 2B 头长 + 2B 版本 + 4B 操作码 + 4B 序号 + body。"""
    header = struct.pack(">IHHII", HEADER_LEN + len(body), HEADER_LEN, protover, op, seq)
    return header + body


def iter_packets(payload: bytes, log: logging.Logger | None = None) -> Iterator[tuple[int, bytes]]:
    """把一段字节流切成 (op, body)；protover=2/3 的包体先解压再递归切分。"""
    offset = 0
    total = len(payload)
    while offset + HEADER_LEN <= total:
        packet_len, header_len, protover, op, _seq = struct.unpack(
            ">IHHII", payload[offset : offset + HEADER_LEN]
        )
        if packet_len < HEADER_LEN or offset + packet_len > total:
            if log is not None:
                log.debug("包长度异常，停止解析本段（offset=%d, packet_len=%d, total=%d）", offset, packet_len, total)
            return
        body = payload[offset + header_len : offset + packet_len]
        offset += packet_len
        if protover == 2:
            try:
                body = zlib.decompress(body)
            except zlib.error as exc:
                _warn_once(log, "zlib", "zlib 解压失败（%s），跳过该包", exc)
                continue
            yield from iter_packets(body, log)
        elif protover == 3:
            if _brotli is None:
                _warn_once(
                    log,
                    "brotli",
                    "收到 protover=3（brotli）数据但没装 brotli/brotlicffi，无法解压；"
                    "请用 --protover 2（默认）或 pip install brotli",
                )
                continue
            try:
                body = _brotli.decompress(body)
            except Exception as exc:  # brotli 各种实现异常类型不同
                _warn_once(log, "brotli-err", "brotli 解压失败（%s: %s），跳过该包", type(exc).__name__, exc)
                continue
            yield from iter_packets(body, log)
        else:
            yield op, body


# ---- 弹幕解析 -------------------------------------------------------------
@dataclass(frozen=True)
class Danmaku:
    """一条普通弹幕。"""

    user: str
    text: str

    def __str__(self) -> str:
        return "%s：%s" % (self.user, self.text)


def parse_danmaku(payload: dict[str, Any]) -> Danmaku | None:
    """从 op=5 的 JSON 里取 DANMU_MSG；不是弹幕（或格式不认识）返回 None。"""
    if not isinstance(payload, dict):
        return None
    cmd = str(payload.get("cmd") or "")
    if cmd.split(":")[0] != DANMU_MSG_CMD:
        return None
    info = payload.get("info")
    if not isinstance(info, list) or len(info) < 2:
        return None
    text = str(info[1] or "").strip()
    if not text:
        return None
    user = ""
    try:
        user = str(info[2][1] or "").strip()
    except (IndexError, TypeError):
        user = ""
    return Danmaku(user=user or "观众", text=text)
