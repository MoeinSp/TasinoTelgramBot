"""روترِ فیچرهای پورت‌شده از باتِ روبیکا (۲۰۲۶-۱۲).

هر ماژول یک `is_command(text)` سریع (بدونِ کوئری) و یک `handle(message) -> bool` دارد.
فیلترِ روتر فقط پیام‌هایی را می‌گیرد که دست‌کم یکی از ماژول‌ها «شاید مالِ من» بداند؛ اگر
هیچ‌کدام واقعاً جواب نداد SkipHandler بالا می‌رود تا پیام به روترهای بعدی برسد (هیچ دستورِ
قدیمی‌ای قورت داده نمی‌شود).
"""
from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.types import CallbackQuery, Message

from bot import (
    activity_rewards,
    battle_pets,
    cancel_all_games,
    daily_active_tracker,
    daily_rewards,
    game_min_bet,
    game_notes,
    global_ban,
    group_block,
    group_move,
    live_game_lock,
    multiplier_dice,
    owner_privacy,
    roulette,
    slowlog,
)
from bot import game_kinds_group
from bot import league as _league
from bot.rewards_common import GROUP_TYPES

logger = logging.getLogger(__name__)
# گروه: بعد از filter_router (قفل/فیلتر رعایت شود) · پیوی و callback: قبل از private_router
router = Router(name="rubika_port_group")
pv_router = Router(name="rubika_port_pv")


def _group_off(chat_id) -> bool:
    from bot import cache
    return chat_id in cache.OFF_GROUP

# (is_command, handle) به ترتیبِ اولویت
_GROUP_MODULES = [
    (global_ban.is_command, global_ban.handle),
    (group_block.is_command, group_block.handle),
    (cancel_all_games.is_command, cancel_all_games.handle),
    (group_move.is_command, group_move.handle),
    (live_game_lock.is_command, live_game_lock.handle),
    (owner_privacy.is_command, owner_privacy.handle),
    (game_min_bet.is_command, game_min_bet.handle),
    (_league.is_league_settings_text, _league.handle_league_settings_message),
    (game_kinds_group.is_command, game_kinds_group.handle),
    (multiplier_dice.is_group_command, multiplier_dice.handle_group),
    (roulette.is_command, roulette.handle),
    (daily_rewards.is_command, daily_rewards.handle),
    (battle_pets.is_command, battle_pets.handle),
    (activity_rewards.is_command, activity_rewards.handle),
]


def register_group_module(is_command, handle, *, first: bool = False) -> None:
    """ماژول‌های بعدی (بن سراسری، اخطار، لغو بازی‌ها و …) خودشان را این‌جا ثبت می‌کنند."""
    item = (is_command, handle)
    if item in _GROUP_MODULES:
        return
    if first:
        _GROUP_MODULES.insert(0, item)
    else:
        _GROUP_MODULES.append(item)


def _group_wants(message: Message) -> bool:
    text = message.text
    if not text or message.from_user is None or message.from_user.is_bot or _group_off(message.chat.id):
        return False
    for is_cmd, _h in _GROUP_MODULES:
        try:
            if is_cmd(text):
                return True
        except Exception:
            continue
    return False


@router.message(F.chat.type.in_(GROUP_TYPES), F.text, F.func(_group_wants))
async def group_commands(message: Message):
    text = message.text or ""
    for is_cmd, handle in list(_GROUP_MODULES):
        try:
            if not is_cmd(text):
                continue
            if await handle(message):
                return
        except SkipHandler:
            raise
        except Exception:
            logger.exception("rubika_port group handler failed: %s", getattr(handle, "__module__", handle))
            return
    raise SkipHandler()


# (wants(message), handle(message)) — پیوی
_PV_MODULES = [
    (global_ban.wants_pv, global_ban.handle_pv),
    (group_block.wants_pv, group_block.handle_pv),
    (daily_active_tracker.wants_pv, daily_active_tracker.handle_pv),
    (slowlog.wants_pv, slowlog.handle_pv),
    (cancel_all_games.wants_pv, cancel_all_games.handle_pv),
    (multiplier_dice.wants_pv_text, multiplier_dice.handle_pv),
]


def register_pv_module(wants, handle) -> None:
    if (wants, handle) not in _PV_MODULES:
        _PV_MODULES.append((wants, handle))


def _pv_wants(message: Message) -> bool:
    if message.from_user is None or message.from_user.is_bot:
        return False
    for wants, _h in _PV_MODULES:
        try:
            if wants(message):
                return True
        except Exception:
            continue
    return False


@pv_router.message(F.chat.type == "private", F.text, F.func(_pv_wants))
async def pv_commands(message: Message):
    for wants, handle in list(_PV_MODULES):
        try:
            if not wants(message):
                continue
            if await handle(message):
                return
        except SkipHandler:
            raise
        except Exception:
            logger.exception("rubika_port pv handler failed: %s", getattr(handle, "__module__", handle))
            return
    raise SkipHandler()


class MigrationMiddleware:
    """گروه → سوپرگروه: شناسه عوض می‌شود؛ همه‌ی داده‌ها خودکار به شناسه‌ی تازه منتقل شود."""

    async def __call__(self, handler, event: Message, data: dict):
        try:
            new_id = getattr(event, "migrate_to_chat_id", None)
            if new_id:
                group_move.spawn_migration(event.bot, int(event.chat.id), int(new_id))
            else:
                old_id = getattr(event, "migrate_from_chat_id", None)
                if old_id:
                    group_move.spawn_migration(event.bot, int(old_id), int(event.chat.id))
        except Exception:
            logger.exception("migration middleware failed")
        return await handler(event, data)


class ActivityMiddleware:
    """outer middleware پیام: شمارشِ فعالیت/ماموریت و جوابِ کوئیز — بدونِ کوئری، بدونِ await.

    بعد از میدلورهای سکوت/خاموشیِ ربات/جوینِ اجباری ثبت می‌شود تا پیامِ کاربرِ ساکت‌شده
    یا جوین‌نکرده شمرده نشود."""

    async def __call__(self, handler, event: Message, data: dict):
        try:
            chat = event.chat
            user = event.from_user
            if user is not None and not user.is_bot:
                from bot.rewards_common import remember_name
                remember_name(user)
                if chat.type in GROUP_TYPES:
                    daily_active_tracker.record(int(chat.id))
                if chat.type in GROUP_TYPES and not _group_off(chat.id):
                    text = event.text or event.caption or ""
                    activity_rewards.on_group_message(event.bot, chat.id, user.id, text, event.message_id)
                    daily_rewards.on_group_message(event.bot, chat.id, user.id, text)
        except Exception:
            logger.exception("activity middleware failed")
        return await handler(event, data)


_TICKS: list = [global_ban.tick, owner_privacy.load, live_game_lock.load, group_block.load, game_notes.sweep,
                _league.custom_league_season_job, game_kinds_group.refresh]


async def startup(bot) -> None:
    """یک بار بعد از بالا آمدنِ ربات: کش‌های رم و بازی‌های نیمه‌کاره."""
    try:
        slowlog.start()
    except Exception:
        logger.exception("slowlog start failed")
    for name, fn in (("owner_privacy", owner_privacy.load), ("live_game_lock", live_game_lock.load),
                     ("group_block", group_block.load),
                     ("game_kinds", game_kinds_group.refresh),
                     ("global_ban", global_ban.process_pending),
                     ("multiplier_restore", multiplier_dice.ensure_restored)):
        try:
            await fn(bot)
        except Exception:
            logger.exception("rubika_port startup %s failed", name)


def register_tick(fn) -> None:
    """fn(bot) هر دقیقه از زمان‌بند صدا زده می‌شود."""
    if fn not in _TICKS:
        _TICKS.append(fn)


async def minute_tick(bot) -> None:
    for name, fn in (("quiz", activity_rewards.quiz_tick), ("quests", lambda b: daily_rewards.tick())):
        try:
            await fn(bot)
        except Exception:
            logger.exception("rubika_port tick %s failed", name)
    for fn in list(_TICKS):
        try:
            await fn(bot)
        except Exception:
            logger.exception("rubika_port tick failed: %s", getattr(fn, "__module__", fn))


_CALLBACKS = {
    "dr": daily_rewards.handle_callback,
    "pet": battle_pets.handle_callback,
    "rl": roulette.handle_callback,
    "mp": multiplier_dice.handle_callback,
    "gmv": group_move.handle_callback,
    "lv": activity_rewards.handle_callback,
}


def register_callback(prefix: str, handler) -> None:
    _CALLBACKS[prefix] = handler


def _cb_prefix(cb: CallbackQuery) -> bool:
    data = cb.data or ""
    return data.split(":", 1)[0] in _CALLBACKS and ":" in data


@pv_router.callback_query(F.func(_cb_prefix))
async def callbacks(cb: CallbackQuery):
    handler = _CALLBACKS.get((cb.data or "").split(":", 1)[0])
    try:
        await handler(cb)
    except Exception:
        logger.exception("rubika_port callback failed data=%s", cb.data)
        try:
            await cb.answer("⚠️ خطا؛ دوباره امتحان کنید.")
        except Exception:
            pass
