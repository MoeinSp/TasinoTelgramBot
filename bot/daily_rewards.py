"""جایزه روزانه و ماموریت‌های روزانه — پورت از باتِ روبیکا (۲۰۲۶-۱۲).

جایزه روزانه: «جایزه روزانه» هر ۲۴ ساعت یک بار سکه از کیف‌پولِ همان گروه می‌دهد. اگر کاربر
تا ۴۸ ساعت بعد از دریافتِ قبلی دوباره بگیرد زنجیره ادامه پیدا می‌کند: هر روز +۱۰٪ و روزِ
هفتم «صندوقِ هفتم» دو برابر؛ بعد چرخه از روزِ اول تکرار می‌شود. جا بماند، زنجیره از نو.

ماموریت روزانه: هر نفر هر روز (به وقتِ تهران) ۳ ماموریت از بینِ موردهای فعالِ همان گروه
می‌گیرد: پیامِ فعال، برنده‌ی کوئیز، دوئل، بردِ دوئل، تمرینِ پت، گرفتنِ جایزه روزانه. هر
ماموریتِ تمام‌شده quest_prize سکه + XP پت (اگر پت دارد) می‌دهد و تمام کردنِ هر ۳ ماموریت
«صندوقِ جایزه» دو برابر. پرداخت خودکار است، لحظه‌ی تمام شدن.

نسخه‌ی تلگرام: زیرِ پیام‌ها دکمه‌ی شیشه‌ای هست («🎯 ماموریت‌ها» / «🎁 جایزه روزانه» /
«🔄») که فقط برای همان نفر کار می‌کند و پیام را درجا ویرایش می‌کند.

مسیرِ داغ (on_group_message) بدون دیتابیس است: پیام‌ها در رم شمرده می‌شوند (۱۵ ثانیه فاصله،
متنِ تکراری حساب نمی‌شود) و هر ۱۰ پیام یک بار در دیتابیس ثبت می‌شود. هر دو قابلیت پیش‌فرض
خاموش‌اند و فقط مالکِ گروه روشن/خاموش و مقدارشان را تعیین می‌کند.
"""
from __future__ import annotations

import asyncio
import logging
import random
import time
from datetime import datetime, timedelta, timezone

from aiogram.types import InlineKeyboardMarkup
from asgiref.sync import sync_to_async

from bot import rewards_common as rc

logger = logging.getLogger(__name__)

TEHRAN = rc.TEHRAN

CLAIM_EVERY = 24 * 3600
STREAK_WINDOW = 48 * 3600
STREAK_CYCLE = 7
QUESTS_PER_DAY = 3
QUEST_PET_XP = 20
CHAT_COOLDOWN = 15
CHAT_FLUSH_EVERY = 10
REFRESH_SECONDS = 60
KEEP_QUEST_DAYS = 3
DESC_DAILY = "جایزه روزانه"
DESC_QUEST = "جایزه ماموریت روزانه"
LIMITS = {"daily_reward_amount": (1, 1000), "quest_prize": (1, 500)}

# کلید → (عنوان با {n}، تعدادهای ممکن، پیش‌نیازِ گروه)
QUESTS: dict[str, tuple[str, tuple[int, ...], str | None]] = {
    "chat": ("💬 {n} پیام در گروه بفرست", (20, 30, 40), None),
    "quiz": ("🧠 برنده‌ی {n} کوئیز شو", (1,), "quiz_enabled"),
    "duel": ("⚔️ {n} دوئل انجام بده", (1, 2, 3), "pets_enabled"),
    "duel_win": ("🏆 {n} دوئل ببر", (1,), "pets_enabled"),
    "train": ("🏋️ پتت را {n} بار تمرین بده", (1, 2), "pets_enabled"),
    "daily": ("🎁 جایزه روزانه را بگیر", (1,), "daily_reward_enabled"),
}

day_key = rc.day_key


def quest_title(q: dict) -> str:
    return QUESTS[q["k"]][0].format(n=q["need"])


def streak_multiplier(streak: int) -> tuple[int, float]:
    """روزِ چرخه (۱..۷) و ضریبِ جایزه."""
    day = (max(1, int(streak)) - 1) % STREAK_CYCLE + 1
    return day, (2.0 if day == STREAK_CYCLE else 1.0 + 0.1 * (day - 1))


def daily_amount(base: int, streak: int) -> int:
    return max(1, int(round(int(base) * streak_multiplier(streak)[1])))


def pick_quests(cid: int, uid: int, day: str, cfg: dict) -> list[dict]:
    """۳ ماموریتِ ثابت برای (گروه، کاربر، روز) از بینِ موردهای فعالِ گروه؛ پیام همیشه در دسترس است."""
    pool = [k for k, (_, _, req) in QUESTS.items() if not req or cfg.get(req)]
    rng = random.Random(f"{cid}|{uid}|{day}")
    keys = rng.sample(pool, min(QUESTS_PER_DAY, len(pool)))
    order = list(QUESTS)
    keys.sort(key=order.index)
    return [{"k": k, "need": rng.choice(QUESTS[k][1]), "have": 0, "done": False} for k in keys]


# ─── دیتابیس ─────────────────────────────────────────────────────────────────
_CFG_FIELDS = ("daily_reward_enabled", "daily_reward_amount", "quests_enabled", "quest_prize",
               "pets_enabled", "quiz_enabled")


def _cfg_sync(cid) -> dict:
    return rc.group_values_sync(cid, *_CFG_FIELDS)


def _pet_xp_locked(cid: int, uid: int, gain: int) -> dict | None:
    from account.models import BattlePet
    from bot.battle_pets import add_xp

    pet = BattlePet.objects.select_for_update().filter(telegram_chat_id=cid, telegram_user_id=uid).first()
    if not pet:
        return None
    pet.level, pet.xp, up = add_xp(pet.level, pet.xp, gain)
    pet.save(update_fields=["level", "xp", "updated_at"])
    return {"level": pet.level, "up": up}


def _quest_row_locked(cid: int, uid: int, cfg: dict, day: str):
    from django.db import IntegrityError, transaction
    from account.models import DailyQuest

    row = DailyQuest.objects.select_for_update().filter(
        telegram_chat_id=cid, telegram_user_id=uid, day_key=day).first()
    if row:
        return row
    try:
        with transaction.atomic():
            DailyQuest.objects.create(telegram_chat_id=cid, telegram_user_id=uid, day_key=day,
                                      quests=pick_quests(cid, uid, day, cfg))
    except IntegrityError:
        pass                                            # ساختِ هم‌زمان
    return DailyQuest.objects.select_for_update().get(telegram_chat_id=cid, telegram_user_id=uid, day_key=day)


def record_sync(cid, uid, kind: str, inc: int = 1, day: str | None = None) -> list[dict]:
    """پیشرفتِ یک ماموریت؛ پرداختِ ماموریت‌های تمام‌شده. خروجی: [{"title", "coins", "xp", "bonus"}]."""
    from django.db import transaction

    try:
        cid, uid = int(cid), int(uid)
    except (TypeError, ValueError):
        return []
    if kind not in QUESTS or inc <= 0 or uid <= 0:
        return []
    cfg = _cfg_sync(cid)
    if not cfg.get("quests_enabled"):
        return []
    day = day or day_key()
    prize = int(cfg.get("quest_prize") or 0)
    out: list[dict] = []
    with transaction.atomic():
        row = _quest_row_locked(cid, uid, cfg, day)
        quests = [dict(q) for q in (row.quests or [])]
        changed = False
        for q in quests:
            if q.get("k") != kind or q.get("done"):
                continue
            q["have"] = min(int(q["need"]), int(q.get("have") or 0) + int(inc))
            changed = True
            if q["have"] >= int(q["need"]):
                q["done"] = True
                if prize:
                    rc.pay_locked(cid, uid, prize, DESC_QUEST)
                pet = _pet_xp_locked(cid, uid, QUEST_PET_XP)
                out.append({"title": quest_title(q), "coins": prize, "xp": QUEST_PET_XP if pet else 0,
                            "pet_up": bool(pet and pet["up"]), "pet_level": pet["level"] if pet else 0})
        if quests and all(q.get("done") for q in quests) and not row.bonus_paid:
            row.bonus_paid = True
            bonus = prize * 2
            if bonus:
                rc.pay_locked(cid, uid, bonus, DESC_QUEST)
            out.append({"bonus": True, "coins": bonus})
            changed = True
        if changed:
            row.quests = quests
            row.save(update_fields=["quests", "bonus_paid", "updated_at"])
    return out


def _quests_view_sync(cid: int, uid: int) -> dict | None:
    from django.db import transaction

    cfg = _cfg_sync(cid)
    if not cfg.get("quests_enabled"):
        return None
    with transaction.atomic():
        row = _quest_row_locked(int(cid), int(uid), cfg, day_key())
        return {"quests": list(row.quests or []), "bonus_paid": row.bonus_paid,
                "prize": int(cfg.get("quest_prize") or 0),
                "daily_on": bool(cfg.get("daily_reward_enabled"))}


class ClaimError(Exception):
    pass


def claim_daily_sync(cid, uid, now: datetime | None = None) -> dict:
    from django.db import IntegrityError, transaction
    from account.models import DailyBonus

    cid, uid = int(cid), int(uid)
    cfg = _cfg_sync(cid)
    if not cfg.get("daily_reward_enabled"):
        raise ClaimError("off")
    now = now or datetime.now(timezone.utc)
    base = int(cfg.get("daily_reward_amount") or 0)
    res: dict = {}
    for _attempt in range(2):
        try:
            with transaction.atomic():
                row, _ = DailyBonus.objects.select_for_update().get_or_create(
                    telegram_chat_id=cid, telegram_user_id=uid)
                if row.last_claim_at:
                    passed = (now - row.last_claim_at).total_seconds()
                    if passed < CLAIM_EVERY:
                        raise ClaimError(_wait_text(CLAIM_EVERY - passed, row.streak))
                    row.streak = row.streak + 1 if passed < STREAK_WINDOW else 1
                else:
                    row.streak = 1
                paid = daily_amount(base, row.streak)
                balance = rc.pay_locked(cid, uid, paid, DESC_DAILY)
                row.last_claim_at = now
                row.best_streak = max(row.best_streak, row.streak)
                row.total_claims += 1
                row.total_paid += paid
                row.save()
                day, _mult = streak_multiplier(row.streak)
                res = {"paid": paid, "balance": balance, "streak": row.streak, "cycle_day": day,
                       "best": row.best_streak, "next": daily_amount(base, row.streak + 1),
                       "quests_on": bool(cfg.get("quests_enabled"))}
            break
        except IntegrityError:
            continue
    else:
        raise ClaimError("⚠️ دوباره امتحان کنید.")
    res["quests"] = record_sync(cid, uid, "daily")
    return res


def _wait_text(seconds: float, streak: int) -> str:
    s = int(seconds)
    h, m = s // 3600, (s % 3600) // 60
    left = f"{h} ساعت و {m} دقیقه" if h else f"{max(1, m)} دقیقه"
    return f"⏳ جایزه‌ی امروز را گرفته‌اید! {left} دیگر دوباره بزنید.\n🔥 زنجیره‌ی فعلی: {streak} روز"


def _set_cfg_sync(cid, **fields) -> dict:
    rc.group_update_sync(cid, **fields)
    return _cfg_sync(cid)


def prune_sync(today: str | None = None) -> int:
    from account.models import DailyQuest
    cutoff = (rc.now_tehran() - timedelta(days=KEEP_QUEST_DAYS)).strftime("%Y-%m-%d")
    return DailyQuest.objects.filter(day_key__lt=today or cutoff).delete()[0]


def _enabled_sync() -> set:
    from account.models import TelegramGroup
    return {int(c) for c in TelegramGroup.objects.filter(quests_enabled=True)
            .values_list("telegram_chat_id", flat=True)}


# ─── رم و مسیرِ داغ ───────────────────────────────────────────────────────────
_ENABLED: dict = {"ts": 0.0, "groups": set()}
_refresh_task: asyncio.Task | None = None
_CHAT: dict[tuple[int, int], list] = {}          # (گروه، کاربر) → [روز، شمارِ ثبت‌نشده، زمانِ آخرین، هشِ متن]
_LAST_PRUNE = [0.0]


async def refresh(force: bool = False) -> None:
    if not force and time.time() - _ENABLED["ts"] < REFRESH_SECONDS:
        return
    _ENABLED["ts"] = time.time()
    try:
        _ENABLED["groups"] = await sync_to_async(_enabled_sync)()
    except Exception as exc:
        logger.warning("quests refresh failed: %s", exc)
        return
    today = day_key()
    for k in [k for k, st in _CHAT.items() if st[0] != today]:
        _CHAT.pop(k, None)


def _maybe_refresh() -> None:
    global _refresh_task
    if time.time() - _ENABLED["ts"] < REFRESH_SECONDS:
        return
    if _refresh_task is not None and not _refresh_task.done():
        return
    try:
        _refresh_task = asyncio.get_running_loop().create_task(refresh())
    except RuntimeError:
        pass


def _spawn(coro) -> None:
    try:
        asyncio.get_running_loop().create_task(coro)
    except RuntimeError:
        coro.close()


def on_group_message(bot, chat_id, sender_id, text, now: float | None = None) -> None:
    """بدونِ await و کوئری؛ هر CHAT_FLUSH_EVERY پیامِ فعال یک تسکِ ثبت می‌سازد."""
    _maybe_refresh()
    try:
        cid, uid = int(chat_id), int(sender_id)
    except (TypeError, ValueError):
        return
    if cid not in _ENABLED["groups"]:
        return
    t = (text or "").strip()
    if uid <= 0 or len(t) < 2:
        return
    now = time.time() if now is None else now
    today = day_key()
    st = _CHAT.get((cid, uid))
    if st is None or st[0] != today:
        st = _CHAT[(cid, uid)] = [today, 0, 0.0, None]
    h = hash(t)
    if h == st[3] or now - st[2] < CHAT_COOLDOWN:
        return
    st[2], st[3] = now, h
    st[1] += 1
    if st[1] >= CHAT_FLUSH_EVERY:
        st[1] = 0
        _spawn(_flush_chat(bot, cid, uid, CHAT_FLUSH_EVERY, today))


async def _flush_chat(bot, cid: int, uid: int, n: int, day: str) -> None:
    try:
        done = await sync_to_async(record_sync)(cid, uid, "chat", n, day)
        if done:
            await announce(bot, cid, uid, done)
    except Exception:
        logger.exception("quest chat flush failed chat=%s user=%s", cid, uid)


async def record(cid, uid, kind: str, inc: int = 1) -> list[dict]:
    """برای ماژول‌های دیگر (کوئیز، دوئل، تمرین): بی‌خطا؛ گروهِ خاموش → []."""
    try:
        icid = int(cid)
    except (TypeError, ValueError):
        return []
    if _ENABLED["ts"] and icid not in _ENABLED["groups"]:
        return []
    try:
        return await sync_to_async(record_sync)(icid, uid, kind, inc)
    except Exception:
        logger.exception("quest record failed chat=%s kind=%s", cid, kind)
        return []


def done_lines(done: list[dict]) -> list[str]:
    lines = []
    for d in done:
        if d.get("bonus"):
            lines.append(f"🎁 هر ۳ ماموریتِ امروز تمام شد! صندوقِ جایزه: +{rc.fmt(d['coins'])} سکه")
            continue
        extra = f"، +{d['xp']} XP پت" if d.get("xp") else ""
        lines.append(f"🎯 ماموریتِ «{d['title']}» تمام شد! +{rc.fmt(d['coins'])} سکه{extra}")
        if d.get("pet_up"):
            lines.append(f"⬆️ پت به سطحِ {d['pet_level']} رسید!")
    return lines


async def announce(bot, cid: int, uid: int, done: list[dict], reply_to=None) -> None:
    if not done:
        return
    tag = await rc.mention(bot, cid, uid)
    await rc.send(bot, cid, f"👏 {tag}\n" + "\n".join(done_lines(done)), reply_to=reply_to)


async def tick() -> None:
    """از زمان‌بند هر دقیقه: هر ۶ ساعت ردیف‌های ماموریتِ روزهای گذشته پاک می‌شود."""
    await refresh()
    if time.time() - _LAST_PRUNE[0] < 6 * 3600:
        return
    _LAST_PRUNE[0] = time.time()
    try:
        await sync_to_async(prune_sync)()
    except Exception as exc:
        logger.warning("quest prune failed: %s", exc)


# ─── متن‌ها، دکمه‌ها و دستورها ─────────────────────────────────────────────────

def quests_text(view: dict, pending_chat: int = 0, tag: str = "") -> str:
    lines = ["🎯 <b>ماموریت‌های امروز</b>" + (f" — {tag}" if tag else ""), ""]
    done_n = 0
    for q in view["quests"]:
        have = int(q.get("have") or 0) + (pending_chat if q["k"] == "chat" and not q.get("done") else 0)
        have = min(have, int(q["need"]))
        done_n += 1 if q.get("done") else 0
        mark = "✅" if q.get("done") else "▫️"
        lines.append(f"{mark} {quest_title(q)}\n    {rc.bar(have, q['need'], 8)} {have}/{q['need']}")
    lines += [
        "",
        f"📊 پیشرفت: {done_n}/{len(view['quests'])}",
        f"💰 هر ماموریت: {rc.fmt(view['prize'])} سکه + {QUEST_PET_XP} XP پت",
        f"🎁 هر ۳ تا: صندوقِ {rc.fmt(view['prize'] * 2)} سکه" + (" ✅ گرفته شد" if view["bonus_paid"] else ""),
        f"🔄 ماموریت‌های تازه تا {rc.until_midnight_text()} دیگر",
    ]
    return "\n".join(lines)


def daily_text(res: dict, tag: str = "") -> str:
    day = res["cycle_day"]
    dots = "".join("🟩" if i <= day else "⬜️" for i in range(1, STREAK_CYCLE + 1))
    head = "🎉 <b>صندوقِ روزِ هفتم!</b> جایزه دو برابر" if day == STREAK_CYCLE else "🎁 جایزه روزانه گرفته شد"
    lines = [
        head + (f" — {tag}" if tag else ""),
        f"💰 +{rc.fmt(res['paid'])} سکه — موجودی: {rc.fmt(res['balance'])}",
        f"🔥 زنجیره: {res['streak']} روزِ پیاپی (رکورد {res.get('best', res['streak'])})",
        f"{dots}  (روزِ {day} از {STREAK_CYCLE})",
        f"⏭ فردا: {rc.fmt(res['next'])} سکه — اگر تا ۴۸ ساعت نیایی زنجیره از نو شروع می‌شود",
    ]
    if res.get("quests"):
        lines += [""] + done_lines(res["quests"])
    return "\n".join(lines)


def _kb(uid: int, *, quests: bool = False, daily: bool = False, refresh_btn: bool = False):
    from bot.button_emoji import btn
    row = []
    if daily:
        row.append(btn("جایزه روزانه", "rw_daily", callback_data=f"dr:claim:{uid}"))
    if quests:
        row.append(btn("ماموریت‌ها", "rw_quests", callback_data=f"dr:quests:{uid}"))
    if refresh_btn:
        row.append(btn("به‌روزرسانی", "rw_refresh", callback_data=f"dr:quests:{uid}"))
    return InlineKeyboardMarkup(inline_keyboard=[row]) if row else None


HELP = (
    "🎁 <b>جایزه روزانه و ماموریت‌ها</b>\n\n"
    "• «جایزه روزانه» — هر ۲۴ ساعت یک بار سکه؛ هر روزِ پیاپی +۱۰٪، روزِ هفتم دو برابر!\n"
    "• «ماموریت» — ۳ ماموریتِ امروز و پیشرفتشان\n\n"
    "تنظیمِ مالک: «جایزه روزانه روشن/خاموش»، «جایزه روزانه مقدار 10»،\n"
    "«ماموریت روشن/خاموش»، «ماموریت جایزه 3»"
)

_DAILY_WORDS = ("جایزه روزانه", "پاداش روزانه")
_QUEST_WORDS = ("ماموریت روزانه", "ماموریت ها", "ماموریتها", "ماموریت")
_FIRST = ("جایزه", "پاداش", "ماموریت", "مأموریت")


def _split(t: str):
    """('daily'|'quest', باقی‌ی متن) یا None."""
    for kind, words in (("daily", _DAILY_WORDS), ("quest", _QUEST_WORDS)):
        for w in words:
            if t == w or t.startswith(w + " "):
                return kind, t[len(w):].strip()
    return None


def is_command(text: str) -> bool:
    if not isinstance(text, str) or len(text) > 40 or not text.lstrip().startswith(_FIRST):
        return False
    hit = _split(rc.normalize(text))
    if not hit:
        return False
    rest = hit[1]
    if not rest:
        return True
    parts = rest.split()
    if parts[0] in rc.ON_WORDS or parts[0] in ("وضعیت", "راهنما"):
        return len(parts) == 1
    return parts[0] in ("مقدار", "جایزه") and len(parts) == 2 and parts[1].isdigit()


def status_text(cfg: dict) -> str:
    return (
        "🎁 <b>جایزه روزانه و ماموریت</b>\n\n"
        f"جایزه روزانه: {rc.onoff(cfg.get('daily_reward_enabled'))} — پایه {cfg.get('daily_reward_amount', 10)} سکه\n"
        f"ماموریت روزانه: {rc.onoff(cfg.get('quests_enabled'))} — هر ماموریت {cfg.get('quest_prize', 3)} سکه\n\n"
        + HELP
    )


async def _claim_view(bot, cid: int, uid: int) -> tuple[str | None, InlineKeyboardMarkup | None, bool]:
    """(متن، دکمه، موفق؟)؛ متنِ None یعنی خاموش و کاربرِ عادی (بی‌جواب)."""
    try:
        res = await sync_to_async(claim_daily_sync)(cid, uid)
    except ClaimError as e:
        if str(e) == "off":
            if not await rc.is_owner(cid, uid):
                return None, None, False
            return "⛔️ جایزه روزانه در این گروه خاموش است؛ روشن کردن: «جایزه روزانه روشن»", None, False
        cfg = await sync_to_async(_cfg_sync)(cid)
        return str(e), _kb(uid, quests=bool(cfg.get("quests_enabled"))), False
    tag = await rc.mention(bot, cid, uid)
    return daily_text(res, tag), _kb(uid, quests=res.get("quests_on", False)), True


async def _quests_view(bot, cid: int, uid: int) -> tuple[str | None, InlineKeyboardMarkup | None]:
    view = await sync_to_async(_quests_view_sync)(cid, uid)
    if view is None:
        if not await rc.is_owner(cid, uid):
            return None, None
        return "⛔️ ماموریت روزانه در این گروه خاموش است؛ روشن کردن: «ماموریت روشن»", None
    st = _CHAT.get((cid, uid))
    pending = st[1] if st and st[0] == day_key() else 0
    tag = await rc.mention(bot, cid, uid)
    return quests_text(view, pending, tag), _kb(uid, daily=view["daily_on"], refresh_btn=True)


async def handle(message) -> bool:
    text = message.text or ""
    if not is_command(text):
        return False
    bot = message.bot
    cid, uid = int(message.chat.id), int(message.from_user.id)
    kind, rest = _split(rc.normalize(text))
    db = sync_to_async

    async def reply(msg, markup=None):
        await rc.reply(message, msg, markup)
        return True

    if rest:
        parts = rest.split()
        owner = await rc.is_owner(cid, uid)
        if not owner:
            cfg = await db(_cfg_sync)(cid)
            if not cfg.get("daily_reward_enabled" if kind == "daily" else "quests_enabled"):
                return False               # خاموش: عضوِ عادی بی‌جواب
        if parts[0] in ("وضعیت", "راهنما"):
            return await reply(status_text(await db(_cfg_sync)(cid)))
        if not owner:
            return await reply("⛔️ این تنظیم فقط با مالکِ گروه است.")
        if parts[0] in rc.ON_WORDS:
            field = "daily_reward_enabled" if kind == "daily" else "quests_enabled"
            cfg = await db(_set_cfg_sync)(cid, **{field: rc.ON_WORDS[parts[0]]})
            if kind == "quest":
                await refresh(force=True)
            return await reply(status_text(cfg))
        field = "daily_reward_amount" if kind == "daily" else "quest_prize"
        if (kind == "daily") != (parts[0] == "مقدار") or not parts[1].isdigit():
            return await reply("❌ مثال: «جایزه روزانه مقدار 10» یا «ماموریت جایزه 3»")
        lo, hi = LIMITS[field]
        val = int(parts[1])
        if not lo <= val <= hi:
            return await reply(f"❌ مقدار باید بین {lo} و {hi} باشد.")
        return await reply(status_text(await db(_set_cfg_sync)(cid, **{field: val})))

    if kind == "daily":
        msg, kb, _ok = await _claim_view(bot, cid, uid)
    else:
        msg, kb = await _quests_view(bot, cid, uid)
    if msg is None:
        return False
    return await reply(msg, kb)


async def handle_callback(cb) -> None:
    """dr:claim:<uid> / dr:quests:<uid> — فقط صاحبِ دکمه؛ پیام درجا ویرایش می‌شود."""
    parts = (cb.data or "").split(":")
    if len(parts) != 3 or not parts[2].lstrip("-").isdigit():
        await cb.answer()
        return
    owner_id = int(parts[2])
    if cb.from_user.id != owner_id:
        await cb.answer("این دکمه مالِ شما نیست؛ خودتان دستور را بزنید.", show_alert=False)
        return
    msg = cb.message
    if msg is None or msg.chat.type not in rc.GROUP_TYPES:
        await cb.answer()
        return
    cid = int(msg.chat.id)
    if parts[1] == "claim":
        text, kb, ok = await _claim_view(cb.bot, cid, owner_id)
        if text is None:
            await cb.answer("خاموش است.")
            return
        if not ok:
            await cb.answer(text.split("\n")[0][:180], show_alert=True)
            return
    else:
        text, kb = await _quests_view(cb.bot, cid, owner_id)
        if text is None:
            await cb.answer("خاموش است.")
            return
    await rc.edit(cb.bot, cid, msg.message_id, text, kb)
    await cb.answer()
