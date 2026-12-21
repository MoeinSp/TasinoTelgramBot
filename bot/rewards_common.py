"""هِلپرهای مشترکِ فیچرهای پورت‌شده از باتِ روبیکا (۲۰۲۶-۱۲).

جوایز فعالیت/کوئیز، جایزه روزانه/ماموریت، پت جنگی، گردونه، تاس ضریبی، بن سراسری و …
همه از این‌ها استفاده می‌کنند تا رفتارشان یکدست باشد:

  • زمان: روزِ تهران (day_key)
  • متن: یکسان‌سازیِ حروف/ارقامِ فارسی و عربی (normalize)
  • دسترسی: مالکِ گروه یا سازنده‌ی ربات (is_owner)
  • منشن: لقب ← نامِ کش‌شده از پیام‌ها ← API ← آیدی (mention / mentions)
  • پول: واریز/برداشت داخلِ تراکنشِ اتمیک با ثبت WalletTransaction (pay_locked / charge_locked)
"""
from __future__ import annotations

import html
import logging
import re
import time
from datetime import datetime, timedelta, timezone

from asgiref.sync import sync_to_async

logger = logging.getLogger(__name__)

TEHRAN = timezone(timedelta(hours=3, minutes=30))
GROUP_TYPES = ("group", "supergroup")


# ─── زمان ────────────────────────────────────────────────────────────────────

def now_tehran() -> datetime:
    return datetime.now(TEHRAN)


def day_key(now: datetime | None = None) -> str:
    return (now or now_tehran()).astimezone(TEHRAN).strftime("%Y-%m-%d")


def until_midnight_text(now: datetime | None = None) -> str:
    now = (now or now_tehran()).astimezone(TEHRAN)
    nxt = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    s = int((nxt - now).total_seconds())
    return f"{s // 3600} ساعت و {(s % 3600) // 60} دقیقه"


# ─── متن ─────────────────────────────────────────────────────────────────────

_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_NON_WORD = re.compile(r"[^\w\s]", re.UNICODE)


def normalize(text: str) -> str:
    """یکسان‌سازی برای مقایسه‌ی دستور/جواب: ارقام لاتین، «ی/ک» فارسی، بدون علائم و نیم‌فاصله."""
    t = (text or "").translate(_FA_DIGITS)
    t = t.replace("\u200c", " ").replace("\u200b", "").replace("ـ", "")
    t = (t.replace("ي", "ی").replace("ى", "ی").replace("ك", "ک").replace("ة", "ه")
          .replace("أ", "ا").replace("إ", "ا").replace("مأموریت", "ماموریت"))
    t = _NON_WORD.sub(" ", t)
    return " ".join(t.lower().split())


def esc(text) -> str:
    return html.escape(str(text if text is not None else ""))


def bar(cur: int, need: int, width: int = 10) -> str:
    full = 0 if need <= 0 else int(round(max(0, min(cur, need)) / need * width))
    return "▰" * full + "▱" * (width - full)


def progress_bar(cur: int, lo: int, hi: int, width: int = 10) -> str:
    pct = 0.0 if hi <= lo else max(0.0, min(1.0, (cur - lo) / (hi - lo)))
    full = int(round(pct * width))
    return "▰" * full + "▱" * (width - full)


def fmt(n) -> str:
    try:
        return f"{int(n):,}"
    except (TypeError, ValueError):
        return str(n)


# ─── دسترسی ──────────────────────────────────────────────────────────────────

def is_creator(user_id) -> bool:
    from bot.constants import CREATOR_USER_IDS
    try:
        return int(user_id) in CREATOR_USER_IDS
    except (TypeError, ValueError):
        return False


async def is_owner(chat_id, user_id) -> bool:
    """مالکِ گروه (از کش) یا سازنده‌ی ربات."""
    if is_creator(user_id):
        return True
    try:
        from bot.cache_manager import is_owner as _is_owner
        return bool(_is_owner(int(chat_id), int(user_id)))
    except Exception:
        return False


async def is_admin_or_owner(chat_id, user_id) -> bool:
    if await is_owner(chat_id, user_id):
        return True
    try:
        from bot.cache_manager import is_admin
        return bool(is_admin(int(chat_id), int(user_id)))
    except Exception:
        return False


def is_group_message(message) -> bool:
    chat = getattr(message, "chat", None)
    return bool(chat and chat.type in GROUP_TYPES)


def reply_target(message) -> int | None:
    """آیدیِ کاربرِ پیامِ ریپلای‌شده (نه ربات)."""
    r = getattr(message, "reply_to_message", None)
    u = getattr(r, "from_user", None) if r else None
    if u is None or u.is_bot:
        return None
    return int(u.id)


# ─── نام و منشن ──────────────────────────────────────────────────────────────

_NAMES: dict[int, tuple[str, float]] = {}      # user_id → (نامِ کامل، زمان)
_NAMES_MAX = 50_000


def remember_name(user) -> None:
    """از middleware هر پیام؛ بی‌هزینه."""
    try:
        if user is None or user.is_bot:
            return
        name = (user.full_name or "").strip()
        if not name:
            return
        from bot.profanity import clean_display_name
        name = clean_display_name(name)
        if len(_NAMES) > _NAMES_MAX:
            _NAMES.clear()
        _NAMES[int(user.id)] = (name, time.time())
    except Exception:
        pass


def _aliases_sync(chat_id: int, user_ids: list[int]) -> dict[int, str]:
    from account.models import TelegramGroupMember
    out: dict[int, str] = {}
    for uid, alias in (TelegramGroupMember.objects
                       .filter(telegram_chat_id=int(chat_id), telegram_user_id__in=user_ids)
                       .exclude(alias__isnull=True).exclude(alias="")
                       .values_list("telegram_user_id", "alias")):
        out.setdefault(int(uid), alias)
    return out


def link(user_id: int, name: str) -> str:
    return f'<a href="tg://user?id={int(user_id)}">{esc(name)}</a>'


async def mentions(bot, chat_id, user_ids, *, api_limit: int = 12) -> dict[int, str]:
    """منشنِ HTML برای چند کاربر؛ کم‌هزینه: یک کوئری لقب + کش + حداکثر api_limit فراخوانی API."""
    uids = []
    for u in user_ids:
        try:
            u = int(u)
        except (TypeError, ValueError):
            continue
        if u not in uids:
            uids.append(u)
    if not uids:
        return {}
    try:
        aliases = await sync_to_async(_aliases_sync)(int(chat_id), uids)
    except Exception:
        aliases = {}
    out: dict[int, str] = {}
    calls = 0
    for uid in uids:
        name = aliases.get(uid) or (_NAMES.get(uid) or ("", 0))[0]
        if not name and bot is not None and calls < api_limit:
            calls += 1
            try:
                member = await bot.get_chat_member(int(chat_id), uid)
                name = (member.user.full_name or "").strip()
                if name:
                    _NAMES[uid] = (name, time.time())
            except Exception:
                name = ""
        out[uid] = link(uid, name or "کاربر")
    return out


async def mention(bot, chat_id, user_id) -> str:
    return (await mentions(bot, chat_id, [user_id])).get(int(user_id)) or link(int(user_id), "کاربر")


# ─── ارسال/ویرایش ────────────────────────────────────────────────────────────

async def send(bot, chat_id, text: str, *, reply_to: int | None = None, markup=None):
    """ارسال HTML؛ خروجی Message یا None (خطا لاگ می‌شود، بالا نمی‌رود)."""
    try:
        return await bot.send_message(
            int(chat_id), text, parse_mode="HTML", reply_markup=markup,
            reply_to_message_id=reply_to, allow_sending_without_reply=True,
            disable_web_page_preview=True,
        )
    except Exception as exc:
        logger.info("send failed chat=%s: %s", chat_id, exc)
        return None


async def reply(message, text: str, markup=None):
    return await send(message.bot, message.chat.id, text, reply_to=message.message_id, markup=markup)


async def edit(bot, chat_id, message_id, text: str, markup=None) -> bool:
    if not message_id:
        return False
    try:
        await bot.edit_message_text(text=text, chat_id=int(chat_id), message_id=int(message_id),
                                    parse_mode="HTML", reply_markup=markup,
                                    disable_web_page_preview=True)
        return True
    except Exception as exc:
        if "message is not modified" in str(exc):
            return True
        logger.info("edit failed chat=%s: %s", chat_id, exc)
        return False


async def edit_or_send(bot, chat_id, message_id, text: str, markup=None):
    if await edit(bot, chat_id, message_id, text, markup):
        return message_id
    msg = await send(bot, chat_id, text, markup=markup)
    return getattr(msg, "message_id", None)


# ─── پول (همه داخلِ transaction.atomic صدا زده شوند) ─────────────────────────

class InsufficientFunds(Exception):
    pass


def pay_locked(chat_id, user_id, amount: int, desc: str, tx_type: str = "bonus") -> int:
    """واریز به کیف‌پولِ گروه + ثبت تراکنش. خروجی: موجودیِ جدید."""
    from bot.finance import _get_or_create_member, _log_tx
    m = _get_or_create_member(int(chat_id), int(user_id), for_update=True)
    m.point = int(m.point or 0) + int(amount)
    m.save(update_fields=["point"])
    _log_tx(int(chat_id), int(user_id), tx_type, int(amount), m.point, description=(desc or "")[:250])
    return int(m.point)


def free_balance_locked(chat_id, user_id) -> tuple[int, int]:
    """(موجودی کل، موجودیِ آزاد = کل − تسویه‌ی باز)؛ عضو قفل می‌شود."""
    from bot.finance import _get_or_create_member, get_pending_withdrawal_sum
    m = _get_or_create_member(int(chat_id), int(user_id), for_update=True)
    total = int(m.point or 0)
    pending = int(get_pending_withdrawal_sum(int(chat_id), int(user_id)) or 0)
    return total, max(0, total - pending)


def charge_locked(chat_id, user_id, price: int, desc: str, tx_type: str) -> int:
    """برداشت از کیف‌پول (موجودیِ درخواستِ تسویه‌ی باز خرج نمی‌شود). کم بود → InsufficientFunds."""
    from bot.finance import _get_or_create_member, _log_tx
    _total, free = free_balance_locked(chat_id, user_id)
    price = int(price)
    if free < price:
        raise InsufficientFunds(
            f"❌ موجودی کافی نیست. قیمت: {fmt(price)} سکه — موجودی قابل خرج شما: {fmt(max(0, free))} سکه"
        )
    m = _get_or_create_member(int(chat_id), int(user_id), for_update=True)
    m.point = int(m.point or 0) - price
    m.save(update_fields=["point"])
    _log_tx(int(chat_id), int(user_id), tx_type, price, m.point, description=(desc or "")[:250])
    return int(m.point)


def money_locked_in_game(chat_id, user_id) -> bool:
    """کاربر الان در مسابقه‌ی گروهی/پیوی است؟ (خرید/برداشت وسط بازی ممنوع)."""
    try:
        from bot.dice_game import is_user_involved_in_group_game
        if is_user_involved_in_group_game(int(chat_id), int(user_id)):
            return True
    except Exception:
        pass
    try:
        from bot.pv_dice import get_active_pv_game
        if get_active_pv_game(int(user_id)):
            return True
    except Exception:
        pass
    return False


def group_has_live_game(chat_id) -> bool:
    try:
        from bot.dice_game import ACTIVE_GAMES
        game = ACTIVE_GAMES.get(int(chat_id))
        return bool(game) and game.get("status") not in ("finished", "cancelled")
    except Exception:
        return False


# ─── تنظیماتِ گروه ───────────────────────────────────────────────────────────

def group_values_sync(chat_id, *fields) -> dict:
    from account.models import TelegramGroup
    return TelegramGroup.objects.filter(telegram_chat_id=int(chat_id)).values(*fields).first() or {}


def group_update_sync(chat_id, **fields) -> int:
    """فقط گروهِ نصب‌شده؛ ردیفِ تازه ساخته نمی‌شود."""
    from account.models import TelegramGroup
    return TelegramGroup.objects.filter(telegram_chat_id=int(chat_id)).update(**fields)


def onoff(v) -> str:
    return "✅ روشن" if v else "⛔️ خاموش"


ON_WORDS = {"روشن": True, "فعال": True, "خاموش": False, "غیرفعال": False}
