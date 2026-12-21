"""«حداقل گروه» — حداقل مبلغِ مسابقه‌ی گروهی؛ فقط مالکِ گروه (پورت از روبیکا، ۲۰۲۶-۱۲).

«حداقل گروه 150»: هر مسابقه‌ی گروهی با مبلغِ کمتر یا رایگان در این گروه شروع نمی‌شود.
«حداقل گروه» وضعیت · «حداقل گروه خاموش» برداشتن.
«حداقل پیوی …» از قبل بود؛ مثلِ روبیکا حالا آن هم فقط دستِ مالک است (ادمین نه).
"""
from __future__ import annotations

import time

from asgiref.sync import sync_to_async

from bot import rewards_common as rc

GLOBAL_MIN_BET = 5
_TTL = 60.0
PREFIX = "حداقل گروه"
OWNER_ONLY_TEXT = "⛔️ فقط مالک گروه می‌تواند حداقل مبلغ بازی را تعیین کند."

_cache: dict[int, tuple[float, int]] = {}


def _load_sync(cid: int) -> int:
    from account.models import TelegramGroup
    return int(TelegramGroup.objects.filter(telegram_chat_id=cid).values_list("min_group_bet", flat=True).first() or 0)


async def get_min_group_bet(chat_id) -> int:
    cid = int(chat_id)
    hit = _cache.get(cid)
    now = time.monotonic()
    if hit and now - hit[0] < _TTL:
        return hit[1]
    val = await sync_to_async(_load_sync)(cid)
    _cache[cid] = (now, val)
    return val


async def set_min_group_bet(chat_id, amount: int) -> int | None:
    cid = int(chat_id)
    amount = max(0, int(amount))
    n = await sync_to_async(rc.group_update_sync)(cid, min_group_bet=amount)
    _cache.pop(cid, None)
    return amount if n else None


def parse_min_command(text: str, prefix: str = PREFIX) -> tuple[str, int] | None:
    t = " ".join((text or "").split())
    if t != prefix and not t.startswith(prefix + " "):
        return None
    rest = t[len(prefix):].strip()
    if not rest:
        return ("show", 0)
    if rest in ("خاموش", "off", "حذف", "0", "۰"):
        return ("off", 0)
    raw = rest.replace(",", "").replace("٬", "").translate(
        str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    if raw.isdigit() and int(raw) > 0:
        return ("set", int(raw))
    return None


def is_command(text) -> bool:
    t = " ".join((text or "").split())
    return t == PREFIX or t.startswith(PREFIX + " ")


def format_group_min_denial(minimum: int, amount: int) -> str:
    return (f"❌ حداقل مبلغ بازی در این گروه <code>{minimum:,}</code> سکه است.\n"
            f"💰 مبلغ وارد شده: <code>{amount:,}</code> سکه\n\n"
            f"مثال: <code>شروع 2 {minimum}</code>")


def format_group_min_free_denial(minimum: int) -> str:
    return (f"❌ در این گروه حداقل مبلغ بازی <code>{minimum:,}</code> سکه است؛ بازی رایگان مجاز نیست.\n\n"
            f"مثال: <code>شروع 2 {minimum}</code>")


def format_min_status(title: str, current: int, command: str) -> str:
    if current <= 0:
        return (f"📌 {title}\n━━━━━━━━━━━━━━━━━━\n"
                f"❌ غیرفعال (حداقل سراسری: <code>{GLOBAL_MIN_BET:,}</code> سکه)\n\n"
                f"تنظیم: <code>{command} 150</code>\nخاموش: <code>{command} خاموش</code>")
    return (f"📌 {title}\n━━━━━━━━━━━━━━━━━━\n✅ <code>{current:,}</code> سکه\n\n"
            f"تغییر: <code>{command} 200</code>\nخاموش: <code>{command} خاموش</code>")


async def check_group_start(chat_id, amount: int, has_bet: bool) -> str | None:
    """متنِ رد یا None. برای «شروع N [مبلغ]»."""
    minimum = await get_min_group_bet(chat_id)
    if minimum <= 0:
        return None
    if not has_bet or amount <= 0:
        return format_group_min_free_denial(minimum)
    if amount < minimum:
        return format_group_min_denial(minimum, amount)
    return None


async def handle(message) -> bool:
    parsed = parse_min_command(message.text)
    if parsed is None:
        if is_command(message.text):
            await rc.reply(message, "❌ مبلغ نامعتبر است.\nمثال: <code>حداقل گروه 150</code>")
            return True
        return False
    cid, uid = int(message.chat.id), int(message.from_user.id)
    action, amount = parsed
    if action == "show":
        from bot.cache_manager import is_admin
        if not (await rc.is_owner(cid, uid) or is_admin(cid, uid)):
            return True
        cur = await get_min_group_bet(cid)
        await rc.reply(message, format_min_status("حداقل مسابقه گروهی", cur, PREFIX))
        return True
    if not await rc.is_owner(cid, uid):
        await rc.reply(message, OWNER_ONLY_TEXT)
        return True
    if action == "set" and amount < GLOBAL_MIN_BET:
        await rc.reply(message, f"❌ حداقل مقدار <code>{GLOBAL_MIN_BET}</code> سکه است.")
        return True
    saved = await set_min_group_bet(cid, amount if action == "set" else 0)
    if saved is None:
        await rc.reply(message, "⚠️ این گروه هنوز ثبت نشده؛ یک بار «همگام‌سازی» بزنید.")
        return True
    if saved:
        await rc.reply(message, f"✅ حداقل مبلغ مسابقه‌ی گروهی: <code>{saved:,}</code> سکه\n"
                                "بازیِ رایگان یا کمتر از این مبلغ در این گروه شروع نمی‌شود.")
    else:
        await rc.reply(message, "✅ حداقل مسابقه‌ی گروهی برداشته شد.\n"
                                f"فقط حداقل سراسری (<code>{GLOBAL_MIN_BET}</code> سکه) اعمال می‌شود.")
    return True
