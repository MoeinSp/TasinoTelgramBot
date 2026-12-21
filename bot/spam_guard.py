"""
قفل اسپم — «قفل اسپم» / «بازکردن اسپم» (پورت از روبیکا، ۲۰۲۶-۱۲).

دو الگو، هر دو کاملاً در رم (بدون ردیس/دیتابیس روی هر پیام):
  • رگبار:  FLOOD_COUNT پیام در FLOOD_SECONDS ثانیه
  • تکرار:  REPEAT_COUNT بار یک متن یکسان در REPEAT_SECONDS ثانیه

با تخلف: پیام‌های همان رگبار پاک می‌شوند و «یک» اخطار قفل ثبت می‌شود (از
مسیر معمول handle_violation → سقف اخطار → اخراج). تا COOLDOWN ثانیه بعد
پیام‌های بعدیِ همان رگبار فقط بی‌صدا پاک می‌شوند تا ۷ پیام = ۷ اخطار نشود.

معاف‌ها: مالک/ادمین/ویژه، و بازیکنی که همین الان در این گروه بازی فعال دارد
(«تاس تاس تاس» اسپم نیست).
"""
from __future__ import annotations

import asyncio
import os
import time
from collections import deque

FLOOD_COUNT = int(os.getenv("SPAM_FLOOD_COUNT", "7"))
FLOOD_SECONDS = float(os.getenv("SPAM_FLOOD_SECONDS", "4"))
REPEAT_COUNT = int(os.getenv("SPAM_REPEAT_COUNT", "4"))
REPEAT_SECONDS = float(os.getenv("SPAM_REPEAT_SECONDS", "20"))
COOLDOWN_SECONDS = float(os.getenv("SPAM_COOLDOWN_SECONDS", "15"))

_HISTORY_SECONDS = max(FLOOD_SECONDS, REPEAT_SECONDS)
_MAX_TRACKED = 50_000
_PRUNE_EVERY = 2_000

# (chat, user) → deque[(ts, normalized_text, message_id)]
_windows: dict[tuple[str, str], deque] = {}
# (chat, user) → پایان دوره‌ی «فقط پاک کن»
_cooldown: dict[tuple[str, str], float] = {}
_calls = 0

OK, VIOLATION, SILENT_DELETE = "ok", "violation", "silent_delete"


def _norm(text) -> str:
    return " ".join(str(text or "").split())[:200]


def _prune(now: float) -> None:
    dead = [k for k, dq in _windows.items() if not dq or now - dq[-1][0] > _HISTORY_SECONDS]
    for k in dead:
        _windows.pop(k, None)
    for k in [k for k, until in _cooldown.items() if until <= now]:
        _cooldown.pop(k, None)
    if len(_windows) > _MAX_TRACKED:
        _windows.clear()


def observe(chat_id, user_id, text, message_id, now: float | None = None) -> tuple[str, list]:
    """
    ثبت یک پیام و قضاوت. خروجی: (وضعیت، شناسه‌ی پیام‌های رگبار برای حذف)
    خالص و سینک — هیچ I/O ندارد، پس تست‌پذیر و ارزان است.
    """
    global _calls
    now = time.monotonic() if now is None else now
    key = (str(chat_id), str(user_id))

    _calls += 1
    if _calls % _PRUNE_EVERY == 0:
        _prune(now)

    if _cooldown.get(key, 0) > now:
        _cooldown[key] = now + COOLDOWN_SECONDS      # رگبار ادامه دارد → تمدید
        return SILENT_DELETE, [message_id] if message_id else []

    dq = _windows.get(key)
    if dq is None:
        dq = _windows[key] = deque(maxlen=max(FLOOD_COUNT, REPEAT_COUNT) * 2)
    while dq and now - dq[0][0] > _HISTORY_SECONDS:
        dq.popleft()
    norm = _norm(text)
    dq.append((now, norm, message_id))

    recent = [e for e in dq if now - e[0] <= FLOOD_SECONDS]
    flood = len(recent) >= FLOOD_COUNT

    repeat = False
    if norm:
        same = [e for e in dq if e[1] == norm and now - e[0] <= REPEAT_SECONDS]
        repeat = len(same) >= REPEAT_COUNT

    if not (flood or repeat):
        return OK, []

    burst = [e[2] for e in (recent if flood else same) if e[2]]
    _windows.pop(key, None)
    _cooldown[key] = now + COOLDOWN_SECONDS
    return VIOLATION, burst


def forget(chat_id, user_id) -> None:
    key = (str(chat_id), str(user_id))
    _windows.pop(key, None)
    _cooldown.pop(key, None)


def _in_active_game(chat_id, user_id) -> bool:
    try:
        from bot.dice_game import is_user_involved_in_group_game
        return bool(is_user_involved_in_group_game(int(chat_id), int(user_id)))
    except Exception:
        return False


async def _delete_quietly(bot, chat_id, message_ids) -> None:
    for mid in message_ids:
        try:
            await bot.delete_message(chat_id, int(mid))
        except Exception:
            pass


_bg: set = set()


def _spawn(coro) -> None:
    task = asyncio.get_running_loop().create_task(coro)
    _bg.add(task)
    task.add_done_callback(_bg.discard)


def check(message) -> tuple[str, list]:
    """از message_filter (فرستنده مقام ندارد و قفلِ اسپم روشن است). خروجی مثلِ observe.

    VIOLATION → پیام‌های دیگرِ همین رگبار پس‌زمینه پاک می‌شوند؛ خودِ پیام و اخطار با فراخواننده.
    SILENT_DELETE → فقط همین پیام بی‌صدا پاک شود."""
    chat_id, uid = message.chat.id, message.from_user.id
    status, burst = observe(chat_id, uid, message.text or message.caption, message.message_id)
    if status == OK:
        return OK, []
    if _in_active_game(chat_id, uid):            # «تاس تاس تاس» اسپم نیست
        forget(chat_id, uid)
        return OK, []
    if status == VIOLATION:
        others = [m for m in burst if m and m != message.message_id]
        if others:
            _spawn(_delete_quietly(message.bot, chat_id, others))
    return status, burst
