"""گروه‌های مسدود‌شده توسط مدیریت (پورت از روبیکا، ۲۰۲۶-۱۲) — فقط سازنده‌ی ربات.

    مسدود گروه [دلیل]                 (در خودِ گروه)
    مسدود گروه -100… [دلیل]           (در پیوی)
    رفع مسدودی گروه [-100…]
    لیست گروه های مسدود

مسدود = ربات در آن گروه به هیچ پیام و دکمه‌ای جواب نمی‌دهد (فقط هر چند دقیقه یک بار اعلانِ
مسدودی) و در پیوی هم با شناسه‌ی آن گروه کار نمی‌کند (پنل/کیف پول). داده‌ها حفظ می‌شود و با
رفعِ مسدودی همه‌چیز برمی‌گردد. با «ربات خاموش» مالک فرق دارد: مالک نمی‌تواند برش دارد.
مسیرِ داغ بدونِ کوئری: مجموعه‌ی مسدودها در رم و هر دقیقه از دیتابیس تازه می‌شود.
"""
from __future__ import annotations

import logging
import time

from asgiref.sync import sync_to_async

from bot import rewards_common as rc

logger = logging.getLogger(__name__)

NOTICE_EVERY_SEC = 600
DEFAULT_NOTE = "مسدود شده توسط مدیریت"
CMD_BLOCK = "مسدود گروه"
CMD_UNBLOCK = ("رفع مسدودی گروه", "رفع مسدود گروه", "آزاد کردن گروه")
CMD_LIST = ("لیست گروه های مسدود", "لیست گروههای مسدود", "گروه های مسدود")

_BLOCKED: dict[int, str] = {}
_last_notice: dict[int, float] = {}


def is_blocked(chat_id) -> bool:
    if not _BLOCKED:
        return False
    try:
        return int(chat_id) in _BLOCKED
    except (TypeError, ValueError):
        return False


def notice_text(chat_id) -> str:
    note = _BLOCKED.get(int(chat_id)) or ""
    return ("⛔ ربات در این گروه مسدود شده است.\n\n"
            + (f"📌 {rc.esc(note)}\n" if note and note != DEFAULT_NOTE else "")
            + "ربات در گروه و پیوی با شناسه‌ی این گروه کار نمی‌کند.\n"
              "داده‌های گروه حفظ شده و پس از رفع مسدودیت دوباره فعال می‌شود.")


def _load_sync() -> dict[int, str]:
    from account.models import TelegramGroup
    return {int(c): (n or DEFAULT_NOTE) for c, n in
            TelegramGroup.objects.filter(admin_blocked=True).values_list("telegram_chat_id", "admin_block_note")}


async def load(bot=None) -> None:
    rows = await sync_to_async(_load_sync)()
    _BLOCKED.clear()
    _BLOCKED.update(rows)


def _forget_pv_sessions(chat_id: int) -> None:
    from bot import cache as bot_cache
    for uid, gid in list(bot_cache.PV_PANEL_GROUP.items()):
        if gid == chat_id:
            bot_cache.PV_PANEL_GROUP.pop(uid, None)
    try:
        from bot import pv_finance_panel
        for uid, gid in list(pv_finance_panel._sessions.items()):
            if gid == chat_id:
                pv_finance_panel._sessions.pop(uid, None)
    except Exception:
        pass


def _set_sync(chat_id: int, blocked: bool, note: str = "") -> tuple[int, str]:
    from account.models import TelegramGroup
    n = TelegramGroup.objects.filter(telegram_chat_id=chat_id).update(
        admin_blocked=bool(blocked), admin_block_note=(note or "")[:300] if blocked else "")
    name = TelegramGroup.objects.filter(telegram_chat_id=chat_id).values_list("name", flat=True).first() or ""
    return n, name


def _list_sync() -> list[tuple[int, str, str]]:
    from account.models import TelegramGroup
    return list(TelegramGroup.objects.filter(admin_blocked=True).order_by("name")
                .values_list("telegram_chat_id", "name", "admin_block_note")[:60])


# ─── middleware ─────────────────────────────────────────────────────────────

class GroupBlockMiddleware:
    """پیام/دکمه در گروهِ مسدود → به هیچ هندلری نمی‌رسد (سازنده معاف)."""

    async def __call__(self, handler, event, data):
        if not _BLOCKED:
            return await handler(event, data)
        try:
            msg = getattr(event, "message", None) if hasattr(event, "data") else event
            chat = getattr(msg, "chat", None)
            user = getattr(event, "from_user", None)
            if chat is not None and chat.type in rc.GROUP_TYPES and int(chat.id) in _BLOCKED \
                    and not (user is not None and rc.is_creator(user.id)):
                cid = int(chat.id)
                if hasattr(event, "data"):                      # CallbackQuery
                    try:
                        await event.answer("⛔ ربات در این گروه مسدود شده است.", show_alert=True)
                    except Exception:
                        pass
                    return None
                if getattr(event, "text", None):
                    now = time.monotonic()
                    if now - _last_notice.get(cid, -1e9) >= NOTICE_EVERY_SEC:
                        _last_notice[cid] = now
                        await rc.reply(event, notice_text(cid))
                return None
        except Exception:
            logger.exception("group block middleware failed")
        return await handler(event, data)


# ─── دستورها ─────────────────────────────────────────────────────────────────

def _norm(text) -> str:
    return " ".join((text or "").replace("\u200c", " ").translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")).split())


def parse_command(text) -> tuple[str, str] | None:
    t = _norm(text)
    if t in CMD_LIST:
        return "list", ""
    for c in CMD_UNBLOCK:
        if t == c or t.startswith(c + " "):
            return "unblock", t[len(c):].strip()
    if t == CMD_BLOCK or t.startswith(CMD_BLOCK + " "):
        return "block", t[len(CMD_BLOCK):].strip()
    return None


def is_command(text) -> bool:
    return parse_command(text) is not None


def _split(arg: str) -> tuple[int | None, str]:
    parts = (arg or "").replace("−", "-").split(maxsplit=1)
    if parts and parts[0].lstrip("-").isdigit():
        v = int(parts[0])
        return (v if v < 0 else -v), (parts[1] if len(parts) > 1 else "")
    return None, arg or ""


async def _run(bot, uid: int, action: str, gid: int | None, note: str, reply) -> None:
    if action == "list":
        rows = await sync_to_async(_list_sync)()
        if not rows:
            return await reply("📭 هیچ گروهی مسدود نیست.")
        lines = ["⛔ <b>گروه‌های مسدود</b>", "━━━━━━━━━━━━━━"]
        for cid, name, nt in rows:
            lines.append(f"• {rc.esc(name or '—')} — <code>{cid}</code>" + (f"\n   📌 {rc.esc(nt)}" if nt else ""))
        lines.append("\nرفع: <code>رفع مسدودی گروه -100…</code>")
        return await reply("\n".join(lines))
    if gid is None:
        return await reply("⚠️ شناسه‌ی گروه را بنویسید: <code>مسدود گروه -100… دلیل</code>")
    blocked = action == "block"
    n, name = await sync_to_async(_set_sync)(gid, blocked, note or DEFAULT_NOTE)
    if not n:
        return await reply("❌ این گروه روی ربات ثبت نشده.")
    if blocked:
        _BLOCKED[gid] = note or DEFAULT_NOTE
        _forget_pv_sessions(gid)
        await reply(f"⛔ گروه «{rc.esc(name or str(gid))}» مسدود شد.\n🆔 <code>{gid}</code>"
                    + (f"\n📌 {rc.esc(note)}" if note else ""))
    else:
        _BLOCKED.pop(gid, None)
        _last_notice.pop(gid, None)
        await reply(f"✅ مسدودیِ گروه «{rc.esc(name or str(gid))}» برداشته شد.\n🆔 <code>{gid}</code>")


async def handle(message) -> bool:
    """در گروه — فقط سازنده (برای بقیه وجود ندارد)."""
    parsed = parse_command(message.text)
    uid = int(message.from_user.id)
    if not parsed or not rc.is_creator(uid):
        return False
    action, arg = parsed
    gid, note = _split(arg)
    if action != "list" and gid is None:
        gid, note = int(message.chat.id), arg

    async def reply(text):
        await rc.reply(message, text)

    await _run(message.bot, uid, action, gid, note, reply)
    return True


def wants_pv(message) -> bool:
    u = message.from_user
    return bool(u and rc.is_creator(u.id) and is_command(message.text))


async def handle_pv(message) -> bool:
    parsed = parse_command(message.text)
    uid = int(message.from_user.id)
    if not parsed or not rc.is_creator(uid):
        return False
    action, arg = parsed
    gid, note = _split(arg)

    async def reply(text):
        await rc.reply(message, text)

    await _run(message.bot, uid, action, gid, note, reply)
    return True
