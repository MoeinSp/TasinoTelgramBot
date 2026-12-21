"""تاس ضریبیِ تک‌نفره در پیوی ربات — پورت از باتِ روبیکا (۲۰۲۶-۱۲).

قوانین:
• تک‌نفره در پیوی؛ ۱ تا ۵ راند. هدف: جمعِ تاس‌ها حداقل win_target(راند) = ۴/۸/۱۱/۱۵/۱۸
  (همان «میانگینِ بیشتر از ۳.۵»).
  - میانگین > ۳.۵: بردِ ۲ برابر منهای کارمزدِ گروه
  - میانگین < ۳.۵: باختِ کامل
  - میانگین == ۳.۵: تساوی (استردادِ ۱۰۰٪) — فقط راندِ زوج
• برای هر حرکت ۳۰ دقیقه وقت؛ بعدش ربات تاس‌های باقی‌مانده را خودش می‌اندازد و نتیجه‌ی
  واقعی حساب می‌شود (نه باخت).
• قفلِ بازی در پیوی: وسطِ بازی دستورِ دیگری اجرا نمی‌شود؛ هم‌زمان با مسابقه‌ی پیوی/گروهی
  نمی‌شود (pv_dice.user_busy_label «multiplier» برمی‌گرداند).
• ۱۰۰٪ سود/ضرر با مالک است؛ در لیگ و چالش حساب نمی‌شود؛ در گردونه فقط بازیِ کامل با برد/باخت.

پایداری: ورودی همان اول کسر می‌شود؛ بازیِ زنده در Redis (کشِ جنگو) ذخیره می‌شود و بعد از
ری‌استارت با مهلتِ تازه ادامه پیدا می‌کند. ثبتِ نتیجه idempotent است (bet_tx_id یکتا):
اگر دیتابیس خطا داد بازی در صفِ «در حالِ ثبت» می‌ماند و دوباره امتحان می‌شود.

نسخه‌ی تلگرام: دکمه‌ها پیامِ بازی را درجا ویرایش می‌کنند و نتیجه در همان پیام می‌ماند.
"""
from __future__ import annotations

import asyncio
import logging
import re
import secrets
import time
import uuid

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from asgiref.sync import sync_to_async
from django.core.cache import cache

from bot import rewards_common as rc

logger = logging.getLogger(__name__)

_CACHE_ACTIVE = "tg_multiplier_dice:active:v1"
_CACHE_PENDING = "tg_multiplier_dice:pending:v1"
_STATE_TTL = 2 * 86400
_CFG_TTL = 60

DEFAULT_MIN_BET = 10
DEFAULT_MAX_BET = 10000
DEFAULT_FEE_PERCENT = 10
DEFAULT_MAX_ROUNDS = 5
MOVE_TTL = 30 * 60
MOVE_TTL_FA = "۳۰ دقیقه"
NOT_COUNTED_LINE = "ℹ️ تاس ضریبی برای لیگ و چالش حساب نمی‌شود."
RETRY_EVERY = 15
REFUND_MARKER = "بازگشت ورودی"
BET_DESC = "ورودی تاس ضریبی"
QUICK_AMOUNTS = (50, 100, 150, 300, 500)

DICE_FACES = {1: "⚀", 2: "⚁", 3: "⚂", 4: "⚃", 5: "⚄", 6: "⚅"}

_user_locks: dict[int, asyncio.Lock] = {}
_drafts: dict[int, dict] = {}              # uid → {"rounds", "amount", "group_id"}
_waiting: dict[int, dict] = {}             # uid → {"kind", "group_id", "ts"}
ACTIVE_GAMES: dict[int, dict] = {}         # uid → game
_PENDING_FINISH: dict[str, dict] = {}      # str(game_no) → game
_watchdogs: set[str] = set()
_finishing_now: set[str] = set()
_restored = False
_retry_task: asyncio.Task | None = None
_CFG: dict[int, tuple[float, dict]] = {}


def is_in_active_multiplier_game(user_id) -> bool:
    try:
        game = ACTIVE_GAMES.get(int(user_id))
    except (TypeError, ValueError):
        return False
    return bool(game) and game.get("status") == "playing"


def get_active_game(user_id) -> dict | None:
    try:
        return ACTIVE_GAMES.get(int(user_id))
    except (TypeError, ValueError):
        return None


def _lock(uid: int) -> asyncio.Lock:
    lk = _user_locks.get(uid)
    if lk is None:
        lk = _user_locks[uid] = asyncio.Lock()
    return lk


def _spawn(coro) -> asyncio.Task | None:
    try:
        return asyncio.get_running_loop().create_task(coro)
    except RuntimeError:
        coro.close()
        return None


def _digits(text: str) -> int | None:
    clean = re.sub(r"[^\d]", "", rc.normalize(text or ""))
    return int(clean) if clean else None


def _int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# ─── پایداری ────────────────────────────────────────────────────────────────

def _persist() -> None:
    try:
        cache.set(_CACHE_ACTIVE, {str(k): v for k, v in ACTIVE_GAMES.items()}, timeout=_STATE_TTL)
        cache.set(_CACHE_PENDING, dict(_PENDING_FINISH), timeout=_STATE_TTL)
    except Exception:
        logger.exception("multiplier dice persist failed")


async def ensure_restored(bot) -> None:
    """بارِ اول بعد از استارت: بازی‌های زنده و ثبت‌نشده را از Redis برمی‌گرداند."""
    global _restored
    if _restored:
        return
    _restored = True
    try:
        active = await sync_to_async(cache.get)(_CACHE_ACTIVE)
        pending = await sync_to_async(cache.get)(_CACHE_PENDING)
    except Exception:
        logger.exception("multiplier dice restore failed")
        return
    resumed = []
    if isinstance(active, dict):
        for k, game in active.items():
            if not isinstance(game, dict):
                continue
            uid = _int(k)
            if not uid or uid in ACTIVE_GAMES:
                continue
            if game.get("status") == "playing":
                game["move_deadline"] = time.time() + MOVE_TTL
                ACTIVE_GAMES[uid] = game
                resumed.append(uid)
            elif game.get("status") == "finishing":
                _PENDING_FINISH.setdefault(str(game["game_no"]), game)
    if isinstance(pending, dict):
        for key, game in pending.items():
            if isinstance(game, dict):
                _PENDING_FINISH.setdefault(str(key), game)
    if not resumed and not _PENDING_FINISH:
        return
    logger.info("multiplier dice restored games=%s pending=%s", len(resumed), len(_PENDING_FINISH))
    _persist()
    for uid in resumed:
        game = ACTIVE_GAMES[uid]
        _ensure_watchdog(bot, uid, game["id"])
        msg = await rc.send(bot, uid, "🔄 ربات دوباره راه‌اندازی شد؛ تاس ضریبیِ شما سرِ جایش است و "
                                      f"{MOVE_TTL_FA} مهلتِ تازه دارید.\n\n" + active_text(game),
                            markup=kb_active(game))
        if msg:
            game["msg_id"] = msg.message_id
    if _PENDING_FINISH:
        _ensure_retry(bot)


# ─── تنظیمات ────────────────────────────────────────────────────────────────

def _settings_sync(cid: int) -> dict:
    row = rc.group_values_sync(cid, "pv_multiplier_dice_enabled", "pv_multiplier_min_bet",
                               "pv_multiplier_max_bet", "pv_multiplier_fee_percent",
                               "pv_multiplier_max_rounds", "name")
    return {
        "enabled": bool(row.get("pv_multiplier_dice_enabled")),
        "min_bet": int(row.get("pv_multiplier_min_bet") or DEFAULT_MIN_BET),
        "max_bet": int(row.get("pv_multiplier_max_bet") or DEFAULT_MAX_BET),
        "fee_percent": int(row.get("pv_multiplier_fee_percent") if row.get("pv_multiplier_fee_percent") is not None
                           else DEFAULT_FEE_PERCENT),
        "max_rounds": min(5, max(1, int(row.get("pv_multiplier_max_rounds") or DEFAULT_MAX_ROUNDS))),
        "title": str(row.get("name") or cid),
        "exists": bool(row),
    }


async def get_settings(cid: int, fresh: bool = False) -> dict:
    hit = _CFG.get(cid)
    if hit and not fresh and time.time() - hit[0] < _CFG_TTL:
        return hit[1]
    data = await sync_to_async(_settings_sync)(cid)
    _CFG[cid] = (time.time(), data)
    return data


async def set_settings(cid: int, **kw) -> dict:
    fields = {}
    if "enabled" in kw:
        fields["pv_multiplier_dice_enabled"] = bool(kw["enabled"])
    if "min_bet" in kw:
        fields["pv_multiplier_min_bet"] = max(1, int(kw["min_bet"]))
    if "max_bet" in kw:
        fields["pv_multiplier_max_bet"] = max(1, int(kw["max_bet"]))
    if "fee_percent" in kw:
        fields["pv_multiplier_fee_percent"] = max(0, min(100, int(kw["fee_percent"])))
    if "max_rounds" in kw:
        fields["pv_multiplier_max_rounds"] = max(1, min(5, int(kw["max_rounds"])))
    if fields:
        await sync_to_async(rc.group_update_sync)(cid, **fields)
    return await get_settings(cid, fresh=True)


def _user_groups_sync(uid: int, extra_ids=()) -> list[dict]:
    """گروه‌هایی که کاربر در آن‌ها کیف‌پول دارد (+ گروهِ پنلِ پیوی و extra_ids)."""
    from account.models import TelegramGroup, TelegramGroupMember
    from bot import cache as bot_cache
    from bot.cache_manager import is_owner
    try:
        from bot.pv_finance_panel import get_finance_group
        fg = get_finance_group(uid) or bot_cache.PV_PANEL_GROUP.get(uid)
    except Exception:
        fg = bot_cache.PV_PANEL_GROUP.get(uid)
    ids = set(TelegramGroupMember.objects.filter(telegram_user_id=uid)
              .values_list("telegram_chat_id", flat=True)[:200])
    ids.update(int(c) for c in extra_ids)
    if fg:
        ids.add(int(fg))
    rows = TelegramGroup.objects.filter(telegram_chat_id__in=ids).values_list(
        "telegram_chat_id", "name", "pv_multiplier_dice_enabled")
    out = [{"chat_id": int(cid), "name": str(name or cid), "enabled": bool(en),
            "owner": bool(is_owner(int(cid), uid)) or rc.is_creator(uid),
            "session": int(cid) == int(fg or 0)} for cid, name, en in rows]
    out.sort(key=lambda r: (not r["session"], r["name"]))
    return out


def _pick(groups: list[dict]) -> tuple[int | None, list[dict]]:
    for g in groups:
        if g["session"]:
            return g["chat_id"], groups
    if len(groups) == 1:
        return groups[0]["chat_id"], groups
    return None, groups


def _owned_chat_ids(uid: int) -> list[int]:
    from bot import cache as bot_cache
    return [int(c) for c, o in list(bot_cache.OWNER_CACHE.items()) if int(o or 0) == uid]


async def resolve_play_group(uid: int) -> tuple[int | None, list[dict]]:
    groups = [g for g in await sync_to_async(_user_groups_sync)(uid) if g["enabled"]]
    return _pick(groups)


async def resolve_owner_group(uid: int) -> tuple[int | None, list[dict]]:
    groups = [g for g in await sync_to_async(_user_groups_sync)(uid, _owned_chat_ids(uid)) if g["owner"]]
    return _pick(groups)


def _balance_sync(cid: int, uid: int) -> tuple[int, int]:
    from account.models import TelegramGroupMember
    from bot.finance import get_pending_withdrawal_sum
    m = TelegramGroupMember.objects.filter(telegram_chat_id=cid, telegram_user_id=uid).values("point").first()
    return int((m or {}).get("point") or 0), int(get_pending_withdrawal_sum(cid, uid) or 0)


# ─── قوانین ─────────────────────────────────────────────────────────────────

def win_target(rounds: int) -> int:
    return (7 * int(rounds)) // 2 + 1


def tie_total(rounds: int) -> int | None:
    return (7 * int(rounds)) // 2 if int(rounds) % 2 == 0 else None


def win_payout(amount: int, fee_percent: int) -> int:
    return amount * 2 - round(amount * int(fee_percent) / 100)


def judge(rolls: list[int], rounds: int, *, timed_out: bool = False) -> str:
    if timed_out or len(rolls) < rounds:
        return "lose"
    twice = 2 * sum(rolls)
    if twice > 7 * rounds:
        return "win"
    if twice < 7 * rounds:
        return "lose"
    return "tie"


def progress_hint(rolls: list[int], rounds: int) -> str:
    total, left = sum(rolls), int(rounds) - len(rolls)
    target, tie = win_target(rounds), tie_total(rounds)
    need = target - total
    if left <= 0:
        return ""
    if need <= left:
        return "✅ بردت قطعی شده؛ تاس‌های باقی را بریز تا بازی تمام شود."
    if need > 6 * left:
        if tie is not None and left <= tie - total <= 6 * left:
            return f"⚪️ دیگه به {target} نمی‌رسی؛ فقط اگه جمع دقیقاً {tie} بشه مساوی می‌شه."
        return f"🔴 دیگه به {target} نمی‌رسی؛ تاس‌های باقی را بریز تا بازی تمام شود."
    if left == 1:
        return f"🎯 برای برد، تاسِ آخر باید {need} یا بیشتر بیاد."
    return f"🎯 برای برد، {left} تاسِ باقی باید جمعاً {need} یا بیشتر بیارن."


# ─── متن‌ها و دکمه‌ها ─────────────────────────────────────────────────────────

def admin_text(cfg: dict) -> str:
    st = "🟢 روشن و فعال" if cfg.get("enabled") else "🔴 خاموش"
    return "\n".join([
        "⚙️ <b>پنلِ مدیریتِ تاس ضریبی (مالک)</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"📍 گروه: <b>{rc.esc(cfg.get('title', '—'))}</b>",
        f"🔘 وضعیت: <b>{st}</b>",
        f"🎯 حداقل مبلغِ شرط: <b>{cfg['min_bet']:,} سکه</b>",
        f"🔝 سقفِ مبلغِ شرط: <b>{cfg['max_bet']:,} سکه</b>",
        f"📊 حقِ واسطه (کارمزدِ گروه): <b>{cfg['fee_percent']}٪</b>",
        f"🎲 حداکثر راندِ مجاز: <b>{cfg['max_rounds']} راند</b>",
        "━━━━━━━━━━━━━━━━━━",
        "برای تغییرِ هر بخش، روی دکمه‌ی موردنظر بزنید.",
    ])


def kb_admin(cid: int, cfg: dict) -> InlineKeyboardMarkup:
    B = InlineKeyboardButton
    toggle = (B(text="⛔️ خاموش کردن", callback_data=f"mp:off:{cid}") if cfg.get("enabled")
              else B(text="✅ روشن کردن", callback_data=f"mp:on:{cid}"))
    return InlineKeyboardMarkup(inline_keyboard=[
        [toggle],
        [B(text=f"🎯 حداقل: {cfg['min_bet']:,}", callback_data=f"mp:min:{cid}"),
         B(text=f"🔝 سقف: {cfg['max_bet']:,}", callback_data=f"mp:max:{cid}")],
        [B(text=f"📊 کارمزد: {cfg['fee_percent']}٪", callback_data=f"mp:fee:{cid}"),
         B(text=f"🎲 سقفِ راند: {cfg['max_rounds']}", callback_data=f"mp:rnd:{cid}")],
        [B(text="🔄 به‌روزرسانی", callback_data=f"mp:ref:{cid}"),
         B(text="🎮 تستِ منوی بازی", callback_data=f"mp:usr_menu:{cid}")],
    ])


def menu_text(cfg: dict, balance: int, rounds: int, amount: int) -> str:
    target, tie = win_target(rounds), tie_total(rounds)
    payout = win_payout(amount, cfg.get("fee_percent", 0))
    lose_max = target - 1 if tie is None else tie - 1
    lines = [
        "🎲 <b>تاس ضریبی</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"📍 گروه: <b>{rc.esc(cfg.get('title', '—'))}</b>",
        f"💳 موجودی: <b>{balance:,} سکه</b>",
        "",
        f"• تعدادِ راند: <b>{rounds}</b>",
        f"• مبلغِ شرط: <b>{amount:,} سکه</b>",
        "",
        "📈 <b>قوانین:</b>",
        f"• جمعِ تاس‌ها {target} یا بیشتر (میانگین بالای ۳.۵): برد — واریزِ <b>{payout:,} سکه</b>",
    ]
    if tie is not None:
        lines.append(f"• جمع دقیقاً {tie} (میانگین ۳.۵): مساوی — کلِ شرط بی‌کسر برمی‌گردد")
    lines += [
        f"• جمع {lose_max} یا کمتر: باخت",
        "",
        f"⏱ مهلتِ هر پرتاب: {MOVE_TTL_FA} (بعدش ربات خودش می‌اندازد) | «🎲 همه» = همه‌ی تاس‌ها یک‌جا",
        f"⚙️ بازه‌ی شرط: {cfg['min_bet']:,} تا {cfg['max_bet']:,} سکه",
        "━━━━━━━━━━━━━━━━━━",
        "راند و مبلغ را انتخاب کنید و «🎲 شروع بازی» را بزنید، یا بنویسید:",
        f"<code>تاس ضریبی {amount} {rounds}</code>",
        "",
        NOT_COUNTED_LINE,
    ]
    return "\n".join(lines)


def kb_menu(cid: int, rounds: int, amount: int, max_rounds: int) -> InlineKeyboardMarkup:
    B = InlineKeyboardButton
    round_row = [B(text=(f"🔹 {r}" if r == rounds else str(r)) + " راند",
                   callback_data=f"mp:sr:{cid}:{r}:{amount}") for r in range(1, max_rounds + 1)]
    amt_btns = [B(text=(f"🔸 {a:,}" if a == amount else f"{a:,}"), callback_data=f"mp:sa:{cid}:{rounds}:{a}")
                for a in QUICK_AMOUNTS]
    return InlineKeyboardMarkup(inline_keyboard=[
        round_row,
        amt_btns[:3],
        amt_btns[3:] + [B(text="✏️ مبلغِ دلخواه", callback_data=f"mp:custom_amt:{cid}")],
        [B(text="🎲 شروع بازی", callback_data=f"mp:start:{cid}:{rounds}:{amount}")],
    ])


def active_text(game: dict) -> str:
    total_rounds = game["total_rounds"]
    rolls = game.get("rolls") or []
    left = max(0, int(float(game.get("move_deadline") or 0) - time.time()))
    lines = [f"🎲 <b>تاس ضریبی · راند {min(len(rolls) + 1, total_rounds)} از {total_rounds}</b>",
             "━━━━━━━━━━━━━━━━━━"]
    if game.get("group_name"):
        lines.append(f"📍 گروه: <b>{rc.esc(game['group_name'])}</b>")
    lines.append(f"💰 شرط: <b>{game['bet_amount']:,} سکه</b> · هدف: جمعِ <b>{win_target(total_rounds)}</b> یا بیشتر")
    if rolls:
        lines.append(f"🎲 تاس‌ها: {' · '.join(f'{DICE_FACES[r]} {r}' for r in rolls)} ← جمع <b>{sum(rolls)}</b>")
    else:
        lines.append("🎲 تاس‌ها: هنوز تاسی نریختی")
    lines += [progress_hint(rolls, total_rounds), f"⏳ وقتِ این پرتاب: <b>{left // 60}:{left % 60:02d}</b>",
              "━━━━━━━━━━━━━━━━━━", "👇 دکمه‌ی «🎲 تاس» را بزن یا بنویس «تاس»"]
    return "\n".join(x for x in lines if x)


def kb_active(game: dict) -> InlineKeyboardMarkup:
    from bot.button_emoji import btn
    remaining = int(game["total_rounds"]) - len(game.get("rolls") or [])
    row = [btn("تاس", "rw_mult_roll", callback_data="mp:act:roll:1")]
    if remaining > 1:
        row.append(InlineKeyboardButton(text=f"🎲 همه ({remaining})", callback_data=f"mp:act:roll:{remaining}"))
    return InlineKeyboardMarkup(inline_keyboard=[row, [InlineKeyboardButton(
        text="📊 وضعیتِ بازی", callback_data="mp:act:st")]])


def kb_result(gid: int, rounds: int, amount: int) -> InlineKeyboardMarkup:
    from bot.button_emoji import btn
    return InlineKeyboardMarkup(inline_keyboard=[
        [btn("یک دستِ دیگر با همین شرط", "rw_mult_new", callback_data=f"mp:start:{gid}:{rounds}:{amount}")],
        [InlineKeyboardButton(text="⚙️ تغییرِ شرط / راند", callback_data=f"mp:usr_menu:{gid}")],
    ])


def kb_groups(groups: list[dict], *, owner: bool, rounds: int = 1, amount: int = 0) -> InlineKeyboardMarkup:
    rows = []
    for g in groups[:8]:
        name = g["name"] if len(g["name"]) <= 23 else g["name"][:22] + "…"
        if owner:
            data, label = f"mp:ref:{g['chat_id']}", f"⚙️ {name}"
        elif amount:
            data, label = f"mp:sa:{g['chat_id']}:{rounds}:{amount}", f"🎲 {name}"
        else:
            data, label = f"mp:usr_menu:{g['chat_id']}", f"🎲 {name}"
        rows.append([InlineKeyboardButton(text=label, callback_data=data)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def start_error_text(exc) -> str:
    msg = str(exc or "")
    if "withdrawal_locked" in msg:
        return "⛔️ تا وقتی درخواستِ تسویه‌ی باز دارید نمی‌توانید بازی را شروع کنید."
    if "insufficient" in msg:
        return "❌ موجودیِ قابل‌استفاده‌ی شما برای این شرط کافی نیست."
    return "⚠️ شروعِ بازی ناموفق بود؛ چند لحظه بعد دوباره امتحان کنید."


# ─── دیتابیس ─────────────────────────────────────────────────────────────────

def start_game_sync(cid: int, uid: int, amount: int, rounds: int) -> tuple[int, int]:
    """کسرِ شرط در لحظه‌ی شروع و ثبتِ ردیفِ ورودی. خروجی (شناسه‌ی ردیف = شماره‌ی بازی، موجودی)."""
    from django.db import transaction
    from account.models import WalletTransaction
    from bot.finance import _get_or_create_member

    amount = int(amount)
    with transaction.atomic():
        total, _free = rc.free_balance_locked(cid, uid)
        from bot.finance import get_pending_withdrawal_sum
        if int(get_pending_withdrawal_sum(cid, uid) or 0) > 0:
            raise RuntimeError("withdrawal_locked")
        if total < amount:
            raise RuntimeError("insufficient")
        m = _get_or_create_member(cid, uid, for_update=True)
        m.point = int(m.point or 0) - amount
        m.save(update_fields=["point"])
        tx = WalletTransaction.objects.create(
            telegram_chat_id=cid, telegram_user_id=uid, type="bet", amount=amount,
            balance_after=m.point, description=f"{BET_DESC} ({rounds} راند)")
        return int(tx.id), int(m.point)


def finish_game_sync(cid: int, uid: int, amount: int, rounds: int, rolls: list[int],
                     fee_percent: int, game_no: int, timed_out: bool = False) -> dict:
    """ثبتِ اتمام — idempotent روی game_no. اگر قبلاً ثبت شده همان برمی‌گردد (fresh=False)."""
    from django.db import transaction
    from account.models import MultiplierDiceGame
    from bot.finance import _get_or_create_member, _log_tx

    amount = int(amount)
    with transaction.atomic():
        m = _get_or_create_member(cid, uid, for_update=True)
        done = MultiplierDiceGame.objects.filter(bet_tx_id=int(game_no)).first()
        if done:
            return {"result": done.result, "payout": int(done.payout), "fee": int(done.fee_amount),
                    "final_balance": int(m.point or 0), "fresh": False}
        result = judge(rolls, rounds, timed_out=timed_out)
        fee = payout = 0
        desc = ""
        if result == "win":
            fee = round(amount * int(fee_percent) / 100)
            payout = amount * 2 - fee
            desc = f"برد تاس ضریبی #{game_no}"
        elif result == "tie":
            payout = amount
            desc = f"{REFUND_MARKER} تساوی تاس ضریبی #{game_no}"
        if payout:
            m.point = int(m.point or 0) + payout
            m.save(update_fields=["point"])
            _log_tx(cid, uid, "win", payout, m.point, description=desc)
        total = sum(rolls)
        MultiplierDiceGame.objects.create(
            telegram_chat_id=cid, telegram_user_id=uid, bet_tx_id=int(game_no), bet_amount=amount,
            rounds=rounds, dice_values=list(rolls), total_score=total,
            average_score=round(total / len(rolls), 2) if rolls else 0.0,
            result=result, payout=payout, fee_amount=fee)
        return {"result": result, "payout": payout, "fee": fee, "final_balance": int(m.point or 0), "fresh": True}


def cancel_refund_sync(game: dict, reason: str) -> dict:
    """لغوِ بازیِ در جریان و برگشتِ کاملِ ورودی؛ idempotent روی game_no."""
    from django.db import transaction
    from account.models import MultiplierDiceGame
    from bot.finance import _get_or_create_member, _log_tx

    cid, uid = int(game["group_id"]), int(game["user_id"])
    game_no, amount = int(game["game_no"]), int(game["bet_amount"])
    rolls = list(game.get("rolls") or [])
    with transaction.atomic():
        m = _get_or_create_member(cid, uid, for_update=True)
        if MultiplierDiceGame.objects.filter(bet_tx_id=game_no).exists():
            return {"refunded": 0, "already": True, "balance": int(m.point or 0)}
        m.point = int(m.point or 0) + amount
        m.save(update_fields=["point"])
        _log_tx(cid, uid, "win", amount, m.point,
                description=f"{REFUND_MARKER} لغو تاس ضریبی #{game_no} — {reason}"[:250])
        total = sum(rolls)
        MultiplierDiceGame.objects.create(
            telegram_chat_id=cid, telegram_user_id=uid, bet_tx_id=game_no, bet_amount=amount,
            rounds=int(game["total_rounds"]), dice_values=rolls, total_score=total,
            average_score=round(total / len(rolls), 2) if rolls else 0.0,
            result="refund", payout=amount, fee_amount=0)
        return {"refunded": amount, "already": False, "balance": int(m.point)}


async def cancel_group_games(bot, group_id, reason: str) -> dict:
    """لغوِ همه‌ی بازی‌های در جریانِ یک گروه با برگشتِ کاملِ ورودی (مثلاً ربات از گروه حذف شد)."""
    gid = int(group_id)
    out = {"games": 0, "refunded": 0}
    for uid, game in list(ACTIVE_GAMES.items()):
        if not game or int(game.get("group_id") or 0) != gid:
            continue
        async with _lock(uid):
            if ACTIVE_GAMES.get(uid) is not game or game.get("status") != "playing":
                continue
            game["status"] = "cancelled"
            ACTIVE_GAMES.pop(uid, None)
            _watchdogs.discard(game["id"])
            _persist()
            try:
                res = await sync_to_async(cancel_refund_sync)(game, reason)
            except Exception:
                logger.exception("multiplier cancel refund failed game_no=%s", game.get("game_no"))
                game["status"] = "playing"
                ACTIVE_GAMES[uid] = game
                _persist()
                _ensure_watchdog(bot, uid, game["id"])
                continue
        out["games"] += 1
        out["refunded"] += int(res["refunded"])
        await rc.send(bot, uid, "⛔️ <b>تاس ضریبیِ شما لغو شد</b>\n━━━━━━━━━━━━━━━━━━\n"
                                f"📌 دلیل: {rc.esc(reason)}\n"
                                f"↩️ ورودیِ شما (<b>{int(game['bet_amount']):,} سکه</b>) کامل برگشت.\n"
                                f"💳 موجودی: <b>{int(res['balance']):,} سکه</b>")
    return out


# ─── موتورِ بازی ──────────────────────────────────────────────────────────────

GROUP_GAME_BUSY_TEXT = ("⚠️ فقط ۱ بازیِ همزمان مجاز است.\n\nشما الان در یک مسابقه‌ی تاسِ گروهی هستید.\n"
                        "اول آن را تمام کنید، بعد دوباره تاس ضریبی را شروع کنید.")


def _busy_text(uid: int) -> str | None:
    """مسابقه/دعوت/جستجوی پیوی یا بازیِ گروهی → متنِ مانع."""
    try:
        from bot.pv_dice import format_pv_busy_message, user_busy
        if user_busy(uid):
            from bot.pv_dice import user_busy_label
            label = user_busy_label(uid)
            if label and label != "multiplier":
                return format_pv_busy_message(label, user_id=uid)
    except Exception:
        logger.exception("multiplier pv busy check failed")
    try:
        from bot.dice_game import is_user_involved_in_any_group_game
        if is_user_involved_in_any_group_game(uid):
            return GROUP_GAME_BUSY_TEXT
    except Exception:
        logger.exception("multiplier group busy check failed")
    return None


async def _show(bot, uid: int, text: str, markup=None, *, edit_id: int | None = None) -> int | None:
    """اگر edit_id داده شد درجا ویرایش؛ وگرنه پیامِ تازه."""
    if edit_id:
        if await rc.edit(bot, uid, edit_id, text, markup):
            return edit_id
    msg = await rc.send(bot, uid, text, markup=markup)
    return getattr(msg, "message_id", None)


async def open_menu(bot, uid: int, gid: int, rounds: int = 1, amount: int | None = None,
                    *, edit_id: int | None = None) -> None:
    cfg = await get_settings(gid)
    if not cfg.get("enabled"):
        await _show(bot, uid, "⛔️ تاس ضریبی در این گروه خاموش است.", edit_id=edit_id)
        return
    if is_in_active_multiplier_game(uid):
        await remind(bot, uid)
        return
    bal, _pending = await sync_to_async(_balance_sync)(gid, uid)
    amt = amount if amount and amount > 0 else cfg["min_bet"]
    amt = max(cfg["min_bet"], min(cfg["max_bet"], amt))
    rnds = max(1, min(cfg["max_rounds"], int(rounds or 1)))
    _drafts[uid] = {"rounds": rnds, "amount": amt, "group_id": gid}
    await _show(bot, uid, menu_text(cfg, bal, rnds, amt), kb_menu(gid, rnds, amt, cfg["max_rounds"]),
                edit_id=edit_id)


async def start_game(bot, uid: int, gid: int, amount: int, rounds: int, *, edit_id: int | None = None) -> None:
    busy = _busy_text(uid)
    if busy:
        await _show(bot, uid, busy)
        return
    if is_in_active_multiplier_game(uid):
        await remind(bot, uid)
        return
    lock = _lock(uid)
    if lock.locked():
        await _show(bot, uid, "⏳ یک عملیات در حالِ پردازش است، کمی صبر کنید.")
        return
    async with lock:
        if is_in_active_multiplier_game(uid):
            await remind(bot, uid)
            return
        cfg = await get_settings(gid)
        if not cfg.get("enabled"):
            await _show(bot, uid, "⛔️ تاس ضریبی در حالِ حاضر خاموش است.")
            return
        if not 1 <= rounds <= cfg["max_rounds"]:
            await _show(bot, uid, f"⚠️ تعدادِ راند باید بین ۱ تا {cfg['max_rounds']} باشد.")
            return
        if amount < cfg["min_bet"]:
            await _show(bot, uid, f"⚠️ حداقل مبلغِ شرط {cfg['min_bet']:,} سکه است.")
            return
        if amount > cfg["max_bet"]:
            await _show(bot, uid, f"⚠️ سقفِ مبلغِ شرط {cfg['max_bet']:,} سکه است.")
            return
        if _busy_text(uid):
            await _show(bot, uid, _busy_text(uid) or "")
            return
        try:
            game_no, _bal = await sync_to_async(start_game_sync)(gid, uid, amount, rounds)
        except Exception as exc:
            if not isinstance(exc, RuntimeError):
                logger.exception("multiplier start failed")
            await _show(bot, uid, start_error_text(exc))
            return
        game = {
            "id": uuid.uuid4().hex[:8], "user_id": uid, "group_id": gid,
            "group_name": cfg.get("title") or str(gid), "total_rounds": rounds, "bet_amount": amount,
            "fee_percent": cfg["fee_percent"], "rolls": [], "game_no": game_no,
            "move_deadline": time.time() + MOVE_TTL, "status": "playing", "msg_id": None,
        }
        ACTIVE_GAMES[uid] = game
        _persist()
        _ensure_watchdog(bot, uid, game["id"])
        game["msg_id"] = await _show(bot, uid, active_text(game), kb_active(game), edit_id=edit_id)
        _persist()


def _ensure_watchdog(bot, uid: int, game_id: str) -> None:
    if game_id in _watchdogs:
        return
    _watchdogs.add(game_id)
    _spawn(_watchdog(bot, uid, game_id))


async def roll(bot, uid: int, count: int = 1, *, edit_id: int | None = None) -> None:
    if not is_in_active_multiplier_game(uid):
        await _show(bot, uid, "ℹ️ شما بازیِ تاس ضریبیِ فعالی ندارید.\nبرای شروع بنویسید: <code>تاس ضریبی</code>")
        return
    async with _lock(uid):
        game = ACTIVE_GAMES.get(uid)
        if not game or game.get("status") != "playing":
            return
        rolls = game["rolls"]
        remaining = game["total_rounds"] - len(rolls)
        if remaining <= 0:
            return
        to_roll = max(1, min(int(count), remaining))
        new = [secrets.randbelow(6) + 1 for _ in range(to_roll)]
        start_idx = len(rolls) + 1
        rolls.extend(new)
        left = game["total_rounds"] - len(rolls)
        if left <= 0:
            game["status"] = "finishing"
        else:
            game["move_deadline"] = time.time() + MOVE_TTL
        _persist()
        if left <= 0:
            await _finish(bot, game, edit_id=edit_id)
            return
        faces = " · ".join(f"{DICE_FACES[r]} {r}" for r in new)
        head = (f"🎲 <b>پرتابِ راند {start_idx}:</b> {faces}" if to_roll == 1
                else f"🎲 <b>پرتابِ راندهای {start_idx} تا {start_idx + to_roll - 1}:</b> {faces}")
        old = game.get("msg_id")
        mid = await _show(bot, uid, head + "\n\n" + active_text(game), kb_active(game), edit_id=edit_id)
        if old and mid != old and not edit_id:
            await rc.edit(bot, uid, old, active_text(game).split("\n")[0] + "\n(ادامه در پیامِ پایین 👇)")
        game["msg_id"] = mid
        _persist()


async def _finish(bot, game: dict, *, timed_out: bool = False, edit_id: int | None = None) -> bool:
    uid = int(game["user_id"])
    game["status"] = "finishing"
    game["timed_out"] = bool(timed_out)
    if ACTIVE_GAMES.get(uid) is game:
        ACTIVE_GAMES.pop(uid, None)
    _watchdogs.discard(game["id"])
    key = str(game["game_no"])
    _PENDING_FINISH[key] = game
    _persist()
    _finishing_now.add(key)
    try:
        res = await sync_to_async(finish_game_sync)(
            int(game["group_id"]), uid, game["bet_amount"], game["total_rounds"],
            list(game.get("rolls") or []), game["fee_percent"], game["game_no"], bool(timed_out))
    except Exception:
        logger.exception("multiplier finish failed game_no=%s — will retry", game["game_no"])
        await rc.send(bot, uid, "⏳ نتیجه‌ی تاس ضریبیِ شما در حالِ ثبت است؛ چند لحظه‌ی دیگر اعلام می‌شود.")
        _ensure_retry(bot)
        return False
    finally:
        _finishing_now.discard(key)
    _PENDING_FINISH.pop(key, None)
    _persist()
    await _after_finish(bot, game, res, edit_id=edit_id)
    return True


def _ensure_retry(bot) -> None:
    global _retry_task
    if _retry_task is not None and not _retry_task.done():
        return
    _retry_task = _spawn(_retry_loop(bot))


async def _retry_loop(bot) -> None:
    while _PENDING_FINISH:
        await asyncio.sleep(RETRY_EVERY)
        for key, game in list(_PENDING_FINISH.items()):
            if key in _finishing_now:
                continue
            _finishing_now.add(key)
            try:
                res = await sync_to_async(finish_game_sync)(
                    int(game["group_id"]), int(game["user_id"]), game["bet_amount"], game["total_rounds"],
                    list(game.get("rolls") or []), game["fee_percent"], game["game_no"],
                    bool(game.get("timed_out")))
            except Exception:
                logger.warning("multiplier finish retry failed game_no=%s", key)
                continue
            finally:
                _finishing_now.discard(key)
            if _PENDING_FINISH.pop(key, None) is None:
                continue
            _persist()
            try:
                await _after_finish(bot, game, res)
            except Exception:
                logger.exception("multiplier after-finish failed game_no=%s", key)


def result_text(game: dict, res: dict) -> str:
    amount, rounds = game["bet_amount"], game["total_rounds"]
    rolls = list(game.get("rolls") or [])
    sep = "━━━━━━━━━━━━━━━━━━"
    dice_line = (f"🎲 تاس‌ها: {' · '.join(f'{DICE_FACES[d]} {d}' for d in rolls)} ← جمع <b>{sum(rolls)}</b> "
                 f"(هدف {win_target(rounds)})")
    auto = int(game.get("auto_rolled") or 0)
    if auto:
        dice_line = f"⌛️ مهلتِ {MOVE_TTL_FA} تمام شد؛ ربات {auto} تاسِ باقی‌مانده را برایت انداخت.\n" + dice_line
    if res["result"] == "win":
        lines = ["🏆 <b>بردی!</b> 🟢", sep, dice_line, "",
                 f"💰 شرط: <b>{amount:,} سکه</b> · برد ۲ برابر",
                 f"📉 حقِ واسطه ({game['fee_percent']}٪): <b>{res['fee']:,} سکه</b>",
                 f"💵 واریز به حساب: <b>{res['payout']:,} سکه</b>",
                 f"💳 موجودیِ جدید: <b>{res['final_balance']:,} سکه</b>"]
    elif res["result"] == "lose":
        lines = ["💔 <b>باختی</b> 🔴", sep, dice_line, "",
                 f"💸 شرط کسر شد: <b>{amount:,} سکه</b>",
                 f"💳 موجودیِ جدید: <b>{res['final_balance']:,} سکه</b>",
                 "🔄 دستِ بعدی شاید مالِ تو باشه!"]
    elif res["result"] == "refund":
        lines = ["↩️ <b>بازی لغو شد</b>", sep, dice_line, "",
                 f"↩️ کلِ شرط (<b>{amount:,} سکه</b>) برگشت.", f"💳 موجودی: <b>{res['final_balance']:,} سکه</b>"]
    else:
        lines = ["⚪️ <b>مساوی شد</b> ⚖️", sep, dice_line, "",
                 f"↩️ کلِ شرط (<b>{amount:,} سکه</b>) بدونِ کسرِ حقِ واسطه برگشت.",
                 f"💳 موجودی: <b>{res['final_balance']:,} سکه</b>"]
    return "\n".join(lines + ["", NOT_COUNTED_LINE])


async def _after_finish(bot, game: dict, res: dict, *, edit_id: int | None = None) -> None:
    uid = int(game["user_id"])
    text = result_text(game, res)
    kb = kb_result(int(game["group_id"]), game["total_rounds"], game["bet_amount"])
    target = edit_id or (game.get("msg_id") if not game.get("auto_rolled") else None)
    if target and await rc.edit(bot, uid, target, text, kb):
        return
    old = game.get("msg_id")
    if old:
        await rc.edit(bot, uid, old, active_text(game).split("\n")[0] + "\n(نتیجه در پیامِ پایین 👇)")
    await rc.send(bot, uid, text, markup=kb)


async def _watchdog(bot, uid: int, game_id: str) -> None:
    try:
        while True:
            game = ACTIVE_GAMES.get(uid)
            if not game or game.get("id") != game_id or game.get("status") != "playing":
                break
            left = float(game.get("move_deadline") or 0) - time.time()
            if left <= 0:
                if await _timeout(bot, uid, game_id):
                    break
                continue
            await asyncio.sleep(min(max(left, 0.5), 5.0))
    except Exception:
        logger.exception("multiplier watchdog failed user=%s", uid)
    finally:
        _watchdogs.discard(game_id)


async def _timeout(bot, uid: int, game_id: str) -> bool:
    """مهلت تمام: تاس‌های باقی را ربات می‌اندازد. True = کارِ ناظر تمام است."""
    async with _lock(uid):
        cur = ACTIVE_GAMES.get(uid)
        if not cur or cur.get("id") != game_id or cur.get("status") != "playing":
            return True
        if float(cur.get("move_deadline") or 0) > time.time():
            return False
        rolls = cur.setdefault("rolls", [])
        left = int(cur["total_rounds"]) - len(rolls)
        if left > 0:
            rolls.extend(secrets.randbelow(6) + 1 for _ in range(left))
        cur["auto_rolled"] = max(0, left)
        await _finish(bot, cur)
        return True


async def remind(bot, uid: int) -> bool:
    game = ACTIVE_GAMES.get(uid)
    if not game or game.get("status") != "playing":
        return False
    msg = await rc.send(bot, uid, "⚠️ <b>شما یک تاس ضریبیِ در جریان دارید!</b>\n"
                                  "تا تمام شدنِ این بازی، دستورِ دیگری اجرا نمی‌شود.\n\n" + active_text(game),
                        markup=kb_active(game))
    if msg:
        old = game.get("msg_id")
        if old and old != msg.message_id:
            await rc.edit(bot, uid, old, active_text(game).split("\n")[0] + "\n(ادامه در پیامِ پایین 👇)")
        game["msg_id"] = msg.message_id
        _persist()
    return True


# ─── پیوی: متن ───────────────────────────────────────────────────────────────

def _is_mult_cmd(raw: str) -> bool:
    return raw.startswith("تاس ضریبی")


def wants_pv_text(message) -> bool:
    """فیلترِ روتر: پیامِ متنیِ پیوی که مالِ این ماژول است."""
    u = message.from_user
    if u is None or message.chat.type != "private" or not message.text:
        return False
    uid = int(u.id)
    if is_in_active_multiplier_game(uid) or uid in _waiting:
        return True
    return _is_mult_cmd(rc.normalize(message.text))


async def handle_pv(message) -> bool:
    bot = message.bot
    await ensure_restored(bot)
    uid = int(message.from_user.id)
    raw = rc.normalize(message.text or "")

    if is_in_active_multiplier_game(uid):
        game = ACTIVE_GAMES[uid]
        remaining = game["total_rounds"] - len(game.get("rolls") or [])
        if raw in ("تاس", "پرتاب", "roll", "r") or message.text.strip() == "🎲":
            await roll(bot, uid, 1)
        elif raw in ("همه", "تاس همه", "all", "تاسها", "تاس ها"):
            await roll(bot, uid, remaining)
        elif raw in ("وضعیت", "status", "st"):
            await remind(bot, uid)
        else:
            await remind(bot, uid)
        return True

    state = _waiting.pop(uid, None)
    if state is not None:
        gid = int(state["group_id"])
        if raw in ("لغو", "انصراف", "cancel"):
            await rc.send(bot, uid, "عملیات لغو شد.")
            return True
        val = _digits(raw)
        if val is None:
            await rc.send(bot, uid, "⚠️ فقط عدد بفرستید. برای لغو: «لغو»")
            _waiting[uid] = state
            return True
        if state["kind"] == "custom_amt":
            d = _drafts.get(uid, {"rounds": 1})
            await open_menu(bot, uid, gid, d.get("rounds", 1), val)
            return True
        if not await rc.is_owner(gid, uid):
            await rc.send(bot, uid, "❌ این تنظیم فقط مخصوصِ مالکِ گروه است.")
            return True
        kind = state["kind"]
        if kind == "min_bet":
            cfg = await set_settings(gid, min_bet=val)
        elif kind == "max_bet":
            cfg = await set_settings(gid, max_bet=val)
        elif kind == "fee":
            cfg = await set_settings(gid, fee_percent=val)
        else:
            cfg = await set_settings(gid, max_rounds=val)
        await rc.send(bot, uid, "✅ ذخیره شد.\n\n" + admin_text(cfg), markup=kb_admin(gid, cfg))
        return True

    if not _is_mult_cmd(raw):
        return False
    rest = raw[len("تاس ضریبی"):].split()
    toggle = {"روشن": True, "خاموش": False}.get(rest[0]) if len(rest) == 1 else None
    if toggle is not None or (rest and rest[0] in ("پنل", "تنظیمات")):
        gid, groups = await resolve_owner_group(uid)
        if not groups:
            await rc.send(bot, uid, "❌ این دستور فقط مخصوصِ مالکِ گروه است.")
        elif not gid:
            await rc.send(bot, uid, "📍 مالکِ چند گروه هستید؛ گروه را انتخاب کنید:",
                          markup=kb_groups(groups, owner=True))
        elif toggle is not None:
            cfg = await set_settings(gid, enabled=toggle)
            await rc.send(bot, uid, admin_text(cfg), markup=kb_admin(gid, cfg))
        else:
            cfg = await get_settings(gid, fresh=True)
            await rc.send(bot, uid, admin_text(cfg), markup=kb_admin(gid, cfg))
        return True

    amt = _digits(rest[0]) if rest else None
    rnds = (_digits(rest[1]) if len(rest) >= 2 else None) or 1
    gid, groups = await resolve_play_group(uid)
    if not groups:
        await rc.send(bot, uid, "⛔️ در هیچ‌کدام از گروه‌های شما تاس ضریبی روشن نیست.")
        return True
    if not gid:
        await rc.send(bot, uid, "📍 در چند گروه کیف‌پول دارید؛ شرط از موجودیِ کدام گروه باشد؟",
                      markup=kb_groups(groups, owner=False, rounds=rnds, amount=amt or 0))
        return True
    if amt:
        await start_game(bot, uid, gid, amt, rnds)
    else:
        await open_menu(bot, uid, gid, rnds)
    return True


# ─── گروه: متن ───────────────────────────────────────────────────────────────

def is_group_command(text: str) -> bool:
    return isinstance(text, str) and len(text) < 60 and text.lstrip().startswith("تاس") and \
        _is_mult_cmd(rc.normalize(text))


async def _bot_link(bot) -> str:
    try:
        me = await bot.me()
        return f"https://t.me/{me.username}"
    except Exception:
        return ""


async def handle_group(message) -> bool:
    text = message.text or ""
    if not is_group_command(text):
        return False
    bot = message.bot
    await ensure_restored(bot)
    cid, uid = int(message.chat.id), int(message.from_user.id)
    raw = rc.normalize(text)
    rest = raw[len("تاس ضریبی"):].split()
    owner = await rc.is_owner(cid, uid)

    if len(rest) == 1 and rest[0] in ("روشن", "خاموش"):
        if not owner:
            await rc.reply(message, "❌ این دستور فقط مخصوصِ مالکِ گروه است.")
            return True
        on = rest[0] == "روشن"
        await set_settings(cid, enabled=on)
        await rc.reply(message, "✅ تاس ضریبی (در پیویِ ربات) روشن شد.\nدستورِ اعضا: <code>تاس ضریبی</code>"
                       if on else "⛔️ تاس ضریبی خاموش شد.")
        return True

    link = await _bot_link(bot)
    pv_kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🎲 رفتن به پیوی ربات", url=link)]]) \
        if link else None

    if rest and rest[0] in ("پنل", "تنظیمات"):
        if not owner:
            await rc.reply(message, "❌ این پنل فقط مخصوصِ مالکِ گروه است.")
            return True
        cfg = await get_settings(cid, fresh=True)
        ok = await rc.send(bot, uid, admin_text(cfg), markup=kb_admin(cid, cfg))
        await rc.reply(message, "⚙️ پنلِ تنظیماتِ تاس ضریبی به پیویِ شما ارسال شد." if ok
                       else "⚠️ پنل به پیویِ شما نرسید؛ اول ربات را در پیوی استارت کنید.", None if ok else pv_kb)
        return True

    cfg = await get_settings(cid)
    if not cfg.get("enabled"):
        if owner:
            await rc.reply(message, "⛔️ تاس ضریبی در این گروه خاموش است. روشن کردن: <code>تاس ضریبی روشن</code>")
        return True
    if is_in_active_multiplier_game(uid):
        await remind(bot, uid)
        await rc.reply(message, "⚠️ شما یک تاس ضریبیِ در جریان دارید؛ وضعیتش به پیویِ شما ارسال شد.", pv_kb)
        return True
    amt = _digits(rest[0]) if rest else None
    rnds = (_digits(rest[1]) if len(rest) >= 2 else None) or 1
    bal, _p = await sync_to_async(_balance_sync)(cid, uid)
    sel_amt = max(cfg["min_bet"], min(cfg["max_bet"], amt if amt and amt > 0 else cfg["min_bet"]))
    sel_rnds = max(1, min(cfg["max_rounds"], rnds))
    _drafts[uid] = {"rounds": sel_rnds, "amount": sel_amt, "group_id": cid}
    ok = await rc.send(bot, uid, menu_text(cfg, bal, sel_rnds, sel_amt),
                       markup=kb_menu(cid, sel_rnds, sel_amt, cfg["max_rounds"]))
    if ok:
        await rc.reply(message, "🎮 منوی <b>تاس ضریبی</b> به پیویِ شما ارسال شد.", pv_kb)
    else:
        await rc.reply(message, "⚠️ برای دریافتِ منوی بازی، اول ربات را در پیوی استارت کنید و بنویسید:\n"
                                "<code>تاس ضریبی</code>", pv_kb)
    return True


# ─── دکمه‌ها ─────────────────────────────────────────────────────────────────

_OWNER_PROMPTS = {
    "min": ("min_bet", "🎯 مبلغِ جدیدِ <b>حداقلِ شرط</b> را بفرستید (عدد):\nبرای لغو: «لغو»"),
    "max": ("max_bet", "🔝 مبلغِ جدیدِ <b>سقفِ شرط</b> را بفرستید (عدد):\nبرای لغو: «لغو»"),
    "fee": ("fee", "📊 <b>درصدِ کارمزدِ گروه</b> در صورتِ برد را بفرستید (۰ تا ۱۰۰):\nبرای لغو: «لغو»"),
    "rnd": ("rounds", "🎲 <b>حداکثر راندِ مجاز</b> را بفرستید (۱ تا ۵):\nبرای لغو: «لغو»"),
}


async def handle_callback(cb) -> None:
    bot = cb.bot
    await ensure_restored(bot)
    uid = int(cb.from_user.id)
    parts = (cb.data or "").split(":")
    action = parts[1] if len(parts) > 1 else ""
    msg = cb.message
    in_pv = msg is not None and msg.chat.type == "private"
    edit_id = msg.message_id if in_pv else None

    if action == "act":
        sub = parts[2] if len(parts) > 2 else ""
        if not in_pv:
            await cb.answer()
            return
        if sub == "roll":
            await cb.answer()
            await roll(bot, uid, max(1, _int(parts[3] if len(parts) > 3 else 1, 1)), edit_id=edit_id)
            return
        game = ACTIVE_GAMES.get(uid)
        if game and game.get("status") == "playing":
            await rc.edit(bot, uid, edit_id, active_text(game), kb_active(game))
            game["msg_id"] = edit_id
            _persist()
            await cb.answer()
        else:
            await cb.answer("شما بازیِ در جریانی ندارید.")
        return

    gid = _int(parts[2] if len(parts) > 2 else 0)
    if not gid or not in_pv:
        await cb.answer()
        return

    if action in ("on", "off", "ref") or action in _OWNER_PROMPTS:
        if not await rc.is_owner(gid, uid):
            await cb.answer("❌ این پنل فقط مخصوصِ مالکِ گروه است.", show_alert=True)
            return
        if action in _OWNER_PROMPTS:
            kind, prompt = _OWNER_PROMPTS[action]
            _waiting[uid] = {"kind": kind, "group_id": gid, "ts": time.time()}
            await cb.answer()
            await rc.send(bot, uid, prompt)
            return
        cfg = await (get_settings(gid, fresh=True) if action == "ref" else set_settings(gid, enabled=(action == "on")))
        await rc.edit(bot, uid, edit_id, admin_text(cfg), kb_admin(gid, cfg))
        await cb.answer()
        return

    if is_in_active_multiplier_game(uid):
        await cb.answer("اول بازیِ در جریان را تمام کنید.", show_alert=True)
        await remind(bot, uid)
        return

    if action == "usr_menu":
        await cb.answer()
        await open_menu(bot, uid, gid, edit_id=edit_id)
        return
    if action in ("sr", "sa"):
        await cb.answer()
        rnds = _int(parts[3] if len(parts) > 3 else 1, 1)
        amt = _int(parts[4] if len(parts) > 4 else 0, 0)
        await open_menu(bot, uid, gid, rnds, amt, edit_id=edit_id)
        return
    if action == "custom_amt":
        _waiting[uid] = {"kind": "custom_amt", "group_id": gid, "ts": time.time()}
        await cb.answer()
        await rc.send(bot, uid, "✏️ مبلغِ دلخواهِ شرط را به عدد بفرستید:\nبرای لغو: «لغو»")
        return
    if action == "start":
        await cb.answer()
        rnds = _int(parts[3] if len(parts) > 3 else 0, 0)
        amt = _int(parts[4] if len(parts) > 4 else 0, 0)
        # «یک دستِ دیگر» روی پیامِ نتیجه: نتیجه محفوظ بماند → بازیِ تازه در پیامِ جدید
        keep = msg.text and ("بردی" in msg.text or "باختی" in msg.text or "مساوی" in msg.text)
        await start_game(bot, uid, gid, amt, rnds, edit_id=None if keep else edit_id)
        return
    await cb.answer()
