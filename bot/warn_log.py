"""اخطار — دلیل، سابقه و «اخطار ها» (پورت از روبیکا، ۲۰۲۶-۱۲).

• «اخطار» / «اخطار تبلیغ و اسپم» (ریپلای) → اخطارِ دستی با دلیلِ اختیاری
• «اخطار ها» / «اخطارها» (ریپلای)       → ۱۰ اخطارِ اخیر، حتی حذف‌شده‌ها
• اخطارهای خودکارِ قفل‌ها هم ثبت می‌شوند (source=lock)

«حذف اخطار» ردیفِ سابقه را پاک نمی‌کند؛ فقط removed_at می‌خورد.
«اخطار لینک 10» (تنظیمِ سقفِ قفل) و «اخطار کاربر» اخطار نیستند.
"""
from __future__ import annotations

import re

from asgiref.sync import sync_to_async
from django.db import transaction
from django.utils import timezone

HISTORY_LIMIT = 10
REASON_MAX_LEN = 120
_LIST_WORDS = {"اخطار ها", "اخطارها"}
_LOCK_SET_RE = re.compile(r"^اخطار\s+(\S+)\s+\d+$")


def normalize_warn_text(text: str) -> str:
    return " ".join((text or "").replace("\u200c", " ").split())


def is_history_command(text: str) -> bool:
    return normalize_warn_text(text) in _LIST_WORDS


def parse_warn_reason(text: str) -> str | None:
    """«اخطار» → ""  |  «اخطار تبلیغ» → "تبلیغ"  |  غیرِ آن → None."""
    t = normalize_warn_text(text)
    if t == "اخطار":
        return ""
    if not t.startswith("اخطار "):
        return None
    if is_history_command(t) or t == "اخطار کاربر":
        return None
    m = _LOCK_SET_RE.match(t)
    if m:
        from bot.helpers import LOCK_MAP
        if m.group(1) in LOCK_MAP:
            return None                      # «اخطار لینک 10» = تنظیمِ سقفِ قفل
    return t[len("اخطار"):].strip()[:REASON_MAX_LEN]


def is_warn_command(text: str) -> bool:
    return parse_warn_reason(text) is not None


# ─── دیتابیس ─────────────────────────────────────────────────────────────────

def _warn_member_sync(chat_id: int, target_id: int, admin_id: int, reason: str, max_w: int) -> tuple[int, bool]:
    """یک اخطارِ دستی — شمارنده، تصمیمِ اخراج و سابقه در یک تراکنش. خروجی: (شمارنده، اخراج؟)"""
    from account.models import TelegramGroup, TelegramGroupMember, WarningLog

    with transaction.atomic():
        m = (TelegramGroupMember.objects.select_for_update()
             .filter(telegram_chat_id=chat_id, telegram_user_id=target_id).first())
        if m is None:
            grp, _ = TelegramGroup.objects.get_or_create(telegram_chat_id=chat_id, defaults={"name": ""})
            m = TelegramGroupMember.objects.create(group=grp, telegram_chat_id=chat_id,
                                                   telegram_user_id=target_id, warnings=0)
        count = int(m.warnings or 0) + 1
        must_ban = count >= max_w
        m.warnings = 0 if must_ban else count
        m.save(update_fields=["warnings"])
        WarningLog.objects.create(
            telegram_chat_id=chat_id, telegram_user_id=target_id, admin_id=admin_id,
            reason=reason or "", source=WarningLog.SOURCE_MANUAL,
            count_after=min(count, 32767), max_at_time=min(max_w, 32767))
    return count, must_ban


def _log_lock_warning_sync(chat_id, user_id, reason, count_after, max_at_time) -> None:
    from account.models import WarningLog
    WarningLog.objects.create(
        telegram_chat_id=chat_id, telegram_user_id=user_id, reason=(reason or "")[:200],
        source=WarningLog.SOURCE_LOCK,
        count_after=max(0, min(int(count_after or 0), 32767)),
        max_at_time=max(0, min(int(max_at_time or 0), 32767)))


def _mark_removed_sync(chat_id, user_id, removed_by) -> int:
    from account.models import WarningLog
    return (WarningLog.objects
            .filter(telegram_chat_id=chat_id, telegram_user_id=user_id, removed_at__isnull=True)
            .update(removed_at=timezone.now(), removed_by=removed_by))


def _history_sync(chat_id, user_id, limit=HISTORY_LIMIT) -> dict:
    from account.models import TelegramGroupMember, WarningLog
    base = WarningLog.objects.filter(telegram_chat_id=chat_id, telegram_user_id=user_id)
    rows = list(base.order_by("-created_at", "-id").values(
        "reason", "source", "admin_id", "count_after", "max_at_time", "created_at", "removed_at")[:limit])
    m = TelegramGroupMember.objects.filter(telegram_chat_id=chat_id, telegram_user_id=user_id).first()
    return {"rows": rows, "total": base.count(),
            "removed": base.filter(removed_at__isnull=False).count(),
            "active_now": int(m.warnings or 0) if m else 0}


warn_member = sync_to_async(_warn_member_sync)
log_lock_warning = sync_to_async(_log_lock_warning_sync)
mark_removed = sync_to_async(_mark_removed_sync)
warning_history = sync_to_async(_history_sync)


# ─── متن‌ها ──────────────────────────────────────────────────────────────────

def _fmt_time(dt) -> str:
    if not dt:
        return "—"
    try:
        import jdatetime
        local = timezone.localtime(dt)
        return jdatetime.datetime.fromgregorian(datetime=local).strftime("%m/%d %H:%M")
    except Exception:
        try:
            return timezone.localtime(dt).strftime("%m/%d %H:%M")
        except Exception:
            return "—"


def _describe(row: dict) -> str:
    from html import escape
    if row["source"] == "lock":
        return f"🔒 {escape(row['reason'] or 'قفل')} (خودکار)"
    return f"⚠️ {escape(row['reason'])}" if row["reason"] else "⚠️ بدون دلیل"


def format_history(mention: str, data: dict) -> str:
    rows = data["rows"]
    if not rows:
        return f"📋 سابقه اخطار {mention}\n\n✅ هیچ اخطاری ثبت نشده است."
    lines = [f"📋 سابقه اخطار {mention}", "━━━━━━━━━━━━━━"]
    for i, row in enumerate(rows, 1):
        score = ""
        if row["count_after"] and row["max_at_time"]:
            score = f" · <code>{row['count_after']}/{row['max_at_time']}</code>"
        status = " · 🗑 حذف‌شده" if row["removed_at"] else ""
        lines.append(f"{i}. {_describe(row)}{score}{status}")
        lines.append(f"    🕒 {_fmt_time(row['created_at'])}")
    lines.append("━━━━━━━━━━━━━━")
    lines.append(f"فعال الان: <code>{data['active_now']}</code>  |  کل سابقه: <code>{data['total']}</code>"
                 f"  |  حذف‌شده: <code>{data['removed']}</code>")
    return "\n".join(lines)


def format_warn_result(mention: str, count: int, max_w: int, reason: str) -> str:
    from html import escape
    reason_line = f"\n›› دلیل: {escape(reason)}" if reason else ""
    return f"› {mention}\n\n›› شما [ {count}/{max_w} ] اخطار دریافت کردید.{reason_line}"


def format_warn_ban(mention: str, reason: str) -> str:
    from html import escape
    reason_line = f"\n›› آخرین دلیل: {escape(reason)}" if reason else ""
    return f"› {mention}\n\n›› شما به دلیل دریافت حداکثر اخطار اخراج می‌شوید!{reason_line}"
