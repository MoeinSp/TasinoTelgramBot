"""«مالک خاموش / مالک روشن» — مخفی کردنِ اینکه مالکِ گروه کیست (پورت از روبیکا، ۲۰۲۶-۱۲).

وقتی خاموش است، ربات در خودِ گروه هیچ‌جا مالک را نشان نمی‌دهد:
  • جوابِ «مالک» و «همگام‌سازی»
  • «لیست ادمین» (مالک مثلِ یک ادمین در لیست می‌آید)
  • مقام در آمار/مشخصاتِ کاربر و پیامِ «در حال حاضر … است» (مالک = ادمین)
  • عنوانِ «مالک گروه» بالای شماره کارت
دسترسی‌های مالک و گزارش‌های پیوی عوض نمی‌شود. فقط مالک (و سازنده‌ی ربات) تغییرش می‌دهد.

مسیرِ داغ بدونِ کوئری: مجموعه‌ی گروه‌های مخفی در رم است (چند ردیف) و هر دقیقه تازه می‌شود.
"""
from __future__ import annotations

from asgiref.sync import sync_to_async

from bot import rewards_common as rc

COMMANDS_OFF = ("مالک خاموش", "مالک مخفی")
COMMANDS_ON = ("مالک روشن", "مالک نمایش")
OWNER_ONLY_TEXT = "⛔️ این دستور فقط برای مالک گروه است."
HIDDEN_TEXT = ("🙈 نمایش مالک خاموش شد.\n"
               "از این پس ربات در این گروه نشان نمی‌دهد مالک کیست.\n"
               "برای برگرداندن: <code>مالک روشن</code>")
SHOWN_TEXT = "👑 نمایش مالک روشن شد."
HIDDEN_INFO_TEXT = "🙈 مالکِ این گروه نمایش داده نمی‌شود."

_HIDDEN: set[int] = set()


def is_hidden(chat_id) -> bool:
    try:
        return bool(_HIDDEN) and int(chat_id) in _HIDDEN
    except (TypeError, ValueError):
        return False


def owner_word(chat_id, own: bool, adm: bool = False, vip: bool = False, default: str = "عضو") -> str:
    """«مالک»/«ادمین»/«عضو ویژه» — مالکِ مخفی «ادمین» نشان داده می‌شود."""
    if own:
        return "ادمین" if is_hidden(chat_id) else "مالک"
    if adm:
        return "ادمین"
    if vip:
        return "عضو ویژه"
    return default


def _load_sync() -> set[int]:
    from account.models import TelegramGroup
    return set(TelegramGroup.objects.filter(owner_hidden=True).values_list("telegram_chat_id", flat=True))


async def load(bot=None) -> None:
    rows = await sync_to_async(_load_sync)()
    _HIDDEN.clear()
    _HIDDEN.update(int(c) for c in rows)


def parse_command(text) -> bool | None:
    t = " ".join((text or "").split())
    if t in COMMANDS_OFF:
        return True
    if t in COMMANDS_ON:
        return False
    return None


def is_command(text) -> bool:
    return parse_command(text) is not None


async def handle(message) -> bool:
    hidden = parse_command(message.text)
    if hidden is None:
        return False
    cid, uid = int(message.chat.id), int(message.from_user.id)
    if not await rc.is_owner(cid, uid):
        await rc.reply(message, OWNER_ONLY_TEXT)
        return True
    n = await sync_to_async(rc.group_update_sync)(cid, owner_hidden=bool(hidden))
    if not n:
        await rc.reply(message, "⚠️ این گروه هنوز ثبت نشده؛ یک بار «همگام‌سازی» بزنید.")
        return True
    if hidden:
        _HIDDEN.add(cid)
    else:
        _HIDDEN.discard(cid)
    await rc.reply(message, HIDDEN_TEXT if hidden else SHOWN_TEXT)
    return True
