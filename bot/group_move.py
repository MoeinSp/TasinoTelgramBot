"""«انتقال حساب» — بردنِ همه‌ی داده‌ها و حساب‌های یک گروه به گروهِ جدید (پورت از روبیکا، ۲۰۲۶-۱۲).

وقتی مالک گروهش را عوض می‌کند شناسه‌ی گروه عوض می‌شود ولی شناسه‌ی کاربران ثابت است؛
پس کلِ داده‌ی گروهِ قدیم (موجودی‌ها، تراکنش‌ها، ادمین‌ها، کارت‌ها، لیگ، چالش، پت، اخطارها و …)
زیرِ شناسه‌ی گروهِ جدید نوشته می‌شود.

در «گروهِ جدید» (ربات باید آنجا نصب باشد):
    انتقال حساب -100…شناسه‌ی گروه قدیم
خلاصه و دکمه‌های تأیید به «پیوی» همان نفر می‌رود؛ تأیید فقط آنجاست (تا ۲ دقیقه).
فقط سازنده‌ی ربات.

رفتار (مثلِ روبیکا):
  • گروهِ جدید هرچه داشته باشد پاک می‌شود تا دقیقاً مثلِ گروهِ قدیم شود؛ موجودی‌ها جمع نمی‌شوند.
  • گروهِ قدیم: «دست نخورد» → کپی؛ گروهِ قدیم عوض نمی‌شود. «پاک شود» → خودِ داده‌ها جابه‌جا می‌شوند
    و گروهِ قدیم خالی می‌شود.
  • اگر در یکی از دو گروه مسابقه‌ای در جریان باشد رد می‌شود.
  • همه‌چیز در یک تراکنشِ دیتابیس است: یا کامل یا هیچ.
  • درخواست‌های تسویه/افزایشِ باز در گروهِ جدید لغو می‌شوند (دکمه‌های پیویِ ادمین‌ها کهنه‌اند).

پیشرفته‌تر از روبیکا: وقتی تلگرام گروه را به سوپرگروه ارتقا می‌دهد (شناسه عوض می‌شود)،
همین انتقال خودکار و بی‌سؤال انجام می‌شود تا هیچ موجودی‌ای جا نماند.
"""
from __future__ import annotations

import asyncio
import logging
import time

from asgiref.sync import sync_to_async
from django.db import transaction
from django.db.models import Sum

from bot import rewards_common as rc

logger = logging.getLogger(__name__)

CMD_MOVE = "انتقال حساب"
CONFIRM_TTL = 120
OPEN_WITHDRAWAL = ("pending", "receipt")
OPEN_INCREASE = ("waiting_receipt", "pending")
CREATOR_ONLY_TEXT = "⛔️ «انتقال حساب» فقط برای سازنده‌ی ربات است."
USAGE_TEXT = ("📦 <b>انتقال حساب‌های یک گروه به این گروه</b>\n"
              "در همین گروه (گروه جدید) بنویسید:\n"
              "<code>انتقال حساب -100…شناسه گروه قدیم</code>\n\n"
              "شناسه‌ی گروه قدیم را با «شناسه گروه» در همان گروه بگیرید.")

# (app_label.Model, فیلدِ شناسه‌ی گروه) — همه‌ی داده‌هایی که به یک گروه تعلق دارند
CHAT_MODELS = (
    ("account.TelegramGroupMember", "telegram_chat_id"),
    ("account.DiceRollStat", "telegram_chat_id"),
    ("account.DiceGameHistory", "telegram_chat_id"),
    ("account.WalletTransaction", "telegram_chat_id"),
    ("account.LeagueStanding", "telegram_chat_id"),
    ("account.AdminAccounting", "telegram_chat_id"),
    ("account.AdminActivitySession", "telegram_chat_id"),
    ("account.WithdrawalRequest", "telegram_chat_id"),
    ("account.BalanceIncreaseRequest", "telegram_chat_id"),
    ("account.FinanceRequestBan", "telegram_chat_id"),
    ("account.GroupChallenge", "telegram_chat_id"),
    ("account.GamePlayLog", "telegram_chat_id"),
    ("account.ActivityProfile", "telegram_chat_id"),
    ("account.QuizRound", "telegram_chat_id"),
    ("account.BattlePet", "telegram_chat_id"),
    ("account.DailyBonus", "telegram_chat_id"),
    ("account.DailyQuest", "telegram_chat_id"),
    ("account.RouletteDailySpin", "telegram_chat_id"),
    ("account.MultiplierDiceGame", "telegram_chat_id"),
    ("account.WarningLog", "telegram_chat_id"),
    ("account.AdminGameCancel", "telegram_chat_id"),
    ("wordfilter.WordFilter", "chat_id"),
    ("scheduledmessage.ScheduledMessage", "chat_id"),
)
# در حالتِ کپی این‌ها کپی نمی‌شوند (کلیدِ یکتا به ردیفِ دیگری اشاره دارد / فقط سابقه است)
COPY_SKIP = {"account.MultiplierDiceGame"}
# در حالتِ کپی از تنظیماتِ گروهِ قدیم برداشته نمی‌شوند
GROUP_COPY_EXCLUDE = {"id", "telegram_chat_id", "name", "created_at", "is_active", "off", "subscription_until",
                      "admin_blocked", "admin_block_note"}

_pending: dict[int, dict] = {}
_bg: set = set()


class GroupMoveError(Exception):
    pass


def _model(label):
    from django.apps import apps
    return apps.get_model(label)


def _busy(chat_id: int) -> bool:
    try:
        from bot.dice_game import has_active_game
        if has_active_game(chat_id):
            return True
    except Exception:
        pass
    try:
        from bot import pv_dice
        if pv_dice.find_group_active_pv_games(chat_id):
            return True
    except Exception:
        pass
    try:
        from bot import multiplier_dice as md
        for g in list(md.ACTIVE_GAMES.values()):
            if g and int(g.get("group_id") or 0) == int(chat_id):
                return True
    except Exception:
        pass
    return False


def _parse_chat_id(arg: str) -> int | None:
    a = (arg or "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")).replace("−", "-")
    if not a.lstrip("-").isdigit() or " " in a:
        return None
    v = int(a)
    return v if v < 0 else -v


def inspect_move(old: int, new: int, *, check_busy: bool = True) -> dict:
    from account.models import BalanceIncreaseRequest, TelegramGroup, TelegramGroupMember, WalletTransaction, WithdrawalRequest

    if old == new:
        raise GroupMoveError("این شناسه‌ی همین گروه است؛ شناسه‌ی گروهِ «قدیم» را بدهید.")
    old_group = TelegramGroup.objects.filter(telegram_chat_id=old).first()
    if not old_group:
        raise GroupMoveError("گروهِ قدیم روی این ربات پیدا نشد (شناسه را چک کنید).")
    new_group = TelegramGroup.objects.filter(telegram_chat_id=new).first()
    if not new_group:
        raise GroupMoveError("ربات در این گروه نصب نیست؛ اول نصب کنید.")
    if check_busy and _busy(old):
        raise GroupMoveError("در گروهِ قدیم مسابقه‌ای در جریان است (گروهی، پیوی یا تاس ضریبی)؛ "
                             "بعد از تمام شدنش دوباره بزنید یا با «لغو بازی ها» ببندید.")
    if check_busy and _busy(new):
        raise GroupMoveError("در این گروه مسابقه‌ای در جریان است؛ بعد از تمام شدنش دوباره بزنید یا با «لغو بازی ها» ببندید.")
    members = TelegramGroupMember.objects.filter(telegram_chat_id=old)
    new_members = TelegramGroupMember.objects.filter(telegram_chat_id=new)
    return {
        "old": old, "new": new, "old_name": old_group.name or str(old), "new_name": new_group.name or str(new),
        "new_wallets": new_members.exclude(point=0).count(),
        "new_balance": int(new_members.aggregate(s=Sum("point"))["s"] or 0),
        "new_transactions": WalletTransaction.objects.filter(telegram_chat_id=new).count(),
        "wallets": members.exclude(point=0).count(),
        "balance": int(members.aggregate(s=Sum("point"))["s"] or 0),
        "debtors": members.filter(point__lt=0).count(),
        "transactions": WalletTransaction.objects.filter(telegram_chat_id=old).count(),
        "open_requests": (WithdrawalRequest.objects.filter(telegram_chat_id=old, status__in=OPEN_WITHDRAWAL).count()
                          + BalanceIncreaseRequest.objects.filter(telegram_chat_id=old, status__in=OPEN_INCREASE).count()),
    }


def _wipe_chat_rows(chat_id: int, grp) -> None:
    from account.models import LearnedResponse, Note
    for label, field in CHAT_MODELS:
        _model(label).objects.filter(**{field: chat_id}).delete()
    if grp is not None:
        LearnedResponse.objects.filter(group=grp).delete()
        Note.objects.filter(group=grp).delete()


def _copy_rows(label: str, field: str, old: int, new: int, *, extra: dict | None = None) -> int:
    model = _model(label)
    auto_fields = [f for f in model._meta.concrete_fields if getattr(f, "auto_now_add", False) or getattr(f, "auto_now", False)]
    saved = [(f, f.auto_now_add, f.auto_now) for f in auto_fields]
    for f in auto_fields:                       # تاریخ‌ها همان تاریخِ اصلی بمانند
        f.auto_now_add = False
        f.auto_now = False
    n, batch = 0, []
    try:
        for row in model.objects.filter(**{field: old}).iterator(chunk_size=1000):
            row.pk = None
            row._state.adding = True
            setattr(row, field, new)
            for k, v in (extra or {}).items():
                setattr(row, k, v)
            batch.append(row)
            if len(batch) >= 1000:
                model.objects.bulk_create(batch)
                n += len(batch)
                batch = []
        if batch:
            model.objects.bulk_create(batch)
            n += len(batch)
    finally:
        for f, a, b in saved:
            f.auto_now_add, f.auto_now = a, b
    return n


def move_group_sync(old: int, new: int, by: int | None = None, *, wipe_old: bool, check_busy: bool = True) -> dict:
    from account.models import (BalanceIncreaseRequest, LearnedResponse, License, Note, TelegramGroup,
                                WithdrawalRequest)

    info = inspect_move(old, new, check_busy=check_busy)
    with transaction.atomic():
        old_grp = TelegramGroup.objects.select_for_update().get(telegram_chat_id=old)
        new_grp = TelegramGroup.objects.select_for_update().get(telegram_chat_id=new)
        new_name = new_grp.name or old_grp.name
        _wipe_chat_rows(new, new_grp)

        if wipe_old:
            # جابه‌جاییِ واقعی: ردیفِ گروهِ قدیم (با کلیدش) گروهِ جدید می‌شود؛ همه‌ی FKها همراهش می‌آیند
            License.objects.filter(used_by_group=new_grp).update(used_by_group=old_grp)
            subs = [d for d in (old_grp.subscription_until, new_grp.subscription_until) if d]
            sub = max(subs) if subs else None
            new_grp.delete()
            old_grp.telegram_chat_id = new
            old_grp.name = new_name or ""
            old_grp.off = False
            old_grp.is_active = True
            old_grp.subscription_until = sub
            old_grp.save()
            for label, field in CHAT_MODELS:
                _model(label).objects.filter(**{field: old}).update(**{field: new})
            moved = {"mode": "move"}
        else:
            for f in TelegramGroup._meta.concrete_fields:
                if f.name not in GROUP_COPY_EXCLUDE:
                    setattr(new_grp, f.name, getattr(old_grp, f.name))
            new_grp.off = False
            new_grp.save()
            counts = {}
            for label, field in CHAT_MODELS:
                if label in COPY_SKIP:
                    continue
                extra = {"group": new_grp} if label == "account.TelegramGroupMember" else None
                counts[label.split(".")[-1]] = _copy_rows(label, field, old, new, extra=extra)
            for row in LearnedResponse.objects.filter(group=old_grp):
                LearnedResponse.objects.create(group=new_grp, trigger=row.trigger, response=row.response)
            for row in Note.objects.filter(group=old_grp):
                row.pk = None
                row._state.adding = True
                row.group = new_grp
                row.save()
            moved = {"mode": "copy", "counts": counts}

        cancelled = WithdrawalRequest.objects.filter(telegram_chat_id=new, status__in=OPEN_WITHDRAWAL).update(status="cancelled")
        cancelled += BalanceIncreaseRequest.objects.filter(telegram_chat_id=new, status__in=OPEN_INCREASE).update(status="cancelled")

    from bot.cache_manager import forget_group_cache, reload_group_cache_sync
    try:
        if wipe_old:
            forget_group_cache(old)
        reload_group_cache_sync(new)
        _move_ram_state(old, new, wipe_old)
    except Exception:
        logger.exception("group move: cache refresh failed old=%s new=%s", old, new)
    logger.warning("group move done old=%s new=%s by=%s wipe_old=%s wallets=%s balance=%s replaced_new_balance=%s",
                   old, new, by, wipe_old, info["wallets"], info["balance"], info["new_balance"])
    return {**info, **moved, "cancelled_requests": cancelled, "wipe_old": wipe_old}


def _move_ram_state(old: int, new: int, wipe_old: bool) -> None:
    """کش‌های رمِ ماژول‌های تازه (خصوصیِ مالک، قفلِ وسطِ بازی، پنلِ پیوی …)."""
    from bot import cache as bot_cache
    from bot import live_game_lock, owner_privacy
    if old in owner_privacy._HIDDEN:
        owner_privacy._HIDDEN.add(new)
        if wipe_old:
            owner_privacy._HIDDEN.discard(old)
    if old in live_game_lock.LIVE_GAME_LOCK:
        live_game_lock.LIVE_GAME_LOCK[new] = live_game_lock.LIVE_GAME_LOCK[old]
        if wipe_old:
            live_game_lock.LIVE_GAME_LOCK.pop(old, None)
    if wipe_old:
        for uid, gid in list(bot_cache.PV_PANEL_GROUP.items()):
            if gid == old:
                bot_cache.PV_PANEL_GROUP[uid] = new
    try:
        from bot import battle_pets, daily_rewards
        battle_pets.forget_cfg(new)
        battle_pets.forget_cfg(old)
        daily_rewards._ENABLED["ts"] = 0.0          # دقیقه‌ی بعد دوباره خوانده شود
    except Exception:
        pass


# ─── متن‌ها ──────────────────────────────────────────────────────────────────

def summary_text(info: dict) -> str:
    return (f"🏷 گروه قدیم: {rc.esc(info['old_name'])}\n🆔 <code>{info['old']}</code>\n────────────\n"
            f"👛 حساب‌های دارای موجودی: <code>{info['wallets']:,}</code>\n"
            f"💰 مجموع موجودی: <code>{info['balance']:,}</code> سکه\n"
            f"🔻 بدهکار: <code>{info['debtors']:,}</code>\n"
            f"🧾 تراکنش‌ها: <code>{info['transactions']:,}</code>\n"
            f"⏳ درخواست‌های باز (در گروه جدید لغو می‌شوند): <code>{info['open_requests']:,}</code>")


def new_group_warning(info: dict) -> str:
    if not (info["new_wallets"] or info["new_transactions"] or info["new_balance"]):
        return "ℹ️ گروه جدید خالی است؛ چیزی از آن پاک نمی‌شود."
    return ("⚠️ گروه جدید خالی نیست. با انتقال، همه‌ی داده‌های فعلی‌اش پاک می‌شود تا دقیقاً مثلِ گروهِ قدیم شود "
            "(موجودی‌ها جمع نمی‌شوند):\n"
            f"   👛 <code>{info['new_wallets']:,}</code> حساب دارای موجودی · 💰 <code>{info['new_balance']:,}</code> سکه · "
            f"🧾 <code>{info['new_transactions']:,}</code> تراکنش")


def confirm_text(info: dict) -> str:
    return ("📦 <b>انتقال حساب</b>\n"
            f"به گروه جدید: {rc.esc(info['new_name'])}\n🆔 <code>{info['new']}</code>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"{summary_text(info)}\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"{new_group_warning(info)}\n\n"
            "❓ داده‌های گروه قدیم بعد از انتقال پاک شود؟\n"
            "• «دست نخورد»: هیچ چیزِ گروه قدیم عوض نمی‌شود (موجودی‌ها آنجا هم می‌ماند).\n"
            "• «پاک شود»: همه‌ی حساب‌ها و داده‌ها به گروه جدید منتقل و گروه قدیم خالی می‌شود.\n\n"
            f"تا {CONFIRM_TTL // 60} دقیقه‌ی دیگر یکی از دکمه‌ها را بزنید.")


def _kb():
    from aiogram.types import InlineKeyboardMarkup
    from bot.button_emoji import btn
    return InlineKeyboardMarkup(inline_keyboard=[
        [btn("انتقال بده — گروه قدیم دست نخورد", "gm_move_keep", callback_data="gmv:keep")],
        [btn("انتقال بده — داده‌ی گروه قدیم پاک شود", "gm_move_wipe", callback_data="gmv:wipe")],
        [btn("انصراف", "rw_cancel", callback_data="gmv:no")],
    ])


# ─── دستور و تأیید ──────────────────────────────────────────────────────────

def is_command(text) -> bool:
    t = " ".join((text or "").split())
    return t == CMD_MOVE or t.startswith(CMD_MOVE + " ")


async def handle(message) -> bool:
    if not is_command(message.text):
        return False
    uid, cid = int(message.from_user.id), int(message.chat.id)
    if not rc.is_creator(uid):
        await rc.reply(message, CREATOR_ONLY_TEXT)
        return True
    arg = " ".join(message.text.split())[len(CMD_MOVE):].strip()
    if not arg:
        await rc.reply(message, USAGE_TEXT)
        return True
    old = _parse_chat_id(arg)
    if old is None:
        await rc.reply(message, "⚠️ شناسه‌ی گروه باید عدد باشد.\n\n" + USAGE_TEXT)
        return True
    try:
        info = await sync_to_async(inspect_move)(old, cid)
    except GroupMoveError as exc:
        await rc.reply(message, f"❌ {rc.esc(str(exc))}")
        return True
    sent = await rc.send(message.bot, uid, confirm_text(info), markup=_kb())
    if not sent:
        await rc.reply(message, "❌ نتوانستم در پیوی پیام بدهم. در پیوی ربات /start بزنید و دوباره بفرستید.")
        return True
    _pending[uid] = {"old": old, "new": cid, "ts": time.time()}
    await rc.reply(message, "📩 خلاصه و دکمه‌های تأیید به پیوی شما فرستاده شد.")
    return True


async def handle_callback(cb) -> None:
    uid = int(cb.from_user.id)
    action = (cb.data or "").split(":", 1)[1] if ":" in (cb.data or "") else ""
    if not rc.is_creator(uid):
        await cb.answer(CREATOR_ONLY_TEXT, show_alert=True)
        return
    rec = _pending.pop(uid, None)
    chat_id, mid = cb.message.chat.id, cb.message.message_id
    if action == "no":
        await cb.answer()
        await rc.edit(cb.bot, chat_id, mid, "❌ انتقال لغو شد؛ چیزی عوض نشد." if rec else "ℹ️ انتقالی در انتظار نبود.")
        return
    if not rec or time.time() - rec["ts"] > CONFIRM_TTL:
        await cb.answer()
        await rc.edit(cb.bot, chat_id, mid, "⚠️ این درخواست منقضی شده. در گروه جدید دوباره «انتقال حساب …» را بزنید.")
        return
    wipe_old = action == "wipe"
    await cb.answer("⏳ در حال انتقال…")
    await rc.edit(cb.bot, chat_id, mid, "⏳ در حال انتقال…")
    try:
        done = await sync_to_async(move_group_sync)(rec["old"], rec["new"], uid, wipe_old=wipe_old)
    except GroupMoveError as exc:
        await rc.edit(cb.bot, chat_id, mid, f"❌ انتقال انجام نشد و چیزی عوض نشد.\n{rc.esc(str(exc))}")
        return
    except Exception:
        logger.exception("group move failed old=%s new=%s", rec["old"], rec["new"])
        await rc.edit(cb.bot, chat_id, mid, "❌ انتقال با خطا روبه‌رو شد و چیزی عوض نشد.")
        return
    extra = ""
    if done["cancelled_requests"]:
        extra += f"\n⏳ {done['cancelled_requests']:,} درخواستِ باز در گروه جدید لغو شد؛ کاربران دوباره درخواست بدهند."
    old_line = ("🗑 داده‌های گروه قدیم به گروه جدید منتقل شد و گروه قدیم خالی است." if wipe_old
                else "📁 گروه قدیم دست نخورد (موجودی‌ها آنجا هم هنوز هست).")
    await rc.edit(cb.bot, chat_id, mid, "✅ <b>انتقال انجام شد.</b>\n" f"{summary_text(done)}\n────────────\n"
                  "گروه جدید حالا دقیقاً مثلِ گروه قدیم است.\n" + old_line + extra)
    await rc.send(cb.bot, rec["new"], "✅ حساب‌ها، ادمین‌ها و تنظیمات از گروه قبلی به این گروه منتقل شد.")


# ─── ارتقای خودکار به سوپرگروه ─────────────────────────────────────────────

def _ensure_new_group_sync(old: int, new: int) -> bool:
    """ردیفِ گروهِ جدید برای انتقال لازم است؛ اگر هنوز ساخته نشده بساز."""
    from account.models import TelegramGroup
    if not TelegramGroup.objects.filter(telegram_chat_id=old).exists():
        return False
    TelegramGroup.objects.get_or_create(telegram_chat_id=new, defaults={"name": ""})
    return True


_migrating: set[int] = set()


async def migrate_supergroup(bot, old: int, new: int) -> None:
    if old in _migrating:
        return
    _migrating.add(old)
    try:
        if not await sync_to_async(_ensure_new_group_sync)(old, new):
            return
        try:
            from bot import cancel_all_games
            await cancel_all_games.cancel_all(bot, old, reason="گروه به سوپرگروه ارتقا یافت")
        except Exception:
            logger.exception("supergroup migrate: cancel games failed old=%s", old)
        done = await sync_to_async(move_group_sync)(old, new, None, wipe_old=True, check_busy=False)
        logger.warning("supergroup migrated old=%s new=%s wallets=%s balance=%s", old, new, done["wallets"], done["balance"])
        await rc.send(bot, new, "✅ گروه به سوپرگروه ارتقا یافت و همه‌ی حساب‌ها، موجودی‌ها و تنظیمات به‌طور خودکار منتقل شد.")
    except Exception:
        logger.exception("supergroup migrate failed old=%s new=%s", old, new)
    finally:
        _migrating.discard(old)


def spawn_migration(bot, old: int, new: int) -> None:
    task = asyncio.get_running_loop().create_task(migrate_supergroup(bot, int(old), int(new)))
    _bg.add(task)
    task.add_done_callback(_bg.discard)
