"""
مسابقه‌ی پنالتی/دارت/بولینگ/… در گروه — ورودیِ دستورها (پورت از روبیکا).

  «پنالتی 2 100 [فیکس|اضافه]»  → شروعِ مسابقه با همان مسیرِ «شروع 2 100» (kind=penalty)
  «پنالتی» / «پنالتی 3»       → پرتاب، فقط وقتی مسابقه‌ی همین بازی فعال است؛ وگرنه همان
                                 بازیِ سرگرمیِ قبلی (bot/handlers/games.py) جواب می‌دهد
  «شروع دارت روشن/خاموش/وضعیت» → کلیدِ سراسری (فقط سازنده)؛ «شروع بازی ها» → فهرست

پرتاب‌ها و پیام‌های همان مسابقه با game_kinds.KindBot محلی می‌شوند («تاس» → «ضربه»، 🎲 → ⚽).
"""
from __future__ import annotations

import logging

from asgiref.sync import sync_to_async

from bot import cache
from bot import game_kinds as gk
from bot.rewards_common import is_creator, reply

logger = logging.getLogger(__name__)


def _active_kind(chat_id: int) -> str | None:
    """نوعِ مسابقه‌ی فعالِ گروه (ثبت‌نام/انتخابِ راند/در حالِ بازی) یا None."""
    from bot.dice_game import WAITING_ROUNDS, get_game
    game = get_game(chat_id)
    if game and game.get("status") in ("waiting", "playing"):
        return gk.kind_of_game(game)
    if chat_id in WAITING_ROUNDS and game:
        return gk.kind_of_game(game)
    return None


def is_command(text: str) -> bool:
    t = (text or "").strip()
    if not t or len(t) > 60:
        return False
    return (gk.parse_toggle_command(t) is not None or gk.parse_command(t) is not None
            or gk.parse_ties_command(t) is not None)


async def handle(message) -> bool:
    text = message.text or ""
    chat_id, user_id = int(message.chat.id), int(message.from_user.id)

    tog = gk.parse_toggle_command(text)
    if tog is not None:
        return await _handle_toggle(message, tog)

    ties = gk.parse_ties_command(text)
    if ties is not None:
        return await _handle_ties(message, ties)

    parsed = gk.parse_command(text)
    if not parsed:
        return False
    kind = parsed["kind"]

    if parsed["action"] == "throw":
        if _active_kind(chat_id) != kind:
            return False                      # بازیِ سرگرمیِ تک‌پرتاب (games.py)
        await kind_throw(message, message.bot, kind, int(parsed["count"]))
        return True

    from bot.cache_manager import is_admin, is_owner
    privileged = is_creator(user_id) or is_owner(chat_id, user_id) or is_admin(chat_id, user_id)

    if parsed["action"] == "pv_only":
        k = gk.get(kind)
        await reply(message, f"{k.emoji} {k.title} فقط به‌صورت مسابقه‌ی پیوی است.\n"
                             f"روی پیام حریف ریپلای کنید: <code>{k.keyword} 100 پیوی</code>")
        return True

    if parsed["action"] == "start_pv":
        # مسابقه‌ی پیوی برای همه‌ی اعضاست (مثلِ «شروع 100 پیوی»)؛ خاموش بودنِ بازی را به همه بگو
        if not gk.is_enabled(kind):
            await reply(message, gk.off_message(kind))
            return True
        from bot.handlers.main_group import cmd_start_pv_duel
        await cmd_start_pv_duel(message, message.bot, kind=kind, text_override=gk.start_text_as_dice(parsed))
        return True

    # start
    if not gk.is_enabled(kind):
        if privileged:
            await reply(message, gk.off_message(kind))
        return True
    from bot.handlers.main_group import cmd_start_game
    await cmd_start_game(message, message.bot, kind=kind, text_override=gk.start_text_as_dice(parsed))
    return True


async def _handle_ties(message, action: str) -> bool:
    """«تساوی روشن/خاموش» فقط سازنده؛ «تساوی وضعیت» برای سازنده/مالک/ادمین."""
    from bot.cache_manager import is_admin, is_owner
    chat_id, user_id = int(message.chat.id), int(message.from_user.id)
    creator = is_creator(user_id)
    if action == "status":
        if not (creator or is_owner(chat_id, user_id) or is_admin(chat_id, user_id)):
            return False
        await reply(message, gk.format_ties_status())
        return True
    if not creator:
        if is_owner(chat_id, user_id) or is_admin(chat_id, user_id):
            await reply(message, "⛔️ تساوی را فقط سازنده‌ی ربات روشن/خاموش می‌کند.\n\n" + gk.format_ties_status())
            return True
        return False
    await sync_to_async(gk.set_ties_enabled_sync)(action == "on")
    await reply(message, ("✅ " if action == "on" else "⛔️ ") + gk.format_ties_status())
    return True


async def kind_throw(message, bot, kind: str, count: int) -> None:
    """«پنالتی 3» یا «تاس 3» داخلِ مسابقه‌ی همین بازی → handle_dice با امتیازِ همان بازی."""
    from bot.dice_game import handle_dice
    from bot.helpers import get_group_theme, telegram_emoji_on
    chat_id = int(message.chat.id)
    count = max(1, min(int(count or 1), 1_000_000_000))
    await handle_dice(
        text=gk.throw_text_as_dice(count),
        chat_id=chat_id,
        message_id=message.message_id,
        bot=gk.KindBot.wrap(bot, kind),
        user_id=int(message.from_user.id),
        dice_option_off=chat_id not in cache.DICE_OPTION,
        theme_id=get_group_theme(chat_id),
        telegram_emoji_on=telegram_emoji_on(chat_id),
        kind=kind,
    )


async def kind_native_throw(message, bot, kind: str, value: int) -> None:
    """بازیکن خودش ⚽/🏀/🎯/🎳/🎰 فرستاد — عددِ انیمیشنِ خودِ تلگرام امتیاز است (قابلِ دست‌کاری نیست)."""
    import asyncio
    from bot.dice_game import (
        KIND_NATIVE_WAIT, _handle_game_roll, claim_roll_slots, get_game, register_and_save_dice,
        should_continue,
    )
    mapped = gk.native_points(kind, value)
    if not mapped:
        return
    points, label = mapped
    chat_id, user_id = int(message.chat.id), int(message.from_user.id)
    kbot = gk.KindBot.wrap(bot, kind)
    game = get_game(chat_id)
    if not game or gk.kind_of_game(game) != kind:
        return
    import html as _h
    caption = f"{_h.escape(label)}\n📊 امتیاز: <b>{int(points)}</b>"
    if game.get("status") == "playing":
        claimed, _rem, err = claim_roll_slots(chat_id, user_id, 1)
        if not claimed:
            from bot.dice_game import _game_notice
            await _game_notice(kbot, chat_id, user_id, err, message.message_id)
            return
        await asyncio.sleep(KIND_NATIVE_WAIT)
        await _handle_game_roll(chat_id, user_id, 1, int(points), caption, message.message_id, kbot,
                                slots_claimed=True)
        return
    if game.get("status") == "waiting":
        should_cont, join_note = await should_continue(chat_id, user_id, kbot, message.message_id, "تاس")
        if should_cont != 2:
            return
        await asyncio.sleep(KIND_NATIVE_WAIT)
        try:
            await kbot.send_message(chat_id, caption + (join_note or ""), parse_mode="HTML",
                                    reply_to_message_id=message.message_id)
        except Exception:
            pass
        await register_and_save_dice(chat_id, user_id, int(points), kbot, message.message_id)


async def _handle_toggle(message, tog: dict) -> bool:
    chat_id, user_id = int(message.chat.id), int(message.from_user.id)
    from bot.cache_manager import is_admin, is_owner
    if tog["kind"] is None:
        if is_creator(user_id) or is_owner(chat_id, user_id) or is_admin(chat_id, user_id):
            await reply(message, gk.format_enabled_status())
            return True
        return False
    if not is_creator(user_id):
        return True                         # فقط سازنده؛ برای بقیه بی‌صدا
    kind = tog["kind"]
    k = gk.get(kind)
    if tog["on"] is None:
        state = "🟢 روشن" if gk.is_enabled(kind) else "🔴 خاموش"
        await reply(message, f"{k.emoji} مسابقه‌ی {k.title}: {state}")
        return True
    await sync_to_async(gk.set_enabled_sync)(kind, bool(tog["on"]))
    if tog["on"]:
        await reply(message, f"✅ مسابقه‌ی {k.title} {k.emoji} در همه‌ی گروه‌ها روشن شد.\n"
                             f"شروع: <code>{k.keyword} 2 100</code> · پرتاب: <code>{k.keyword}</code> "
                             f"یا <code>{k.keyword} 5</code>")
    else:
        await reply(message, f"⛔️ مسابقه‌ی {k.title} خاموش شد. مسابقه‌های در جریان تمام می‌شوند؛ "
                             "مسابقه‌ی تازه ساخته نمی‌شود.")
    return True


async def refresh(bot=None) -> None:
    await sync_to_async(gk.refresh_enabled_cache)()
