#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B 站弹幕 WebSocket 客户端：鉴权 -> 心跳 -> 收包 -> 回调；断线指数退避重连（上限 60s）。

HTTP 侧（wbi / getDanmuInfo / 房间号解析）来自 bili_api.BiliApiMixin；
协议编解码来自 bili_protocol。导入本模块无副作用。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any, Callable

# ---- 允许两种运行方式：python bots/danmaku_client.py 与 python -m bots.danmaku_client
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from bili_api import BiliApiMixin, USER_AGENT  # noqa: E402
    from bili_protocol import (  # noqa: E402
        DANMU_MSG_CMD,  # noqa: F401
        HEARTBEAT_INTERVAL,
        MAX_BACKOFF,
        MIN_BACKOFF,
        OP_AUTH,
        OP_AUTH_REPLY,
        OP_HEARTBEAT,
        OP_MESSAGE,
        Danmaku,
        iter_packets,
        make_packet,
        parse_danmaku,
    )
else:
    from .bili_api import BiliApiMixin, USER_AGENT  # noqa: E402
    from .bili_protocol import (  # noqa: E402
        DANMU_MSG_CMD,  # noqa: F401
        HEARTBEAT_INTERVAL,
        MAX_BACKOFF,
        MIN_BACKOFF,
        OP_AUTH,
        OP_AUTH_REPLY,
        OP_HEARTBEAT,
        OP_MESSAGE,
        Danmaku,
        iter_packets,
        make_packet,
        parse_danmaku,
    )

__all__ = ["BiliDanmakuClient"]


class BiliDanmakuClient(BiliApiMixin):
    """getDanmuInfo -> ws 鉴权 -> 心跳 -> 收包；断线指数退避重连（上限 60s）。"""

    def __init__(
        self,
        room_id: str | int,
        cookie: str | None = None,
        *,
        protover: int = 2,
        logger: logging.Logger | None = None,
        on_danmaku: Callable[[Danmaku], Any] | None = None,
        heartbeat_interval: float = HEARTBEAT_INTERVAL,
        session: Any = None,
    ) -> None:
        self.room_id = str(room_id)
        self.cookie = cookie
        self.protover = int(protover)
        self.log = logger or logging.getLogger("ai-live.danmaku")
        self.on_danmaku = on_danmaku
        self.heartbeat_interval = float(heartbeat_interval)
        self._session = session
        self._stopped = False
        self._wbi_mixin: str | None = None
        self._backoff = MIN_BACKOFF
        self.stats = {"danmaku": 0, "messages": 0, "reconnects": 0}

    # ---- 单次连接 -----------------------------------------------------------
    async def _send_auth(self, ws: Any, token: str) -> None:
        body = {
            "uid": 0,
            "roomid": int(self.room_id) if str(self.room_id).isdigit() else self.room_id,
            "protover": self.protover,
            "platform": "web",
            "type": 2,
            "key": token,
        }
        await ws.send_bytes(make_packet(OP_AUTH, json.dumps(body).encode("utf-8")))

    async def _heartbeat(self, ws: Any) -> None:
        try:
            while True:
                await asyncio.sleep(self.heartbeat_interval)
                if getattr(ws, "closed", False):
                    return
                await ws.send_bytes(make_packet(OP_HEARTBEAT, b""))
                self.log.debug("心跳已发送")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.log.debug("心跳线程退出（%s: %s）", type(exc).__name__, exc)

    async def _handle_packet(self, op: int, body: bytes) -> None:
        if op == OP_AUTH_REPLY:
            try:
                payload = json.loads(body.decode("utf-8", "replace"))
            except ValueError:
                payload = {}
            code = payload.get("code")
            if code not in (0, None):
                raise RuntimeError("弹幕服务器鉴权失败 code=%s" % code)
            self.log.info("鉴权成功（code=%s），开始接收弹幕", code)
            self._backoff = MIN_BACKOFF
            return
        if op == OP_HEARTBEAT_REPLY:
            popularity = int.from_bytes(body, "big") if body else 0
            self.log.debug("心跳回执，人气值 %s", popularity)
            return
        if op != OP_MESSAGE:
            self.log.debug("收到未处理的操作码 op=%s（%d 字节）", op, len(body))
            return
        self.stats["messages"] += 1
        try:
            payload = json.loads(body.decode("utf-8", "replace"))
        except ValueError:
            self.log.debug("op=5 包体不是 JSON，跳过（%d 字节）", len(body))
            return
        danmaku = parse_danmaku(payload)
        if danmaku is None:
            return
        self.stats["danmaku"] += 1
        self.log.info("弹幕 %s", danmaku)
        if self.on_danmaku is not None:
            result = self.on_danmaku(danmaku)
            if asyncio.iscoroutine(result):
                await result

    async def _handle_binary(self, data: bytes) -> None:
        for op, body in iter_packets(data, self.log):
            await self._handle_packet(op, body)

    async def _serve(self, ws: Any, token: str) -> None:
        import aiohttp

        await self._send_auth(ws, token)
        self.log.info("已发送鉴权包（roomid=%s, protover=%s）", self.room_id, self.protover)
        heartbeat = asyncio.create_task(self._heartbeat(ws), name="heartbeat")
        self.stats["connected"] = self.stats.get("connected", 0) + 1
        try:
            while True:
                msg = await ws.receive()
                if msg.type == aiohttp.WSMsgType.BINARY:
                    await self._handle_binary(msg.data)
                elif msg.type == aiohttp.WSMsgType.TEXT:
                    self.log.debug("收到文本帧 %d 字节：%s", len(msg.data), str(msg.data)[:120])
                elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSING):
                    self.log.warning(
                        "服务端关闭连接：close_code=%s data=%s（常见：鉴权被拒 / 房间号不存在 / IP 风控）",
                        ws.close_code,
                        msg.data,
                    )
                    raise ConnectionError("WebSocket 已关闭（close_code=%s）" % ws.close_code)
                elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                    self.log.warning("WebSocket 异常（%s）：%s", msg.type.name, ws.exception())
                    raise ConnectionError("WebSocket 异常（%s）" % msg.type.name)
        finally:
            heartbeat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await heartbeat

    async def _run_once(self, session: Any) -> None:
        import aiohttp

        await self._resolve_room_id(session)
        info = await self._fetch_danmu_info(session)
        token = info.get("token") or ""
        if not token:
            raise RuntimeError("getDanmuInfo 没返回 token（直播间可能未开播或房间号错误）")
        hosts = [
            (item.get("host"), int(item.get("wss_port") or 443))
            for item in (info.get("host_list") or [])
            if item.get("host")
        ]
        if not hosts:
            raise RuntimeError("getDanmuInfo 没返回可用 host")
        last_error: Exception | None = None
        for host, port in hosts[:3]:
            url = "wss://%s:%d/sub" % (host, port)
            self.log.info("连接弹幕服务器 %s", url)
            try:
                async with session.ws_connect(
                    url,
                    heartbeat=None,
                    compress=0,
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as ws:
                    await self._serve(ws, token)
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                last_error = exc
                self.log.warning("host %s 连接中断（%s: %s）", host, type(exc).__name__, exc)
        raise RuntimeError("所有弹幕 host 都连不上：%s" % last_error)

    # ---- 对外主循环 ---------------------------------------------------------
    async def run(self, session: Any = None) -> None:
        import aiohttp

        own_session = session is None and self._session is None
        if self._session is None:
            self._session = aiohttp.ClientSession(headers={"User-Agent": USER_AGENT})
        try:
            while not self._stopped:
                started = time.monotonic()
                try:
                    await self._run_once(self._session)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self.log.warning("连接出问题：%s: %s", type(exc).__name__, exc)
                if self._stopped:
                    break
                if time.monotonic() - started >= 10.0:
                    self._backoff = MIN_BACKOFF
                wait = min(self._backoff, MAX_BACKOFF)
                self.stats["reconnects"] += 1
                self.log.info("%.0f 秒后重连（指数退避，上限 %.0f 秒）", wait, MAX_BACKOFF)
                await asyncio.sleep(wait)
                self._backoff = min(self._backoff * 2, MAX_BACKOFF)
        finally:
            if own_session and self._session is not None:
                await self._session.close()
                self._session = None

    def stop(self) -> None:
        self._stopped = True
