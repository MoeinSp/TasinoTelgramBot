"""«لغو بازی ها» + گزارشِ لغوها به مالکِ گروه (پورت از روبیکا، ۲۰۲۶-۱۲).

در گروه:   «لغو بازی ها»                 — مالک/ادمینِ همان گروه
در پیوی:   «لغو بازی ها -100123…»         — مالک/ادمینِ آن گروه (شناسه با «شناسه گروه»)

همه‌ی بازی‌های در جریانِ آن گروه بسته می‌شود:
  • مسابقه‌ی گروهی (ورودی فقط آخرِ بازی کسر می‌شود؛ چیزی برای برگشت نیست)
  • همه‌ی مسابقه‌های پیویِ آن گروه — ورودیِ هر دو نفر برمی‌گردد و در پیوی خبر داده می‌شود
  • (پیشرفته‌تر از روبیکا) تاس‌های ضریبیِ در جریانِ کیفِ آن گروه — ورودی برمی‌گردد
دعوت‌های پیویِ قبول‌نشده دست نمی‌خورند (پولی کم نشده).

گزارش (cancel audit): هر لغوِ مسابقه‌ی پیوی توسطِ ادمین در AdminGameCancel ثبت و همان لحظه
به پیویِ مالکِ گروه خبر داده می‌شود: چه کسی، کدام بازی، و این ادمین تا حالا چند بار.
لغوِ خودِ مالک ثبت می‌شود ولی پیامی برایش نمی‌رود.
"""
from __future__ import annotations

import html
import logging
import time

from asgiref.sync import sync_to_async

from bot import rewards_common as rc

logger = logging.getLogger(__name__)

COMMANDS = ("لغو همه بازی ها", "لغو همه بازیها", "لغو بازی ها", "لغو بازیها")
COOLDOWN_SEC = 10
SOURCE_SINGLE = "لغو پیوی"
SOURCE_ALL = "لغو بازی ها"
MAX_LISTED = 5
USAGE_TEXT = (
    "🚫 <b>لغو همه‌ی بازی‌های در جریانِ یک گروه</b>\n"
    "در خودِ گروه بنویسید: <code>لغو بازی ها</code>\n"
    "یا این‌جا: <code>لغو بازی ها -100…شناسه گروه</code>\n"
    "شناسه را با «شناسه گروه» در همان گروه بگیرید.\n\n"
    "مسابقه‌ی گروهی، مسابقه‌های پیوی و تاس‌های ضریبیِ آن گروه لغو و ورودی‌ها برگردانده می‌شود."
)
DENY_TEXT = "⛔️ فقط مالک و ادمین‌های همان گروه می‌توانند بازی‌هایش را لغو کنند."

_last_use: dict[int, float] = {}


def parse_command(text) -> str | None:
    t = " ".join((text or "").replace("\u200c", "").split())
    for c in COMMANDS:
        if t == c:
            return ""
        if t.startswith(c + " "):
            return t[len(c):].strip()
    return None


def is_command(text) -> bool:
    return parse_command(text) is not None


# ─── گزارش به مالک ──────────────────────────────────────────────────────────

def game_item(game: dict) -> dict:
    players = [int(p) for p in (game.get("players") or [])]
    names = game.get("names") or {}
    paid = bool(game.get("paid") and game.get("entry"))
    return {
        "game_no": game.get("game_no"),
        "players": players,
        "names": [str(names.get(p) or names.get(str(p)) or p) for p in players],
        "entry": int(game.get("entry") or 0) if paid else 0,
        "paid": paid,
    }


def record_sync(chat_id: int, admin_id: int, items: list[dict], source: str) -> dict:
    from datetime import timedelta

    from django.utils import timezone

    from account.models import AdminGameCancel

    AdminGameCancel.objects.bulk_create([
        AdminGameCancel(telegram_chat_id=chat_id, admin_id=admin_id, source=source[:32],
                        game_no=it.get("game_no"), players=list(it.get("players") or []),
                        entry=int(it.get("entry") or 0), paid=bool(it.get("paid")))
        for it in items])
    qs = AdminGameCancel.objects.filter(telegram_chat_id=chat_id, admin_id=admin_id)
    return {"total": qs.count(),
            "week": qs.filter(created_at__gte=timezone.now() - timedelta(days=7)).count()}


def _group_name_sync(chat_id: int) -> str:
    from account.models import TelegramGroup
    return (TelegramGroup.objects.filter(telegram_chat_id=chat_id)
            .values_list("name", flat=True).first() or "").strip()


def owner_text(*, group_name, chat_id, admin_tag, items, counts, source) -> str:
    lines = ["⚠️ <b>لغو بازی پیوی توسط ادمین</b>", "━━━━━━━━━━━━━━━━━━",
             f"🏷 گروه: {html.escape(group_name or str(chat_id))}",
             f"🛡 ادمین: {admin_tag}",
             f"⌨️ دستور: «{source}»", ""]
    for it in items[:MAX_LISTED]:
        who = " ⚔️ ".join(html.escape(str(n)) for n in (it.get("names") or it.get("players") or []))
        money = f"ورودی <code>{it['entry']:,}</code> سکه (به هر دو برگشت)" if it.get("paid") else "رایگان"
        no = f" · آیدی بازی <code>{it['game_no']}</code>" if it.get("game_no") is not None else ""
        lines.append(f"🎮 {who} — {money}{no}")
    if len(items) > MAX_LISTED:
        lines.append(f"… و {len(items) - MAX_LISTED} بازی دیگر")
    lines += ["", f"🔢 لغوهای این ادمین در این گروه تا حالا: <code>{counts['total']:,}</code> بازی",
              f"📅 در ۷ روز اخیر: <code>{counts['week']:,}</code> بازی"]
    return "\n".join(lines)


async def report(bot, chat_id: int, admin_id: int | None, items: list[dict], source: str) -> dict | None:
    """ثبت و خبر به مالک. هیچ‌وقت خطا بیرون نمی‌دهد."""
    if not items or not admin_id:
        return None
    try:
        counts = await sync_to_async(record_sync)(int(chat_id), int(admin_id), items, source)
    except Exception:
        logger.exception("cancel audit: record failed chat=%s admin=%s", chat_id, admin_id)
        return None
    try:
        from bot import cache as bot_cache
        owner = bot_cache.OWNER_CACHE.get(int(chat_id))
        if not owner or int(owner) == int(admin_id):
            return counts
        admin_tag = (await rc.mentions(bot, int(chat_id), [int(admin_id)])).get(int(admin_id)) \
            or rc.link(int(admin_id), str(admin_id))
        text = owner_text(group_name=await sync_to_async(_group_name_sync)(int(chat_id)), chat_id=chat_id,
                          admin_tag=f"{admin_tag} (<code>{admin_id}</code>)", items=items, counts=counts,
                          source=source)
        await rc.send(bot, int(owner), text)
    except Exception:
        logger.exception("cancel audit: owner notice failed chat=%s", chat_id)
    return counts


# ─── لغوِ واقعی ─────────────────────────────────────────────────────────────

async def cancel_all(bot, group_id: int, *, admin_id: int | None = None, reason: str | None = None) -> dict:
    from bot import multiplier_dice, pv_dice
    from bot.dice_game import GAME_PROGRESS, WAITING_ROUNDS, finish_game_cleanup, get_game

    gid = int(group_id)
    out = {"group": 0, "group_players": 0, "pv": 0, "pv_paid": 0, "refunded": 0, "mp": 0, "mp_refunded": 0}
    items = []

    game = get_game(gid)
    if (game and game.get("status") not in ("finished", "cancelled")) or gid in GAME_PROGRESS or gid in WAITING_ROUNDS:
        out["group"] = 1
        out["group_players"] = len((game or {}).get("players") or [])
        from bot import game_notes
        await game_notes.note_cancelled(gid, game or {}, reason=("مسابقه گروهی لغو شد: " + reason) if reason
                                        else game_notes.REASON_CANCELLED)
        finish_game_cleanup(gid)

    msg = reason or "این بازی توسط ادمین گروه لغو شد"
    for game_id, pv_game in pv_dice.find_group_active_pv_games(gid):
        item = game_item(pv_game)
        try:
            await pv_dice._cancel_game_refund(
                bot, game_id, msg + (" و ورودی شما برگردانده شد." if item["paid"] else "."))
        except Exception:
            logger.exception("cancel all: pv game %s failed", game_id)
            continue
        out["pv"] += 1
        items.append(item)
        if item["paid"]:
            out["pv_paid"] += 1
            out["refunded"] += item["entry"] * len(item["players"])
    try:
        pv_dice._persist_pv_state()
    except Exception:
        pass

    try:
        mp = await multiplier_dice.cancel_group_games(bot, gid, reason or "لغو توسط ادمین گروه")
        out["mp"], out["mp_refunded"] = int(mp.get("games") or 0), int(mp.get("refunded") or 0)
    except Exception:
        logger.exception("cancel all: multiplier games failed group=%s", gid)

    logger.warning("cancel all games group=%s by=%s result=%s", gid, admin_id, out)
    await report(bot, gid, admin_id, items, SOURCE_ALL)
    return out


def result_text(res: dict) -> str:
    lines = []
    if res["group"]:
        lines.append(f"🎲 مسابقه‌ی گروهی: لغو شد ({res['group_players']} بازیکن؛ مبلغی کسر نشده بود)")
    else:
        lines.append("🎲 مسابقه‌ی گروهی: در جریان نبود")
    if res["pv"]:
        lines.append(f"📩 مسابقه‌های پیوی: {res['pv']} بازی لغو شد")
        if res["pv_paid"]:
            lines.append(f"💰 ورودی برگشتی: <code>{res['refunded']:,}</code> سکه (به هر بازیکن ورودی خودش)")
    else:
        lines.append("📩 مسابقه‌های پیوی: در جریان نبود")
    if res.get("mp"):
        lines.append(f"🎯 تاس ضریبی: {res['mp']} بازی لغو شد · برگشتی <code>{res['mp_refunded']:,}</code> سکه")
    return "\n".join(lines)


def _nothing(res: dict) -> bool:
    return not res["group"] and not res["pv"] and not res.get("mp")


def _cooldown(uid: int) -> bool:
    now = time.monotonic()
    if now - _last_use.get(uid, -1e9) < COOLDOWN_SEC:
        return True
    _last_use[uid] = now
    if len(_last_use) > 5000:
        _last_use.clear()
    return False


async def _can_manage(chat_id: int, uid: int) -> bool:
    from bot.cache_manager import is_admin
    return await rc.is_owner(chat_id, uid) or is_admin(chat_id, uid)


async def handle(message) -> bool:
    """در گروه: «لغو بازی ها» (بدونِ شناسه)."""
    arg = parse_command(message.text)
    if arg is None or arg:
        return False
    cid, uid = int(message.chat.id), int(message.from_user.id)
    if not await _can_manage(cid, uid):
        await rc.reply(message, DENY_TEXT)
        return True
    if _cooldown(uid):
        await rc.reply(message, "⏳ چند ثانیه صبر کنید و دوباره بفرستید.")
        return True
    res = await cancel_all(message.bot, cid, admin_id=uid)
    if _nothing(res):
        await rc.reply(message, "ℹ️ در این گروه بازیِ در جریانی نبود.")
        return True
    who = rc.link(uid, message.from_user.full_name or str(uid))
    await rc.reply(message, f"🚫 همه‌ی بازی‌های در جریانِ این گروه توسط {who} لغو شد.\n" + result_text(res))
    return True


def wants_pv(message) -> bool:
    return message.chat.type == "private" and is_command(message.text)


async def handle_pv(message) -> bool:
    arg = parse_command(message.text)
    if arg is None:
        return False
    uid = int(message.from_user.id)
    if not arg:
        await rc.reply(message, USAGE_TEXT)
        return True
    a = arg.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")).replace("−", "-")
    if not a.lstrip("-").isdigit() or " " in a:
        await rc.reply(message, "⚠️ شناسه‌ی گروه باید عدد باشد (مثلاً <code>-1001234567890</code>).\n\n" + USAGE_TEXT)
        return True
    gid = int(a)
    if gid > 0:
        gid = -gid
    if not await _can_manage(gid, uid):
        await rc.reply(message, DENY_TEXT)
        return True
    if _cooldown(uid):
        await rc.reply(message, "⏳ چند ثانیه صبر کنید و دوباره بفرستید.")
        return True
    res = await cancel_all(message.bot, gid, admin_id=uid)
    if _nothing(res):
        await rc.reply(message, "ℹ️ در این گروه بازیِ در جریانی نبود.")
        return True
    await rc.reply(message, "✅ بازی‌های در جریانِ این گروه لغو شد.\n" + result_text(res))
    who = rc.link(uid, message.from_user.full_name or str(uid))
    await rc.send(message.bot, gid, f"🚫 همه‌ی بازی‌های در جریانِ این گروه توسط {who} لغو شد.\n" + result_text(res))
    return True
