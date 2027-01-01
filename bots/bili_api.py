#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B 站弹幕 HTTP API：wbi 密钥获取、getDanmuInfo（含 -352 重试）、房间号解析。

以 Mixin 形式挂在 BiliDanmakuClient 上；宿主类需提供
self.room_id / self.cookie / self._wbi_mixin / self.log。
导入本模块无副作用（不发请求）。
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from typing import Any

# ---- 允许两种运行方式：python bots/danmaku_client.py 与 python -m bots.danmaku_client
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from bili_protocol import _wbi_key_from_url, wbi_mixin_key, wbi_sign  # noqa: E402
else:
    from .bili_protocol import _wbi_key_from_url, wbi_mixin_key, wbi_sign  # noqa: E402

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
DANMU_INFO_API = "https://api.live.bilibili.com/xlive/web-room/v1/index/getDanmuInfo"
WBI_NAV_API = "https://api.bilibili.com/x/web-interface/nav"
ROOM_INFO_API = "https://api.live.bilibili.com/room/v1/Room/get_info"


class BiliApiMixin:
    """REST 侧方法集合；WS 连接逻辑见 bili_client.BiliDanmakuClient。"""

    def _api_headers(self, referer: str | None = None) -> dict[str, str]:
        headers = {
            "User-Agent": USER_AGENT,
            "Referer": referer or "https://live.bilibili.com/%s" % self.room_id,
            "Origin": "https://live.bilibili.com",
            "Accept": "application/json, text/plain, */*",
        }
        if self.cookie:
            headers["Cookie"] = self.cookie
        return headers

    async def _ensure_wbi_mixin(self, session: Any) -> str | None:
        """取 wbi 密钥（nav 接口的 img_key/sub_key）。拿不到就返回 None，退化为不签名。"""
        import aiohttp

        if self._wbi_mixin:
            return self._wbi_mixin
        try:
            async with session.get(
                WBI_NAV_API,
                headers=self._api_headers(referer="https://www.bilibili.com/"),
                timeout=aiohttp.ClientTimeout(total=8),
            ) as resp:
                payload = await resp.json(content_type=None)
        except Exception as exc:  # 网络抖动 / 接口变更都不致命
            self.log.warning("取 wbi 密钥失败（%s: %s），本次不带签名请求", type(exc).__name__, exc)
            return None
        wbi_img = (payload.get("data") or {}).get("wbi_img") or {}
        img_key = _wbi_key_from_url(wbi_img.get("img_url"))
        sub_key = _wbi_key_from_url(wbi_img.get("sub_url"))
        if not img_key or not sub_key:
            self.log.warning("nav 接口没返回 wbi_img（未登录也可能正常），本次不带签名请求")
            return None
        self._wbi_mixin = wbi_mixin_key(img_key, sub_key)
        self.log.info("已取得 wbi 签名密钥（img/sub 各 %d 位），getDanmuInfo 将带 w_rid", len(img_key))
        return self._wbi_mixin

    async def _fetch_danmu_info(self, session: Any) -> dict[str, Any]:
        import aiohttp

        headers = self._api_headers()
        base_params: dict[str, Any] = {"id": self.room_id, "type": 0, "web_location": "444.8"}
        mixin = await self._ensure_wbi_mixin(session)
        last_code: Any = None
        last_msg: Any = None
        for attempt in (1, 2):
            params = wbi_sign(base_params, mixin) if mixin else dict(base_params)
            try:
                async with session.get(
                    DANMU_INFO_API,
                    params=params,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as resp:
                    status = resp.status
                    text = await resp.text()
            except aiohttp.ClientError as exc:
                raise RuntimeError("请求 getDanmuInfo 失败（%s: %s）" % (type(exc).__name__, exc)) from exc
            if status != 200:
                raise RuntimeError("getDanmuInfo 返回 HTTP %s" % status)
            try:
                payload = json.loads(text)
            except ValueError as exc:
                raise RuntimeError("getDanmuInfo 返回的不是 JSON") from exc
            code = payload.get("code")
            if code == 0:
                data = payload.get("data") or {}
                real_room = data.get("room_id")
                if real_room:
                    self.room_id = str(real_room)
                self.log.info(
                    "getDanmuInfo OK：token %d 字符，host %d 个",
                    len(str(data.get("token") or "")),
                    len(data.get("host_list") or []),
                )
                return data
            last_code, last_msg = code, payload.get("message")
            if code == -352 and attempt == 1:
                # -352 = 风控：多半是 wbi 密钥过期，刷新后重试一次
                self.log.warning("getDanmuInfo 返回 -352（风控校验失败），刷新 wbi 密钥后重试一次")
                self._wbi_mixin = None
                mixin = await self._ensure_wbi_mixin(session)
                continue
            break
        hint = ""
        if str(last_code) == "-352":
            hint = "；-352 通常是 IP 被风控或 cookie 过期，请在浏览器里重新登录 B 站后把新 cookie 写到 config/bilibili.txt"
        raise RuntimeError("getDanmuInfo 接口报错 code=%s message=%s%s" % (last_code, last_msg, hint))

    async def _resolve_room_id(self, session: Any) -> None:
        """把短号换成真实房间号（auth body 里用真实号更稳）；失败就用原号。"""
        import aiohttp

        try:
            headers = {"User-Agent": USER_AGENT, "Referer": "https://live.bilibili.com/"}
            async with session.get(
                ROOM_INFO_API,
                params={"room_id": self.room_id},
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=8),
            ) as resp:
                payload = await resp.json(content_type=None)
            if payload.get("code") == 0:
                real = (payload.get("data") or {}).get("room_id")
                if real and str(real) != self.room_id:
                    self.log.info("房间号 %s -> 真实房间号 %s", self.room_id, real)
                    self.room_id = str(real)
        except Exception as exc:  # 换号失败不影响主流程
            self.log.debug("解析真实房间号失败（%s），沿用 %s", exc, self.room_id)
