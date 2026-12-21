import asyncio
import logging
import os

import django
from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramNotFound
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from aiohttp import web
from dotenv import load_dotenv

load_dotenv()

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "TasinoAiogram3.settings")
django.setup()

from bot.routers import setup_routers
from bot.cache_manager import load_all_caches
from bot.scheduler import send_scheduled_logic
from bot.backup import send_auto_backup

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

TOKEN       = (os.getenv("BOT_TOKEN", "") or "").strip().strip('"').strip("'")
PROXY       = (os.getenv("PROXY", "") or "").strip()
USE_POLLING = os.getenv("USE_POLLING", "false").lower() in ("1", "true", "yes")

# وبهوک
WEBHOOK_HOST = os.getenv("WEBHOOK_HOST", "https://tasino.spayerx.ir")
WEBHOOK_PATH = os.getenv("WEBHOOK_PATH", "/webhook")  # مسیر endpoint
WEBHOOK_PORT = int(os.getenv("WEBHOOK_PORT", "8443"))
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")


async def _build_bot_dp():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN تنظیم نشده.")

    session_kwargs = {}
    if PROXY:
        session_kwargs["proxy"] = PROXY

    bot = Bot(token=TOKEN, session=AiohttpSession(**session_kwargs))
    dp = Dispatcher()
    setup_routers(dp)
    await load_all_caches()

    # دکمه‌های اینلاینِ زمینه‌ای برای گروه (موجودی/موجودی ناکافی/نتیجه‌ی بازی).
    # قبل از Premium ثبت می‌شود (بیرونی‌تر) تا ایموجیِ دکمه‌های جدید هم پرمیوم شود.
    from bot.group_buttons_middleware import GroupContextButtonsMiddleware
    bot.session.middleware(GroupContextButtonsMiddleware())

    # ارتقای خودکارِ ایموجیِ خروجی به پرمیوم (متن HTML + دکمه‌های اینلاین)
    from bot.premium_middleware import PremiumEmojiMiddleware
    from bot.premium_text import load_emoji_map
    bot.session.middleware(PremiumEmojiMiddleware())
    try:
        await load_emoji_map(bot)
    except Exception:
        logger.exception("load premium emoji map failed (متن‌ها بدون ارتقا ادامه می‌دهند)")

    try:
        me = await bot.get_me()
    except TelegramNotFound as exc:
        hint = (
            "BOT_TOKEN نامعتبر است (Telegram 404). "
            "توکن را از @BotFather بگیر، در .env.prod فقط یک خط BOT_TOKEN= بگذار، "
            "بدون کوتیشن و فاصله اضافه. PROXY را خالی کن اگر لازم نیست."
        )
        raise RuntimeError(hint) from exc
    logger.info("بات آماده است: @%s", me.username)

    # ─── Scheduler ──────────────────────────────────────────────────────────
    import functools
    from django.db import close_old_connections
    from asgiref.sync import sync_to_async

    def _with_db(async_fn):
        @functools.wraps(async_fn)
        async def _wrapper(*args, **kwargs):
            await sync_to_async(close_old_connections)()
            try:
                return await async_fn(*args, **kwargs)
            finally:
                await sync_to_async(close_old_connections)()
        return _wrapper

    scheduler = AsyncIOScheduler(timezone="Asia/Tehran")
    scheduler.add_job(
        _with_db(send_scheduled_logic),
        "cron",
        minute="*",
        second=0,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=50,
        args=[bot],
        id="scheduled_messages",
    )
    scheduler.add_job(
        _with_db(send_auto_backup),
        "interval",
        hours=3,
        max_instances=1,
        args=[bot],
        id="db_backup_3h",
        coalesce=True,
        misfire_grace_time=3600,
    )

    async def _settle_challenges_job():
        from bot.challenges import settle_due_challenges
        try:
            await settle_due_challenges(bot)
        except Exception as exc:
            logger.exception("challenge settle job: %s", exc)

    async def _challenge_start_job():
        from bot.challenges import notify_due_challenge_starts
        try:
            await notify_due_challenge_starts(bot)
        except Exception as exc:
            logger.exception("challenge start job: %s", exc)

    async def _challenge_end_warning_job():
        from bot.challenges import notify_challenge_end_warnings
        try:
            await notify_challenge_end_warnings(bot)
        except Exception as exc:
            logger.exception("challenge end warning job: %s", exc)

    scheduler.add_job(
        _with_db(_settle_challenges_job),
        "interval",
        minutes=1,
        max_instances=1,
        id="challenge_settle",
    )
    scheduler.add_job(
        _with_db(_challenge_start_job),
        "interval",
        seconds=5,
        max_instances=1,
        id="challenge_start_announce",
    )
    scheduler.add_job(
        _with_db(_challenge_end_warning_job),
        "interval",
        seconds=5,
        max_instances=1,
        id="challenge_end_warning",
    )

    from bot.midnight_stats import broadcast_midnight_stats, broadcast_midnight_warning

    # هشدار ۲۳:۵۹ — بدون sleep (آمار job جداست)
    scheduler.add_job(
        _with_db(broadcast_midnight_warning),
        "cron",
        hour=23,
        minute=59,
        second=0,
        args=[bot],
        id="midnight_warn",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=90,
    )
    # آمار + جوایز دقیقاً ۰۰:۰۰
    scheduler.add_job(
        _with_db(broadcast_midnight_stats),
        "cron",
        hour=0,
        minute=0,
        second=0,
        args=[bot],
        id="midnight_stats",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=600,
    )
    # اگر ۰۰:۰۰ از دست رفت
    scheduler.add_job(
        _with_db(broadcast_midnight_stats),
        "cron",
        hour=0,
        minute=1,
        second=0,
        args=[bot],
        id="midnight_stats_fallback",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=600,
    )

    async def _weekly_league_reset_job():
        from bot.league import weekly_league_reset_job
        try:
            await weekly_league_reset_job(bot)
        except Exception as exc:
            logger.exception("weekly league reset job: %s", exc)

    scheduler.add_job(
        _with_db(_weekly_league_reset_job),
        "cron",
        day_of_week="sat",
        hour=0,
        minute=0,
        second=20,
        id="weekly_league_reset",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    # فیچرهای پورت‌شده از روبیکا: کوئیز، ماموریت، صف‌ها — هر دقیقه
    from bot.handlers.rubika_port import minute_tick as _rubika_port_tick
    scheduler.add_job(
        _with_db(_rubika_port_tick),
        "cron",
        second=5,
        args=[bot],
        id="rubika_port_tick",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=50,
    )
    scheduler.start()
    try:
        from bot.handlers.rubika_port import startup as _rubika_port_startup
        await sync_to_async(close_old_connections)()
        await _rubika_port_startup(bot)
    except Exception:
        logger.exception("rubika_port startup failed")
    finally:
        await sync_to_async(close_old_connections)()
    from bot.backup_schedule import set_scheduler
    set_scheduler(scheduler)
    try:
        from bot.challenges import resume_precise_challenge_settles
        await sync_to_async(close_old_connections)()
        await resume_precise_challenge_settles(bot)
    except Exception:
        logger.exception("resume precise challenge settles failed")
    finally:
        await sync_to_async(close_old_connections)()
    logger.info(
        "Scheduler فعال شد (پیام زمان‌بندی‌شده هر ۱ دقیقه · بکاپ هر ۳ ساعت · "
        "هشدار پایان چالش · آمار نیمه‌شب)"
    )
    # ────────────────────────────────────────────────────────────────────────

    return bot, dp


async def run_polling():
    bot, dp = await _build_bot_dp()
    logger.info("حالت: Polling")
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await bot.session.close()


def _resolve_webhook_ip(webhook_url: str) -> str | None:
    """IPv4ِ دامنه‌ی وب‌هوک از DNSِ خودِ سرور (برای وقتی DNSِ تلگرام دامنه را پیدا نمی‌کند)."""
    import socket
    from urllib.parse import urlparse
    host = urlparse(webhook_url).hostname
    if not host:
        return None
    try:
        return socket.getaddrinfo(host, 443, socket.AF_INET)[0][4][0]
    except Exception:
        return None


async def _set_webhook_resilient(bot, dp, webhook_url: str) -> None:
    """
    ثبتِ وب‌هوک بدون اینکه خطای تلگرام ربات را از کار بیندازد.
    ۲۰۲۶-۱۲-۲۱: تلگرام دامنه‌ی .ir را resolve نمی‌کرد («Failed to resolve host») و ربات در
    حلقه‌ی ری‌استارت افتاد. حالا: WEBHOOK_IP (یا IPِ resolve‌شده‌ی محلی) با ip_address فرستاده
    می‌شود تا تلگرام به DNS نیاز نداشته باشد؛ اگر باز هم خطا داد، فقط لاگ و سرور بالا می‌ماند
    (وب‌هوکِ قبلیِ ثبت‌شده همچنان کار می‌کند).
    """
    kwargs = dict(
        url=webhook_url,
        secret_token=WEBHOOK_SECRET or None,
        allowed_updates=dp.resolve_used_update_types(),
        drop_pending_updates=True,
    )
    ip = (os.getenv("WEBHOOK_IP") or "").strip() or None
    for attempt in range(3):
        try:
            await bot.set_webhook(**kwargs, **({"ip_address": ip} if ip else {}))
            if ip:
                logger.info("وب‌هوک با ip_address=%s ثبت شد", ip)
            return
        except Exception as e:
            logger.warning("set_webhook ناموفق (تلاش %d): %s", attempt + 1, e)
            if not ip and "resolve" in str(e).lower():
                ip = _resolve_webhook_ip(webhook_url)
                if ip:
                    continue
            await asyncio.sleep(3)
    logger.error("ثبت وب‌هوک نشد؛ سرور وب‌هوک با تنظیمِ فعلیِ تلگرام بالا می‌ماند.")


async def run_webhook():
    if not WEBHOOK_HOST:
        raise RuntimeError("WEBHOOK_HOST تنظیم نشده.")

    bot, dp = await _build_bot_dp()
    webhook_url = f"{WEBHOOK_HOST.rstrip('/')}{WEBHOOK_PATH}"
    logger.info("حالت: Webhook → %s", webhook_url)

    await _set_webhook_resilient(bot, dp, webhook_url)

    app = web.Application()
    handler = SimpleRequestHandler(
        dispatcher=dp,
        bot=bot,
        secret_token=WEBHOOK_SECRET or None,
    )
    handler.register(app, path=WEBHOOK_PATH)
    setup_application(app, dp, bot=bot)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host="0.0.0.0", port=WEBHOOK_PORT)
    await site.start()
    logger.info("Webhook server در حال اجرا: 0.0.0.0:%d%s", WEBHOOK_PORT, WEBHOOK_PATH)

    try:
        await asyncio.Event().wait()
    finally:
        await bot.delete_webhook()
        await runner.cleanup()
        await bot.session.close()


async def main():
    if USE_POLLING:
        await run_polling()
    else:
        await run_webhook()


if __name__ == "__main__":
    asyncio.run(main())
