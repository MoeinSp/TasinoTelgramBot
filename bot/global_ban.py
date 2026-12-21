"""«بن سراسری» — فقط سازنده‌ی ربات (پورت از روبیکا، ۲۰۲۶-۱۲).

    بن سراسری            (ریپلای روی پیامِ کاربر)   یا   بن سراسری 123456789
    حذف بن سراسری        (ریپلای)                  یا   حذف بن سراسری 123456789
    لیست بن سراسری
با شناسه، هم در گروه کار می‌کند هم در پیویِ ربات. می‌شود دلیل هم نوشت:
    بن سراسری 123456789 کلاهبرداری

کاربر از همه‌ی گروه‌های ربات بیرون انداخته می‌شود و هیچ پیامی در گروه‌ها داده نمی‌شود؛
خودِ دستور هم در گروه پاک می‌شود و فقط یک گزارش به پیویِ سازنده می‌رود.

چطور:
  ۱) در هر گروهی که کاربر قبلاً دیده شده (ردیفِ عضویت دارد) فوراً بن می‌شود.
  ۲) در گروهی که هنوز دیده نشده، با اولین پیامش (یا پیامِ ورودش) همان‌جا پیام پاک و خودش
     بن می‌شود (middleware). در هر گروه فقط «یک بار»: اگر ادمینِ همان گروه آنبنش کند،
     ربات دوباره بنش نمی‌کند (تصمیمِ مالک در روبیکا).

ربات فقط در گروه‌هایی می‌تواند بن کند که خودش آنجا ادمین است.
"""
from __future__ import annotations

import asyncio
import logging
import time

from asgiref.sync import sync_to_async

from bot import rewards_common as rc

logger = logging.getLogger(__name__)

CMD_BAN = "بن سراسری"
CMD_UNBAN = ("حذف بن سراسری", "آنبن سراسری", "انبن سراسری")
CMD_LIST = "لیست بن سراسری"
SWEEP_DELAY = 0.1
ENFORCE_MEMO_SEC = 120
MAX_CHATS_STORED = 2000

_banned: set[int] = set()
_done: dict[int, set[int]] = {}               # کاربر → گروه‌هایی که یک بار آنجا بن شده
_enforced: dict[tuple[int, int], float] = {}
_bg: set = set()
_process_lock: asyncio.Lock | None = None
_loaded = [False]


def is_banned(user_id) -> bool:
    try:
        return bool(_banned) and int(user_id) in _banned
    except (TypeError, ValueError):
        return False


def should_enforce(chat_id, user_id) -> bool:
    """مسیرِ داغ: بن سراسری است و در این گروه هنوز بن نشده؟"""
    if not _banned:
        return False
    try:
        uid, cid = int(user_id), int(chat_id)
    except (TypeError, ValueError):
        return False
    return uid in _banned and cid not in _done.get(uid, ())


def _norm(text) -> str:
    return " ".join((text or "").translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")).split())


def is_command(text) -> bool:
    t = _norm(text)
    return t == CMD_LIST or any(t == c or t.startswith(c + " ") for c in (CMD_BAN, *CMD_UNBAN))


def parse_command(text) -> tuple[str, str] | None:
    t = _norm(text)
    if t == CMD_LIST:
        return "list", ""
    for c in CMD_UNBAN:
        if t == c or t.startswith(c + " "):
            return "unban", t[len(c):].strip()
    if t == CMD_BAN or t.startswith(CMD_BAN + " "):
        return "ban", t[len(CMD_BAN):].strip()
    return None


def _split_arg(arg: str) -> tuple[int | None, str]:
    """«123456789 دلیل» → (شناسه، دلیل)."""
    parts = (arg or "").split(maxsplit=1)
    if parts and parts[0].lstrip("-").isdigit():
        return int(parts[0]), (parts[1] if len(parts) > 1 else "")
    return None, arg or ""


# ─── دیتابیس ─────────────────────────────────────────────────────────────────

def register_ban_sync(user_id: int, by: int, reason: str = "") -> bool:
    from account.models import GlobalBan
    row, created = GlobalBan.objects.get_or_create(
        telegram_user_id=int(user_id),
        defaults={"status": GlobalBan.STATUS_BAN_PENDING, "banned_by": int(by), "reason": (reason or "")[:300]})
    if created:
        return True
    if row.status == GlobalBan.STATUS_UNBAN_PENDING:
        row.status = GlobalBan.STATUS_BAN_PENDING
        if reason:
            row.reason = reason[:300]
        row.save(update_fields=["status", "reason", "updated_at"])
        return True
    return False


def register_unban_sync(user_id: int) -> bool:
    from account.models import GlobalBan
    return bool(GlobalBan.objects.filter(telegram_user_id=int(user_id))
                .exclude(status=GlobalBan.STATUS_UNBAN_PENDING)
                .update(status=GlobalBan.STATUS_UNBAN_PENDING))


def _state_sync() -> tuple[dict, list, list]:
    from account.models import GlobalBan
    rows = list(GlobalBan.objects.values_list("telegram_user_id", "status", "chats"))
    banned = {int(u): {int(c) for c in (ch or [])} for u, st, ch in rows if st != GlobalBan.STATUS_UNBAN_PENDING}
    to_ban = [int(u) for u, st, _c in rows if st == GlobalBan.STATUS_BAN_PENDING]
    to_unban = [(int(u), [int(c) for c in (ch or [])]) for u, st, ch in rows if st == GlobalBan.STATUS_UNBAN_PENDING]
    return banned, to_ban, to_unban


def _known_chats_sync(user_id: int) -> list[int]:
    from account.models import TelegramGroup, TelegramGroupMember
    chats = set(TelegramGroupMember.objects.filter(telegram_user_id=int(user_id))
                .values_list("telegram_chat_id", flat=True).distinct())
    if not chats:
        return []
    return sorted(set(TelegramGroup.objects.filter(telegram_chat_id__in=chats, is_active=True)
                      .values_list("telegram_chat_id", flat=True)))


def _mark_banned_sync(user_id: int, chats) -> None:
    from account.models import GlobalBan
    row = GlobalBan.objects.filter(telegram_user_id=int(user_id)).first()
    if not row or row.status == GlobalBan.STATUS_UNBAN_PENDING:
        return
    row.chats = sorted({*(int(c) for c in (row.chats or [])), *chats})[:MAX_CHATS_STORED]
    row.status = GlobalBan.STATUS_BANNED
    row.save(update_fields=["chats", "status", "updated_at"])


def _add_chat_sync(user_id: int, chat_id: int) -> None:
    from account.models import GlobalBan
    row = GlobalBan.objects.filter(telegram_user_id=int(user_id)).first()
    if row and chat_id not in (row.chats or []) and len(row.chats or []) < MAX_CHATS_STORED:
        row.chats = [*(row.chats or []), int(chat_id)]
        row.save(update_fields=["chats", "updated_at"])


def _delete_row_sync(user_id: int) -> None:
    from account.models import GlobalBan
    GlobalBan.objects.filter(telegram_user_id=int(user_id), status=GlobalBan.STATUS_UNBAN_PENDING).delete()


def _list_sync(limit: int = 40) -> list[dict]:
    from account.models import GlobalBan
    return list(GlobalBan.objects.exclude(status=GlobalBan.STATUS_UNBAN_PENDING).order_by("-created_at")
                .values("telegram_user_id", "status", "chats", "reason", "created_at")[:limit])


def _own_count_sync(user_id: int) -> int:
    from account.models import GlobalBan
    row = GlobalBan.objects.filter(telegram_user_id=int(user_id)).values("chats").first()
    return len((row or {}).get("chats") or [])


# ─── اجرا ────────────────────────────────────────────────────────────────────

async def _sweep_ban(bot, user_id: int) -> tuple[int, int]:
    chats = await sync_to_async(_known_chats_sync)(user_id)
    done, failed = [], 0
    for cid in chats:
        try:
            await bot.ban_chat_member(cid, user_id)
            done.append(cid)
            _done.setdefault(user_id, set()).add(cid)
            _enforced[(cid, user_id)] = time.monotonic()
        except Exception:
            failed += 1                       # ربات ادمین نیست / کاربر مالک است / …
        await asyncio.sleep(SWEEP_DELAY)
    await sync_to_async(_mark_banned_sync)(user_id, done)
    return len(done), failed


async def _sweep_unban(bot, user_id: int, chats) -> int:
    ok = 0
    for cid in chats:
        try:
            await bot.unban_chat_member(cid, user_id, only_if_banned=True)
            ok += 1
        except Exception:
            pass
        _enforced.pop((cid, user_id), None)
        await asyncio.sleep(SWEEP_DELAY)
    _done.pop(user_id, None)
    await sync_to_async(_delete_row_sync)(user_id)
    return ok


async def process_pending(bot) -> dict:
    """هر دقیقه (و بلافاصله بعد از دستور): لیست را تازه و کارهای در صف را اجرا می‌کند."""
    global _process_lock
    if _process_lock is None:
        _process_lock = asyncio.Lock()
    results = {"banned": {}, "unbanned": {}}
    async with _process_lock:
        banned, to_ban, to_unban = await sync_to_async(_state_sync)()
        _banned.clear()
        _banned.update(banned)
        _done.clear()
        _done.update(banned)
        _loaded[0] = True
        for uid in to_ban:
            results["banned"][uid] = await _sweep_ban(bot, uid)
        for uid, chats in to_unban:
            results["unbanned"][uid] = await _sweep_unban(bot, uid, chats)
    return results


async def enforce(bot, chat_id: int, user_id: int, message_id=None) -> None:
    """کاربرِ بن سراسری در گروهی که هنوز آنجا بن نشده پیام داد: پیام پاک، خودش بن (بی‌صدا)."""
    if message_id:
        try:
            await bot.delete_message(chat_id, message_id)
        except Exception:
            pass
    now = time.monotonic()
    if now - _enforced.get((chat_id, user_id), -1e9) < ENFORCE_MEMO_SEC:
        return
    _enforced[(chat_id, user_id)] = now
    if len(_enforced) > 20000:
        for k in [k for k, t in _enforced.items() if now - t > ENFORCE_MEMO_SEC]:
            _enforced.pop(k, None)
    try:
        await bot.ban_chat_member(chat_id, user_id)
    except Exception:
        return
    _done.setdefault(user_id, set()).add(chat_id)
    try:
        await sync_to_async(_add_chat_sync)(user_id, chat_id)
    except Exception:
        logger.exception("global ban: could not record chat %s for %s", chat_id, user_id)


def _spawn(coro) -> None:
    task = asyncio.get_running_loop().create_task(coro)
    _bg.add(task)
    task.add_done_callback(_bg.discard)


async def tick(bot) -> None:
    await process_pending(bot)


class GlobalBanMiddleware:
    """outer middleware پیام: کاربرِ بن سراسری در گروهِ تازه → پاک + بن؛ پیام به هندلرها نمی‌رسد."""

    async def __call__(self, handler, event, data):
        try:
            user = event.from_user
            chat = event.chat
            if (_banned and user is not None and chat.type in rc.GROUP_TYPES
                    and should_enforce(chat.id, user.id) and not rc.is_creator(user.id)):
                _spawn(enforce(event.bot, int(chat.id), int(user.id), event.message_id))
                return None
            # عضوِ تازه (افزوده‌شده توسطِ دیگری) هم بن شود
            for nm in (getattr(event, "new_chat_members", None) or []):
                if _banned and should_enforce(chat.id, nm.id) and not rc.is_creator(nm.id):
                    _spawn(enforce(event.bot, int(chat.id), int(nm.id), None))
        except Exception:
            logger.exception("global ban middleware failed")
        return await handler(event, data)


# ─── دستورها ─────────────────────────────────────────────────────────────────

async def _report(bot, to_user: int, text: str) -> None:
    await rc.send(bot, to_user, text)


async def run_command(bot, sender: int, action: str, target: int | None, reason: str = "") -> None:
    if action == "list":
        rows = await sync_to_async(_list_sync)()
        if not rows:
            return await _report(bot, sender, "📭 کسی بن سراسری نیست.")
        lines = ["🚫 <b>بن‌های سراسری</b>", "━━━━━━━━━━━━━━"]
        for r in rows:
            wait = " (در صف)" if r["status"] != "banned" else ""
            why = f" — {rc.esc(r['reason'])}" if r.get("reason") else ""
            lines.append(f"• <code>{r['telegram_user_id']}</code> — {len(r['chats'] or [])} گروه{wait}{why}")
        lines.append("\nبرداشتن: <code>حذف بن سراسری 123456789</code>")
        return await _report(bot, sender, "\n".join(lines))

    if not target:
        return await _report(bot, sender,
                             "⚠️ کاربر شناسایی نشد.\nدر گروه روی پیامِ کاربر ریپلای کنید، یا شناسه‌ی عددی‌اش را بنویسید:\n"
                             "<code>بن سراسری 123456789</code>")
    if action == "ban":
        if rc.is_creator(target):
            return await _report(bot, sender, "⛔️ سازنده‌ی ربات را نمی‌شود بن سراسری کرد.")
        new = await sync_to_async(register_ban_sync)(target, sender, reason)
        _banned.add(target)
        res = (await process_pending(bot))["banned"].get(target)
        if res is None:
            res = (await sync_to_async(_own_count_sync)(target), 0)
        ok, failed = res
        tag = rc.link(target, str(target))
        return await _report(
            bot, sender,
            ("🚫 بن سراسری ثبت شد" if new else "ℹ️ این کاربر از قبل بن سراسری بود") + "\n"
            f"👤 {tag}" + (f"\n📝 دلیل: {rc.esc(reason)}" if reason else "") + "\n"
            "━━━━━━━━━━━━━━\n"
            f"از {ok} گروه بن شد"
            + (f"، در {failed} گروه نشد (ربات ادمین نیست یا کاربر مالک است)" if failed else "") + "\n"
            "در گروه‌هایی که هنوز پیام نداده، با اولین پیام یا ورودش بن می‌شود.")

    removed = await sync_to_async(register_unban_sync)(target)
    _banned.discard(target)
    res = (await process_pending(bot))["unbanned"].get(target)
    return await _report(
        bot, sender,
        ("✅ بن سراسری برداشته شد" if removed else "ℹ️ این کاربر بن سراسری نبود") + "\n"
        f"👤 {rc.link(target, str(target))}\n"
        + (f"در {res} گروه آنبن شد" if res is not None else ""))


async def handle(message) -> bool:
    """گروه: فقط سازنده؛ برای بقیه اصلاً وجود ندارد. دستور پاک می‌شود، جواب به پیوی."""
    parsed = parse_command(message.text)
    uid = int(message.from_user.id)
    if not parsed or not rc.is_creator(uid):
        return False
    action, arg = parsed
    try:
        await message.delete()
    except Exception:
        pass
    target, reason = _split_arg(arg)
    if action != "list" and target is None:
        target = rc.reply_target(message)
        reason = arg
    await run_command(message.bot, uid, action, target, reason)
    return True


async def handle_pv(message) -> bool:
    parsed = parse_command(message.text)
    uid = int(message.from_user.id)
    if not parsed or not rc.is_creator(uid):
        return False
    action, arg = parsed
    target, reason = _split_arg(arg)
    await run_command(message.bot, uid, action, target, reason)
    return True


def wants_pv(message) -> bool:
    u = message.from_user
    return bool(u and message.chat.type == "private" and rc.is_creator(u.id) and is_command(message.text))
