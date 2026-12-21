"""ثبتِ کندی (پورت از روبیکا، ۲۰۲۶-۱۲) — برای وقتی کاربران می‌گویند «ربات کند است».

هیچ رفتاری را عوض نمی‌کند؛ فقط اندازه می‌گیرد و در لاگ (سطحِ WARNING) می‌نویسد. همه در رم و با سقف.
  tg_late    — آپدیت چند ثانیه بعد از ارسالِ کاربر به ربات رسیده (کندیِ سمتِ تلگرام / صفِ وبهوک)
  slow_update — پردازشِ یک آپدیت (همه‌ی میدلورها و هندلر) بیش از حد طول کشیده
  loop_lag   — حلقه‌ی اصلیِ ربات گیر کرده
هر SUMMARY_SEC یک خطِ خلاصه:  docker logs tasino_bot | grep slowlog
«کندی» در پیویِ سازنده: خلاصه‌ی همین حالا.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timezone

logger = logging.getLogger("bot.slowlog")

ENABLED = os.getenv("BOT_SLOWLOG", "1") != "0"
SLOW_UPDATE_SEC = float(os.getenv("BOT_SLOW_REPLY_SEC", "1.5"))
TG_LATE_SEC = float(os.getenv("BOT_TG_LATE_SEC", "4.0"))
LOOP_LAG_SEC = float(os.getenv("BOT_LOOP_LAG_SEC", "0.5"))
SUMMARY_SEC = int(os.getenv("BOT_SLOWLOG_SUMMARY_SEC", "300"))
MAX_LINES_PER_MIN = 40
_PROBE_EVERY = 0.5

_stats = {"updates": 0, "slow_update": 0, "tg_late": 0, "loop_lag": 0, "max_update": 0.0, "max_late": 0.0,
          "max_lag": 0.0, "sum_update": 0.0}
_since = [time.monotonic()]
_lines = {"minute": 0, "count": 0}
_started = [False]
_tasks: set = set()


def _can_log() -> bool:
    m = int(time.monotonic() // 60)
    if _lines["minute"] != m:
        _lines["minute"], _lines["count"] = m, 0
    _lines["count"] += 1
    return _lines["count"] <= MAX_LINES_PER_MIN


def _describe(update) -> str:
    try:
        if update.message:
            m = update.message
            return f"msg chat={m.chat.id} text={(m.text or m.caption or '')[:30]!r}"
        if update.callback_query:
            c = update.callback_query
            return f"cb chat={getattr(getattr(c, 'message', None), 'chat', None) and c.message.chat.id} data={(c.data or '')[:30]!r}"
    except Exception:
        pass
    return f"update={getattr(update, 'update_id', '?')}"


class SlowLogMiddleware:
    """outer middleware روی update."""

    async def __call__(self, handler, event, data):
        if not ENABLED:
            return await handler(event, data)
        t0 = time.monotonic()
        try:
            msg = event.message or event.edited_message
            if msg is not None and msg.date is not None:
                late = (datetime.now(timezone.utc) - msg.date).total_seconds()
                if late >= TG_LATE_SEC:
                    _stats["tg_late"] += 1
                    _stats["max_late"] = max(_stats["max_late"], late)
                    if _can_log():
                        logger.warning("slowlog tg_late %.1fs %s", late, _describe(event))
        except Exception:
            pass
        try:
            return await handler(event, data)
        finally:
            dt = time.monotonic() - t0
            _stats["updates"] += 1
            _stats["sum_update"] += dt
            if dt > _stats["max_update"]:
                _stats["max_update"] = dt
            if dt >= SLOW_UPDATE_SEC:
                _stats["slow_update"] += 1
                if _can_log():
                    logger.warning("slowlog slow_update %.2fs %s", dt, _describe(event))


def summary_text() -> str:
    span = max(1.0, time.monotonic() - _since[0])
    n = _stats["updates"]
    avg = (_stats["sum_update"] / n) if n else 0.0
    return (f"⏱ <b>کندی</b> (از {int(span // 60)} دقیقه پیش)\n"
            f"آپدیت‌ها: <code>{n:,}</code> · میانگین: <code>{avg * 1000:.0f}ms</code> · "
            f"بیشینه: <code>{_stats['max_update']:.2f}s</code>\n"
            f"آپدیتِ کند (≥{SLOW_UPDATE_SEC:g}s): <code>{_stats['slow_update']:,}</code>\n"
            f"تأخیرِ تلگرام (≥{TG_LATE_SEC:g}s): <code>{_stats['tg_late']:,}</code> · بیشینه <code>{_stats['max_late']:.1f}s</code>\n"
            f"گیرِ حلقه (≥{LOOP_LAG_SEC:g}s): <code>{_stats['loop_lag']:,}</code> · بیشینه <code>{_stats['max_lag']:.2f}s</code>")


def _reset() -> None:
    for k in _stats:
        _stats[k] = 0.0 if isinstance(_stats[k], float) else 0
    _since[0] = time.monotonic()


async def _loop_probe() -> None:
    while True:
        t0 = time.monotonic()
        await asyncio.sleep(_PROBE_EVERY)
        lag = time.monotonic() - t0 - _PROBE_EVERY
        if lag >= LOOP_LAG_SEC:
            _stats["loop_lag"] += 1
            _stats["max_lag"] = max(_stats["max_lag"], lag)
            if _can_log():
                logger.warning("slowlog loop_lag %.2fs", lag)


async def _summary_loop() -> None:
    while True:
        await asyncio.sleep(SUMMARY_SEC)
        n = _stats["updates"]
        logger.warning("slowlog summary updates=%d avg=%.0fms max=%.2fs slow=%d tg_late=%d max_late=%.1fs lag=%d max_lag=%.2fs",
                       n, (_stats["sum_update"] / n * 1000) if n else 0, _stats["max_update"], _stats["slow_update"],
                       _stats["tg_late"], _stats["max_late"], _stats["loop_lag"], _stats["max_lag"])
        _reset()


def start() -> None:
    if not ENABLED or _started[0]:
        return
    _started[0] = True
    loop = asyncio.get_running_loop()
    for coro in (_loop_probe(), _summary_loop()):
        t = loop.create_task(coro)
        _tasks.add(t)


def wants_pv(message) -> bool:
    from bot.rewards_common import is_creator
    u = message.from_user
    return bool(u and is_creator(u.id) and (message.text or "").strip() in ("کندی", "/slowlog"))


async def handle_pv(message) -> bool:
    from bot.rewards_common import reply
    await reply(message, summary_text())
    return True
