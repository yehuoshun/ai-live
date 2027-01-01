#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B 线弹幕机器人的运行编排：日志与凭据装载、回复链路、mock 回放与真机主循环。

CLI（参数解析 / 入口）见 danmaku_client.py 门面；协议见 bili_protocol；
WS 客户端见 bili_client。导入本模块无副作用（不建日志、不读凭据、不发请求）。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

# ---- 允许两种运行方式：python bots/danmaku_client.py 与 python -m bots.danmaku_client
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from bili_client import BiliDanmakuClient  # noqa: E402
    from bili_protocol import Danmaku  # noqa: E402
    from reply_engine import build_engine  # noqa: E402
    from say_client import SayClient  # noqa: E402
else:
    from .bili_client import BiliDanmakuClient  # noqa: E402
    from .bili_protocol import Danmaku  # noqa: E402
    from .reply_engine import build_engine  # noqa: E402
    from .say_client import SayClient  # noqa: E402

if TYPE_CHECKING:  # 仅类型标注用
    from reply_engine import ReplyEngine  # noqa: F401
    from say_client import SayClient as _SayClient  # noqa: F401

DEFAULT_COOKIE_FILE = Path(r"D:\DeepseekWork\config\bilibili.txt")
DEFAULT_LOG_DIR = Path(__file__).resolve().parent.parent / "tmp"


# ---- 日志 -----------------------------------------------------------------
def setup_logging(
    log_dir: Path | str = DEFAULT_LOG_DIR,
    *,
    verbose: bool = False,
    prefix: str = "danmaku",
) -> tuple[logging.Logger, Path]:
    """建 tmp/danmaku-YYYYMMDD.log 并返回 logger。只在 main() 里调用。"""
    directory = Path(log_dir)
    directory.mkdir(parents=True, exist_ok=True)
    log_path = directory / ("%s-%s.log" % (prefix, time.strftime("%Y%m%d")))
    logger = logging.getLogger("ai-live.danmaku")
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.propagate = False
    if logger.handlers:
        return logger, log_path
    formatter = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S")
    file_handler = logging.FileHandler(log_path, encoding="utf-8", errors="replace")
    file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
    logger.addHandler(file_handler)
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(formatter)
    logger.addHandler(console)
    return logger, log_path


def _configure_console() -> None:
    """管道输出用 UTF-8（避免 cp936 乱码），终端保持原编码但把不可编码字符替换掉。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is None or not hasattr(stream, "reconfigure"):
                continue
            if stream.isatty():
                stream.reconfigure(errors="replace")
            else:
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


# ---- 凭据 -----------------------------------------------------------------
def load_cookie(path: Path | str = DEFAULT_COOKIE_FILE, log: logging.Logger | None = None) -> str | None:
    """读 config/bilibili.txt。只记录文件与字节数，绝不记录内容。"""
    file_path = Path(path)
    try:
        raw = file_path.read_bytes()
    except FileNotFoundError:
        if log:
            log.warning("未找到凭据文件 %s，将以游客身份连接（部分房间可能收不到弹幕）", file_path)
        return None
    except OSError as exc:
        if log:
            log.warning("读取凭据文件失败（%s: %s），以游客身份连接", type(exc).__name__, exc)
        return None
    lines = [line.strip() for line in raw.decode("utf-8", "replace").splitlines() if line.strip()]
    lines = [line for line in lines if not line.startswith("#")]
    if not lines:
        if log:
            log.warning("凭据文件 %s 为空（%d 字节），以游客身份连接", file_path, len(raw))
        return None
    cookie = " ".join(lines)
    if cookie.lower().startswith("cookie:"):
        cookie = cookie[len("cookie:") :].strip()
    if log:
        log.info("已读取 config/%s（%d 字节）", file_path.name, len(raw))
    return cookie or None


# ---- 回复编排 -------------------------------------------------------------
async def handle_danmaku(
    danmaku: Danmaku,
    *,
    engine,
    say,
    log: logging.Logger,
) -> bool:
    """一条弹幕的完整处理链路：生成回复 -> 投递 /say。真实与 mock 共用。"""
    decision = await engine.generate(danmaku.user, danmaku.text)
    if decision.text is None:
        log.info("跳过 %s：%s", danmaku.user, decision.reason)
        return False
    log.info("回复 %s（%s）：%s", danmaku.user, decision.source, decision.text)
    return await say.say(decision.text)


MOCK_DANMAKU: tuple[tuple[str, str], ...] = (
    ("小电视", "主播你好，今天播什么呀？"),
    ("早八人", "这首歌叫什么名字"),
    ("弹幕护体", "6666666"),
    ("弹幕护体", "6666666"),
    ("路人甲", "加群领福利，私我发码"),
)


async def run_mock(args, log: logging.Logger) -> int:
    """离线回放：不连网络，走与真机完全相同的回复 + 投递链路。"""
    log.info("MOCK 模式：回放 %d 条内置样例弹幕（不连 B 站）", len(MOCK_DANMAKU))
    engine = build_engine(
        min_interval=args.min_interval,
        max_len=args.max_len,
        use_llm=not args.no_llm,
        logger=log,
    )
    say = SayClient(
        args.say_url,
        retries=args.say_retries,
        dry_run=args.dry_run,
        token=args.token,
        logger=log,
    )
    sent = skipped = 0
    try:
        for index, (user, text) in enumerate(MOCK_DANMAKU, 1):
            danmaku = Danmaku(user=user, text=text)
            log.info("[mock %d/%d] 收到弹幕 %s", index, len(MOCK_DANMAKU), danmaku)
            ok = await handle_danmaku(danmaku, engine=engine, say=say, log=log)
            if ok:
                sent += 1
            else:
                skipped += 1
            if index < len(MOCK_DANMAKU):
                # dry-run 没有真实 /say 的耗时，这里补足限速间隔，保证演示节奏与真机一致
                gap = args.mock_interval if not args.dry_run else max(args.mock_interval, args.min_interval)
                await asyncio.sleep(max(0.0, gap))
    finally:
        await say.close()
        close_llm = getattr(engine.llm, "close", None)
        if close_llm is not None:
            await close_llm()
    log.info("MOCK 结束：投递成功 %d 条，跳过/失败 %d 条", sent, skipped)
    if say.sent_fail:
        log.warning("其中有 %d 条投递失败（看上面 /say 的报错）", say.sent_fail)
    return 0


async def run_live(args, log: logging.Logger) -> int:
    """真机模式：连 B 站弹幕 -> 队列 -> 逐条回复投递。"""
    room = str(args.room).strip()
    if not room:
        log.error("真机模式必须给房间号：--room <房间号>（或先跑 --mock 离线联调）")
        return 2
    cookie = load_cookie(args.cookie_file, log)
    engine = build_engine(
        min_interval=args.min_interval,
        max_len=args.max_len,
        use_llm=not args.no_llm,
        logger=log,
    )
    say = SayClient(
        args.say_url,
        retries=args.say_retries,
        dry_run=args.dry_run,
        token=args.token,
        logger=log,
    )
    queue: asyncio.Queue[Danmaku] = asyncio.Queue(maxsize=200)

    pending_show: set[asyncio.Task] = set()

    async def on_danmaku(danmaku: Danmaku) -> None:
        if args.show_danmaku:
            # 浮层展示走独立 task，不阻塞弹幕解析；积压太多就放弃展示
            if len(pending_show) < 20:
                task = asyncio.create_task(say.show_danmaku(danmaku.user, danmaku.text))
                pending_show.add(task)
                task.add_done_callback(pending_show.discard)
        if queue.full():
            log.warning("回复队列已满，丢弃一条弹幕：%s", danmaku.user)
            return
        await queue.put(danmaku)

    async def worker() -> None:
        while True:
            danmaku = await queue.get()
            try:
                await handle_danmaku(danmaku, engine=engine, say=say, log=log)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.exception("处理弹幕出错（%s: %s）", type(exc).__name__, exc)
            finally:
                queue.task_done()

    client = BiliDanmakuClient(
        room,
        cookie,
        protover=args.protover,
        logger=log,
        on_danmaku=on_danmaku,
    )
    worker_task = asyncio.create_task(worker(), name="reply-worker")
    log.info("目标直播间：%s（A 线 /say：%s）", room, args.say_url)
    duration = float(getattr(args, "duration", 0.0) or 0.0)
    try:
        if duration > 0:
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(client.run(), timeout=duration)
            log.info("已跑满 --duration %.0f 秒，主动断开连接（冒烟测试）", duration)
        else:
            await client.run()
    finally:
        worker_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await worker_task
        await say.close()
        close_llm = getattr(engine.llm, "close", None)
        if close_llm is not None:
            await close_llm()
        log.info(
            "收尾统计：弹幕 %d 条，消息包 %d 个，投递成功 %d 条 / 失败 %d 条",
            client.stats["danmaku"],
            client.stats["messages"],
            say.sent_ok,
            say.sent_fail,
        )
    return 0
