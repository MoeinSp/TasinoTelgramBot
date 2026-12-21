"""آمارِ گروه‌های فعالِ روزانه (پورت از روبیکا، ۲۰۲۶-۱۲) — «spamar» / «آمار گروه های فعال» در پیویِ سازنده.

ثبت: اولین پیامِ هر گروه در هر روز (بقیه با یک چکِ رم رد می‌شوند) → SADD در ردیس، پس‌زمینه.
کلید: tg_active_groups:date:YYYY-MM-DD  (نگهداری ۶۰ روز). روز به وقتِ تهران.
"""
from __future__ import annotations

import asyncio
import datetime
import logging

from bot import rewards_common as rc

logger = logging.getLogger(__name__)

KEY = "tg_active_groups:date:{day}"
KEEP_DAYS = 60
COMMANDS = {"spamar", "/spamar", "آمار گروه های فعال", "آمار گروههای فعال", "گروه های فعال امروز"}
_DAYS_FA = ["دوشنبه", "سه‌شنبه", "چهارشنبه", "پنج‌شنبه", "جمعه", "شنبه", "یکشنبه"]
_MONTHS_FA = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
              "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"]

_SEEN: set[int] = set()
_DAY = [""]
_SEEN_MAX = 200_000
_redis = [None]
_bg: set = set()


async def _client():
    if _redis[0] is None:
        import redis.asyncio as aioredis
        from django.conf import settings
        _redis[0] = aioredis.from_url(getattr(settings, "REDIS_URL", "redis://127.0.0.1:6379/0"),
                                      decode_responses=True)
    return _redis[0]


async def _record(chat_id: int, day: str) -> None:
    try:
        r = await _client()
        key = KEY.format(day=day)
        async with r.pipeline(transaction=False) as pipe:
            pipe.sadd(key, str(chat_id))
            pipe.expire(key, KEEP_DAYS * 86400)
            await pipe.execute()
    except Exception as exc:
        logger.debug("daily active record failed: %s", exc)


def record(chat_id: int) -> None:
    """مسیرِ داغ: فقط اولین پیامِ هر گروه در روز به ردیس می‌رود."""
    day = rc.day_key()
    if _DAY[0] != day:
        _SEEN.clear()
        _DAY[0] = day
    if chat_id in _SEEN:
        return
    if len(_SEEN) < _SEEN_MAX:
        _SEEN.add(chat_id)
    try:
        task = asyncio.get_running_loop().create_task(_record(chat_id, day))
        _bg.add(task)
        task.add_done_callback(_bg.discard)
    except RuntimeError:
        pass


def _jalali(d: datetime.date) -> tuple[str, str]:
    try:
        import jdatetime
        jd = jdatetime.date.fromgregorian(date=d)
        pretty = f"{jd.day} {_MONTHS_FA[jd.month - 1]}"
    except Exception:
        pretty = d.strftime("%m/%d")
    return _DAYS_FA[d.weekday()], pretty


async def history(days: int = 7) -> list[dict]:
    today = rc.now_tehran().date()
    dates = [today - datetime.timedelta(days=i) for i in range(days)]
    try:
        r = await _client()
        async with r.pipeline(transaction=False) as pipe:
            for d in dates:
                pipe.scard(KEY.format(day=d.isoformat()))
            counts = await pipe.execute()
    except Exception:
        counts = [len(_SEEN) if i == 0 else 0 for i in range(days)]
    out = []
    for i, (d, c) in enumerate(zip(dates, counts)):
        c = int(c or 0)
        if i == 0 and c == 0 and _SEEN:
            c = len(_SEEN)
        day_name, pretty = _jalali(d)
        out.append({"day_name": day_name, "pretty": pretty, "count": c, "i": i})
    return out


def _installed_sync() -> int:
    from account.models import TelegramGroup
    return TelegramGroup.objects.filter(is_active=True).count()


async def report() -> str:
    from asgiref.sync import sync_to_async
    hist = await history(7)
    if not hist:
        return "⚠️ آمار در دسترس نیست."
    lines = ["📊 <b>آمار گروه‌های فعال روزانه</b>", "━━━━━━━━━━━━━━━━━━━━",
             f"🔥 گروه‌های فعال امروز: <code>{hist[0]['count']:,}</code>", "", "📅 <b>۷ روز اخیر:</b>"]
    total, n = 0, 0
    for it in hist:
        tag = "⚡️ امروز" if it["i"] == 0 else ("▫️ دیروز" if it["i"] == 1 else "▫️")
        lines.append(f"{tag} {it['day_name']} {it['pretty']}: <code>{it['count']:,}</code>")
        if it["i"] and it["count"]:
            total += it["count"]
            n += 1
    lines += ["", "━━━━━━━━━━━━━━━━━━━━"]
    if n:
        lines.append(f"📈 میانگینِ روزهای گذشته: <code>{total // n:,}</code> گروه")
    try:
        lines.append(f"👥 گروه‌های نصب‌شده: <code>{await sync_to_async(_installed_sync)():,}</code>")
    except Exception:
        pass
    return "\n".join(lines)


def wants_pv(message) -> bool:
    u = message.from_user
    return bool(u and rc.is_creator(u.id) and " ".join((message.text or "").lower().split()) in COMMANDS)


async def handle_pv(message) -> bool:
    if not wants_pv(message):
        return False
    await rc.reply(message, await report())
    return True
