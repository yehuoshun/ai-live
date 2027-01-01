#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B 线：B 站直播弹幕接入 -> 回复生成 -> 投递 A 线 /say。

链路：
    GET getDanmuInfo?id=<房间号>  取 token + host 列表
      -> wss://<host>:<wss_port>/sub
      -> 立刻发 auth 包（op=7；body: uid=0 / roomid / protover / platform=web / type=2 / key=<token>）
      -> 每 30 秒发 op=2 心跳
      -> 收 op=5 消息（protover=2 时 zlib 压缩；解压后仍可能由多条 16 字节头 + body 组成，
         按 4 字节大端长度切分）
      -> 取 cmd 为 DANMU_MSG 的弹幕：info[1] = 内容，info[2][1] = 用户名
      -> reply_engine 生成回复 -> POST http://127.0.0.1:8788/say

本机没有 websockets / brotli 库，所以：
  * WebSocket 用 aiohttp.ClientSession.ws_connect；
  * 默认 protover=2（zlib，标准库解压，最稳）；protover=3 需要 brotli，探测不到会直接报错提示。

凭据：只从 config/bilibili.txt 读取，日志里只出现「文件 + 字节数」，绝不回显内容。
导入本模块无副作用（不建日志、不读凭据、不发请求、不起事件循环）。

按职责拆分（本文件是兼容门面 + CLI 入口，各公开名从子模块重导出）：
  bili_protocol.py  协议常量、wbi 签名、包编解码、弹幕解析（纯函数，无 IO）
  bili_api.py       HTTP 侧：wbi 密钥、getDanmuInfo（含 -352 重试）、房间号解析
  bili_client.py    WebSocket 客户端（鉴权 / 心跳 / 收包 / 指数退避重连）
  danmaku_app.py    日志与凭据装载、回复链路、mock 回放与真机主循环
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

# ---- 允许两种运行方式：python bots/danmaku_client.py 与 python -m bots.danmaku_client
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from bili_api import DANMU_INFO_API, USER_AGENT, WBI_NAV_API, ROOM_INFO_API  # noqa: E402,F401
    from bili_client import BiliDanmakuClient  # noqa: E402,F401
    from bili_protocol import (  # noqa: E402,F401
        BROTLI_AVAILABLE,
        DANMU_MSG_CMD,
        HEADER_LEN,
        HEARTBEAT_INTERVAL,
        MAX_BACKOFF,
        MIN_BACKOFF,
        OP_AUTH,
        OP_AUTH_REPLY,
        OP_HEARTBEAT,
        OP_HEARTBEAT_REPLY,
        OP_MESSAGE,
        WBI_MIXIN_KEY_ENC_TAB,
        Danmaku,
        iter_packets,
        make_packet,
        parse_danmaku,
        wbi_mixin_key,
        wbi_sign,
    )
    from danmaku_app import (  # noqa: E402,F401
        DEFAULT_COOKIE_FILE,
        DEFAULT_LOG_DIR,
        MOCK_DANMAKU,
        _configure_console,
        load_cookie,
        run_live,
        run_mock,
        setup_logging,
        handle_danmaku,
    )
    from reply_engine import ReplyDecision, ReplyEngine, build_engine  # noqa: E402,F401
    from say_client import DEFAULT_SAY_URL, SayClient, default_say_url  # noqa: E402,F401
else:
    from .bili_api import DANMU_INFO_API, USER_AGENT, WBI_NAV_API, ROOM_INFO_API  # noqa: F401
    from .bili_client import BiliDanmakuClient  # noqa: F401
    from .bili_protocol import (  # noqa: F401
        BROTLI_AVAILABLE,
        DANMU_MSG_CMD,
        HEADER_LEN,
        HEARTBEAT_INTERVAL,
        MAX_BACKOFF,
        MIN_BACKOFF,
        OP_AUTH,
        OP_AUTH_REPLY,
        OP_HEARTBEAT,
        OP_HEARTBEAT_REPLY,
        OP_MESSAGE,
        WBI_MIXIN_KEY_ENC_TAB,
        Danmaku,
        iter_packets,
        make_packet,
        parse_danmaku,
        wbi_mixin_key,
        wbi_sign,
    )
    from .danmaku_app import (  # noqa: F401
        DEFAULT_COOKIE_FILE,
        DEFAULT_LOG_DIR,
        MOCK_DANMAKU,
        _configure_console,
        handle_danmaku,
        load_cookie,
        run_live,
        run_mock,
        setup_logging,
    )
    from .reply_engine import ReplyDecision, ReplyEngine, build_engine  # noqa: F401
    from .say_client import DEFAULT_SAY_URL, SayClient, default_say_url  # noqa: F401


# ---- CLI ------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="danmaku_client.py",
        description="B 站直播弹幕 -> AI 回复 -> A 线 /say（B 线）",
    )
    parser.add_argument("--room", help="B 站直播间房间号（真机模式必填；短号/长号都行）")
    parser.add_argument("--token", default=os.environ.get("AI_LIVE_TOKEN"), help="A 线本次启动令牌（默认读取 AI_LIVE_TOKEN）")
    parser.add_argument("--mock", action="store_true", help="离线联调：回放内置样例弹幕，不连网络")
    parser.add_argument(
        "--say-url",
        default=default_say_url(),
        help="A 线播报接口（默认 %s）" % DEFAULT_SAY_URL,
    )
    parser.add_argument(
        "--cookie-file",
        default=os.environ.get("AI_LIVE_COOKIE_FILE") or str(DEFAULT_COOKIE_FILE),
        help="凭据文件路径（默认 config/bilibili.txt，只读、不回显）",
    )
    parser.add_argument(
        "--protover",
        type=int,
        default=int(os.environ.get("AI_LIVE_PROTOVER") or 2),
        choices=(0, 2, 3),
        help="弹幕协议版本：2=zlib（默认最稳），3=brotli（需 brotli 库），0=明文",
    )
    parser.add_argument(
        "--min-interval",
        type=float,
        default=None,
        help="全局回复最小间隔秒数（真机默认 3.0；mock 默认 0.5，否则 5 条样例大多被限速吞掉）",
    )
    parser.add_argument("--max-len", type=int, default=60, help="回复字数上限（默认 60）")
    parser.add_argument("--say-retries", type=int, default=2, help="/say 失败重试次数（默认 2）")
    parser.add_argument("--mock-interval", type=float, default=0.2, help="mock 回放间隔秒数（默认 0.2）")
    parser.add_argument("--dry-run", action="store_true", help="只打印回复，不真的 POST /say")
    parser.add_argument(
        "--show-danmaku",
        action="store_true",
        help="把每条弹幕额外投到 A 线浮层 POST /danmaku（只展示不播报；需 A 线支持该接口）",
    )
    parser.add_argument("--no-llm", action="store_true", help="即使找到 key 也强制走规则回复")
    parser.add_argument(
        "--duration",
        type=float,
        default=0.0,
        help="真机模式跑多少秒后主动退出（默认 0=一直跑；冒烟测试用）",
    )
    parser.add_argument("--log-dir", default=str(DEFAULT_LOG_DIR), help="日志目录（默认 code/ai-live/tmp）")
    parser.add_argument("--verbose", action="store_true", help="输出 DEBUG 日志")
    return parser


async def _amain(args: argparse.Namespace) -> int:
    log, log_path = setup_logging(args.log_dir, verbose=args.verbose)
    if args.min_interval is None:
        # mock 只是回放演示，按真机的 3 秒限速会把 5 条样例吞掉 4 条
        args.min_interval = 0.5 if args.mock else 3.0
    log.info("B 线弹幕机器人启动（日志：%s）", log_path)
    log.info(
        "模式：%s｜protover=%s｜限速 %.1fs｜回复上限 %d 字｜LLM=%s",
        "mock（离线回放）" if args.mock else "live（真机）",
        args.protover,
        args.min_interval,
        args.max_len,
        "关闭" if args.no_llm else "自动探测",
    )
    if args.protover == 3 and not BROTLI_AVAILABLE:
        log.error("protover=3 需要 brotli/brotlicffi 库，本机没装；请用 --protover 2（默认）")
        return 2
    if args.mock:
        return await run_mock(args, log)
    return await run_live(args, log)


def main(argv: list[str] | None = None) -> int:
    _configure_console()
    args = build_parser().parse_args(argv)
    try:
        return asyncio.run(_amain(args))
    except KeyboardInterrupt:
        logging.getLogger("ai-live.danmaku").info("收到 Ctrl+C，已干净退出")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
