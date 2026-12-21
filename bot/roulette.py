"""گردونه / قرعه‌کشیِ روزانه — بر اساسِ مجموعِ ورودیِ معتبرِ امروز (پورت از روبیکا، ۲۰۲۶-۱۲).

هر کاربر روزی یک بار یکی از ۳ گردونه را می‌چرخاند؛ هر گردونه حداقلِ «ورودیِ امروز» دارد
(فقط بازی‌های کامل با برنده: تساوی، لغو و بازگشتِ ورودی حساب نمی‌شود). ۵۰٪ پوچ، وگرنه
جایزه‌ی تصادفی در بازه‌ی همان گردونه، از کیف‌پولِ همان گروه (type="bonus").

نسخه‌ی تلگرام: منو در خودِ گروه با دکمه‌های شیشه‌ایِ مخصوصِ همان کاربر باز می‌شود و
پیام درجا ویرایش می‌شود (روبیکا به‌خاطرِ محدودیتش منو را به پیوی می‌فرستاد).

روشن/خاموش و تنظیمِ گردونه‌ها فقط با سازنده‌ی ربات (مثلِ روبیکا). حداقل/جایزه‌ی هر گردونه
برای هر گروه جدا تنظیم‌شدنی است (roulette_wheels).
"""
from __future__ import annotations

import logging
import random
import re
from datetime import datetime, timedelta

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from asgiref.sync import sync_to_async

from bot import rewards_common as rc

logger = logging.getLogger(__name__)

WHEELS: dict[int, dict] = {
    1: {"key": "special", "name": "گردونه ویژه", "emoji": "🎟",
        "min_wager": 10_000, "prize_min": 100, "prize_max": 300, "empty_chance": 0.50},
    2: {"key": "vip", "name": "گردونه VIP", "emoji": "💎",
        "min_wager": 20_000, "prize_min": 250, "prize_max": 750, "empty_chance": 0.50},
    3: {"key": "supervip", "name": "گردونه سوپر VIP", "emoji": "👑",
        "min_wager": 30_000, "prize_min": 400, "prize_max": 1_000, "empty_chance": 0.50},
}

WHEEL_MIN_WAGER_MAX = 1_000_000_000
WHEEL_PRIZE_MAX = 100_000_000
_WHEEL_FIELDS = ("min_wager", "prize_min", "prize_max")
NOT_COUNTED_NOTE = "ℹ️ فقط بازی‌های کامل با برنده حساب می‌شوند (تساوی، پایانِ مهلت و لغو نه)."
DESC_PRIZE = "جایزه گردونه"

_GAME_ID_RE = re.compile(r"آیدی بازی\s+(\d+)")
_INVITE_RE = re.compile(r"دعوت:([^\s·\n]+)")
_REFUND_MARKERS = ("بازگشت ورودی", "برد اشتراکی", "بدون امتیاز")


# ─── تنظیمِ گردونه‌ها ─────────────────────────────────────────────────────────

def _clean_overrides(raw) -> dict[int, dict]:
    out: dict[int, dict] = {}
    if not isinstance(raw, dict):
        return out
    for key, val in raw.items():
        try:
            wid = int(key)
        except (TypeError, ValueError):
            continue
        if wid not in WHEELS or not isinstance(val, dict):
            continue
        item = {}
        for f in _WHEEL_FIELDS:
            try:
                n = int(val.get(f))
            except (TypeError, ValueError):
                continue
            if n >= 0:
                item[f] = n
        if item:
            out[wid] = item
    return out


def merge_wheels(raw) -> dict[int, dict]:
    """گردونه‌های پیش‌فرض + تنظیمِ گروه؛ تنظیمِ ناسازگار → پیش‌فرض."""
    over = _clean_overrides(raw)
    out = {wid: dict(w, custom=False) for wid, w in WHEELS.items()}
    for wid, item in over.items():
        cand = dict(out[wid])
        cand.update(item)
        lo, hi = int(cand["prize_min"]), int(cand["prize_max"])
        if 1 <= int(cand["min_wager"]) <= WHEEL_MIN_WAGER_MAX and 1 <= lo <= hi <= WHEEL_PRIZE_MAX:
            cand["custom"] = True
            out[wid] = cand
    mins = [int(out[w]["min_wager"]) for w in sorted(out)]
    if any(b <= a for a, b in zip(mins, mins[1:])):
        return {wid: dict(w, custom=False) for wid, w in WHEELS.items()}
    return out


def validate_wheels(raw) -> str | None:
    over = _clean_overrides(raw)
    merged = {wid: dict(w) for wid, w in WHEELS.items()}
    for wid, item in over.items():
        merged[wid].update(item)
    for wid in sorted(merged):
        w = merged[wid]
        if not 1 <= int(w["min_wager"]) <= WHEEL_MIN_WAGER_MAX:
            return f"حداقل ورودیِ گردونه {wid} باید بین 1 و {WHEEL_MIN_WAGER_MAX:,} باشد."
        lo, hi = int(w["prize_min"]), int(w["prize_max"])
        if not 1 <= lo <= hi <= WHEEL_PRIZE_MAX:
            return f"جایزه‌ی گردونه {wid} باید بین 1 و {WHEEL_PRIZE_MAX:,} باشد و «از» بزرگ‌تر از «تا» نباشد."
    mins = [int(merged[w]["min_wager"]) for w in sorted(merged)]
    if any(b <= a for a, b in zip(mins, mins[1:])):
        return ("حداقل ورودیِ گردونه‌ها باید به ترتیب بیشتر شود (گردونه 1 کمتر از 2، گردونه 2 کمتر از 3).\n"
                f"الان: 1 = {mins[0]:,} · 2 = {mins[1]:,} · 3 = {mins[2]:,}")
    return None


def _group_sync(cid: int) -> dict:
    return rc.group_values_sync(cid, "roulette_enabled", "roulette_wheels", "name")


def wheels_for_sync(cid: int) -> dict[int, dict]:
    return merge_wheels(_group_sync(cid).get("roulette_wheels") or {})


def _save_wheels_sync(cid: int, raw: dict) -> None:
    rc.group_update_sync(cid, roulette_wheels=raw)


def _get_overrides_sync(cid: int) -> dict:
    raw = _group_sync(cid).get("roulette_wheels") or {}
    return {str(k): dict(v) for k, v in _clean_overrides(raw).items()}


_NUM = r"(\d[\d,٬]*)"


def _to_int(s: str) -> int:
    return int(s.replace(",", "").replace("٬", ""))


def parse_wheel_config_command(t: str):
    """(«show»|«reset»|«min»|«prize»|«help», payload) یا None. t نرمال‌شده است."""
    if not t.startswith("گردونه"):
        return None
    rest = t[len("گردونه"):].strip()
    if rest in ("تنظیمات", "تنظیم", "تنظیمات گردونه"):
        return ("show", None)
    if rest in ("پیش فرض", "پیشفرض"):
        return ("reset", None)
    m = re.match(r"^([123])\s+(.+)$", rest)
    if not m:
        return None
    wid, tail = int(m.group(1)), m.group(2).strip()
    m = re.fullmatch(r"(?:حداقل|حداقل ورودی)\s+" + _NUM + r"(?:\s*سکه)?", tail)
    if m:
        return ("min", (wid, _to_int(m.group(1))))
    m = re.fullmatch(r"جایزه\s+" + _NUM + r"(?:\s*(?:تا)\s*" + _NUM + r")?(?:\s*سکه)?", tail)
    if m:
        lo = _to_int(m.group(1))
        hi = _to_int(m.group(2)) if m.group(2) else lo
        return ("prize", (wid, lo, hi))
    return ("help", None)


WHEEL_CONFIG_HELP = (
    "⚙️ <b>تنظیمِ گردونه‌ها</b>\n"
    "━━━━━━━━━━━━━━━━━━━━\n"
    "• <code>گردونه 1 حداقل 15000</code> — حداقل ورودیِ امروز برای گردونه 1\n"
    "• <code>گردونه 1 جایزه 100 تا 400</code> — جایزه‌ی تصادفی بین دو عدد\n"
    "• <code>گردونه 3 جایزه 1000</code> — جایزه‌ی ثابت\n"
    "• <code>گردونه تنظیمات</code> — دیدنِ تنظیمِ فعلی\n"
    "• <code>گردونه پیش فرض</code> — برگشتِ هر ۳ گردونه به حالتِ اول\n\n"
    "شماره‌ها: 1 = ویژه · 2 = VIP · 3 = سوپر VIP\n"
    "حداقل ورودی‌ها باید به ترتیب بیشتر شوند (1 < 2 < 3). احتمالِ پوچ همان ۵۰٪ است."
)


def format_wheels_settings(wheels: dict[int, dict]) -> str:
    lines = ["⚙️ <b>تنظیمِ فعلیِ گردونه‌ها</b>", "━━━━━━━━━━━━━━━━━━━━"]
    for wid in (1, 2, 3):
        w = wheels[wid]
        tag = " (دلخواه)" if w.get("custom") else " (پیش‌فرض)"
        prize = (f"{int(w['prize_min']):,}" if int(w["prize_min"]) == int(w["prize_max"])
                 else f"{int(w['prize_min']):,} تا {int(w['prize_max']):,}")
        lines.append(f"{wid}. {w['emoji']} {w['name']}{tag}\n"
                     f"   حداقل ورودیِ امروز: {int(w['min_wager']):,} سکه\n"
                     f"   جایزه: {prize} سکه")
    lines += ["", WHEEL_CONFIG_HELP]
    return "\n".join(lines)


# ─── محاسبه‌ی ورودیِ معتبرِ امروز ───────────────────────────────────────────────

def _day_bounds(day: str):
    start = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=rc.TEHRAN)
    return start, start + timedelta(days=1)


def qualified_daily_wager_sync(cid: int, uid: int, day: str | None = None) -> int:
    """مجموعِ ورودیِ «بازی‌های معتبرِ» امروز. بازی‌ای که استرداد/برد اشتراکی دارد
    (تساوی، لغو، تایم‌اوت) کلاً کنار گذاشته می‌شود. تاس ضریبی فقط وقتی حساب می‌شود که کامل
    و با برد/باخت تمام شده باشد."""
    from django.db.models import Q
    from account.models import MultiplierDiceGame, WalletTransaction

    start, end = _day_bounds(day or rc.day_key())
    bets = list(WalletTransaction.objects.filter(
        telegram_chat_id=cid, telegram_user_id=uid, type="bet",
        created_at__gte=start, created_at__lt=end,
    ).values_list("id", "amount", "description"))
    if not bets:
        return 0

    mult_ok: set[int] = set()
    mp_ids = [i for i, _a, d in bets if "تاس ضریبی" in (d or "")]
    if mp_ids:
        for bet_id, rounds, dice in MultiplierDiceGame.objects.filter(
            bet_tx_id__in=mp_ids, result__in=("win", "lose"),
        ).values_list("bet_tx_id", "rounds", "dice_values"):
            if len(dice or []) >= int(rounds or 0):
                mult_ok.add(int(bet_id))

    def keys(desc: str) -> set:
        out = set()
        m = _GAME_ID_RE.search(desc or "")
        if m:
            out.add(("g", m.group(1)))
        m = _INVITE_RE.search(desc or "")
        if m:
            out.add(("i", m.group(1)))
        return out

    bet_keys = set()
    for _i, _a, d in bets:
        bet_keys |= keys(d)
    bad: set = set()
    if bet_keys:
        markers = Q()
        for mk in _REFUND_MARKERS:
            markers |= Q(description__contains=mk)
        # استرداد می‌تواند کمی بعد از نیمه‌شب ثبت شود؛ سقفِ زمانی نمی‌گذاریم
        for desc in (WalletTransaction.objects.filter(telegram_chat_id=cid, created_at__gte=start)
                     .filter(markers).values_list("description", flat=True)):
            bad |= keys(desc) & bet_keys

    total = 0
    for tx_id, amount, desc in bets:
        if "تاس ضریبی" in (desc or ""):
            if tx_id in mult_ok:
                total += abs(int(amount or 0))
            continue
        if keys(desc) & bad:
            continue
        total += abs(int(amount or 0))
    return total


def _today_spin_sync(cid: int, uid: int) -> dict | None:
    from account.models import RouletteDailySpin
    return RouletteDailySpin.objects.filter(
        telegram_chat_id=cid, telegram_user_id=uid, day_key=rc.day_key(),
    ).values("wheel", "prize_amount").first()


def roll_prize(wheel_id: int, wheels: dict | None = None) -> int:
    """۰ = پوچ؛ وگرنه مبلغِ تصادفی در بازه‌ی گردونه (مضربِ ۵۰ وقتی هر دو سرِ بازه مضربِ ۵۰ باشند)."""
    w = (wheels or WHEELS)[int(wheel_id)]
    if random.random() < float(w["empty_chance"]):
        return 0
    lo_v, hi_v = int(w["prize_min"]), int(w["prize_max"])
    step = 50 if lo_v % 50 == 0 and hi_v % 50 == 0 and lo_v > 0 else 1
    return random.randint(lo_v // step, hi_v // step) * step


def perform_spin_sync(cid: int, uid: int, wid: int) -> dict:
    """status: disabled|already|ineligible|paid|empty|error"""
    from django.db import IntegrityError, transaction
    from account.models import RouletteDailySpin

    if wid not in WHEELS:
        return {"status": "error"}
    g = _group_sync(cid)
    if not g.get("roulette_enabled"):
        return {"status": "disabled"}
    wheels = merge_wheels(g.get("roulette_wheels") or {})
    w = wheels[wid]
    day = rc.day_key()
    if RouletteDailySpin.objects.filter(telegram_chat_id=cid, telegram_user_id=uid, day_key=day).exists():
        return {"status": "already", "wheel_name": w["name"]}
    daily = qualified_daily_wager_sync(cid, uid, day)
    if daily < int(w["min_wager"]):
        return {"status": "ineligible", "daily": daily, "need": int(w["min_wager"]), "wheel_name": w["name"]}
    prize = roll_prize(wid, wheels)
    try:
        with transaction.atomic():
            RouletteDailySpin.objects.create(telegram_chat_id=cid, telegram_user_id=uid, day_key=day,
                                             wheel=wid, prize_amount=int(prize))
            balance = None
            if prize > 0:
                balance = rc.pay_locked(cid, uid, prize, f"{DESC_PRIZE} {w['name']} · {day}")
    except IntegrityError:
        return {"status": "already", "wheel_name": w["name"]}
    except Exception:
        logger.exception("roulette spin failed chat=%s user=%s wheel=%s", cid, uid, wid)
        return {"status": "error"}
    return {"status": "paid" if prize > 0 else "empty", "prize": int(prize), "balance": balance,
            "wheel_name": w["name"], "wheel_emoji": w["emoji"], "daily": daily}


# ─── متن‌ها ──────────────────────────────────────────────────────────────────

def _progress_ratio(current: int, target: int) -> float:
    cur = max(0, int(current or 0))
    tgt = max(1, int(target or 1))
    return 100.0 if cur >= tgt else (cur * 100.0) / tgt


def _progress_bar(pct: float, width: int = 10) -> str:
    pct = max(0.0, min(100.0, float(pct)))
    filled = width if pct >= 100 else max(0, min(width - 1, int(pct * width / 100)))
    return "■" * filled + "□" * (width - filled)


def _pct_txt(pct: float) -> str:
    p = max(0.0, min(100.0, float(pct)))
    if p >= 100:
        return "100"
    txt = f"{p:.1f}"
    if float(txt) >= 100:
        return "99.9"
    return txt[:-2] if txt.endswith(".0") else txt


def next_wheel(daily: int, wheels: dict) -> dict | None:
    d = int(daily or 0)
    for wid in sorted(wheels):
        if d < int(wheels[wid]["min_wager"]):
            return wheels[wid]
    return None


def format_next_wheel_block(daily: int, wheels: dict) -> str:
    d = int(daily or 0)
    w = next_wheel(d, wheels)
    if w is None:
        top = wheels[max(wheels)]
        return f"🏁 به بالاترین گردونه ({top['emoji']} {top['name']}) رسیدید!"
    target = int(w["min_wager"])
    pct = _progress_ratio(d, target)
    return (f"⏳ تا {w['emoji']} {w['name']}: {target - d:,} سکه ورودیِ دیگر\n"
            f"{_progress_bar(pct)} {_pct_txt(pct)}٪")


def format_need_more(daily: int, target: int, wheels: dict) -> str:
    return ("⛔️ برای چرخاندنِ گردونه، مجموعِ ورودیِ امروزِ شما باید حداقل "
            f"{target:,} سکه باشد.\n\n"
            f"🪙 ورودیِ امروز: {int(daily or 0):,} سکه\n"
            f"{format_next_wheel_block(daily, wheels)}\n\n{NOT_COUNTED_NOTE}")


def format_odds_text(wheels: dict) -> str:
    lines = ["🎲 <b>شانس و جوایزِ گردونه</b>", "━━━━━━━━━━━━━━━━━━━━",
             "هر روز فقط یک چرخش — بین ۳ گردونه یکی را انتخاب کنید.",
             "احتمالِ پوچ در همه‌ی گردونه‌ها: ۵۰٪", ""]
    for wid in (1, 2, 3):
        w = wheels[wid]
        lines.append(f"{w['emoji']} {w['name']}\n"
                     f"   حداقل ورودیِ امروز: {int(w['min_wager']):,} سکه\n"
                     f"   جایزه (اگر پوچ نشود): {int(w['prize_min']):,} تا {int(w['prize_max']):,}")
        lines.append("")
    return "\n".join(lines).rstrip()


def format_menu_text(daily: int, wheels: dict, tag: str = "") -> str:
    lines = ["🎰 <b>گردونه روزانه</b>" + (f" — {tag}" if tag else ""), "━━━━━━━━━━━━━━━━━━━━",
             f"🪙 مجموعِ ورودیِ امروز: {int(daily or 0):,} سکه", format_next_wheel_block(daily, wheels), "",
             "یک گردونه انتخاب کنید (روزانه فقط یک چرخش):"]
    for wid in (1, 2, 3):
        w = wheels[wid]
        mark = "✅" if int(daily or 0) >= int(w["min_wager"]) else "🔒"
        lines.append(f"{mark} {w['emoji']} {w['name']} — حداقل {int(w['min_wager']):,}")
    if next_wheel(daily, wheels) is not None:
        lines += ["", "💡 روزانه فقط یک چرخش دارید؛ اگر الان بچرخانید، امروز دیگر به گردونه‌ی بالاتر نمی‌رسید."]
    lines += ["", NOT_COUNTED_NOTE]
    return "\n".join(lines)


def format_confirm_text(wid: int, wheels: dict) -> str:
    w = wheels[int(wid)]
    return (f"{w['emoji']} انتخابِ شما: <b>{w['name']}</b>\n\n"
            "شما روزانه فقط یکی از ۳ گردونه را می‌توانید بچرخانید.\nآیا مطمئن هستید؟")


def _cb(uid: int, action: str, wid: int = 0) -> str:
    return f"rl:{uid}:{action}:{wid}"


def menu_kb(uid: int, daily: int, wheels: dict) -> InlineKeyboardMarkup:
    from bot.button_emoji import btn
    rows = []
    for wid in (1, 2, 3):
        w = wheels[wid]
        ok = int(daily or 0) >= int(w["min_wager"])
        label = f"{w['emoji']} {w['name']}" if ok else f"🔒 {w['name']}"
        rows.append([InlineKeyboardButton(text=label, callback_data=_cb(uid, "pick", wid))])
    rows.append([btn("شانس و جوایز", "rw_roulette", callback_data=_cb(uid, "odds"))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def confirm_kb(uid: int, wid: int) -> InlineKeyboardMarkup:
    from bot.button_emoji import btn
    return InlineKeyboardMarkup(inline_keyboard=[
        [btn("بله، بچرخون", "rw_spin", callback_data=_cb(uid, "yes", wid)),
         btn("خیر", "rw_cancel", callback_data=_cb(uid, "back"))],
    ])


def back_kb(uid: int) -> InlineKeyboardMarkup:
    from bot.button_emoji import btn
    return InlineKeyboardMarkup(inline_keyboard=[[btn("بازگشت به گردونه‌ها", "btn_back",
                                                       callback_data=_cb(uid, "back"))]])


# ─── دستورها ─────────────────────────────────────────────────────────────────
OPEN_CMDS = frozenset({"گردونه", "قرعه کشی", "قرعهکشی"})
ADMIN_CMDS = {"گردونه روشن": "on", "قرعه کشی روشن": "on", "گردونه خاموش": "off", "قرعه کشی خاموش": "off",
              "گردونه وضعیت": "status", "قرعه کشی وضعیت": "status"}


def is_command(text: str) -> bool:
    if not isinstance(text, str) or len(text) > 60 or not text.lstrip().startswith(("گردونه", "قرعه")):
        return False
    t = rc.normalize(text)
    return t.startswith("گردونه") or t.startswith("قرعه کشی") or t.startswith("قرعهکشی")


def can_manage(user_id) -> bool:
    from bot.league import is_league_allowed_user
    return rc.is_creator(user_id) or is_league_allowed_user(user_id)


async def _menu_payload(cid: int, uid: int, bot) -> tuple[str, InlineKeyboardMarkup | None]:
    wheels = await sync_to_async(wheels_for_sync)(cid)
    daily = await sync_to_async(qualified_daily_wager_sync)(cid, uid)
    spun = await sync_to_async(_today_spin_sync)(cid, uid)
    tag = await rc.mention(bot, cid, uid)
    if spun:
        wname = wheels.get(int(spun["wheel"]), {}).get("name", "گردونه")
        prize = int(spun.get("prize_amount") or 0)
        res = (f"ℹ️ {tag} امروز {wname} را چرخاندی و {prize:,} سکه بردی." if prize
               else f"ℹ️ {tag} امروز {wname} را چرخاندی (پوچ).")
        return res + "\nفردا دوباره می‌توانی بچرخانی.", None
    if daily < int(wheels[1]["min_wager"]):
        return f"{tag}\n" + format_need_more(daily, int(wheels[1]["min_wager"]), wheels), None
    return format_menu_text(daily, wheels, tag), menu_kb(uid, daily, wheels)


async def handle(message) -> bool:
    text = message.text or ""
    if not is_command(text):
        return False
    bot = message.bot
    cid, uid = int(message.chat.id), int(message.from_user.id)
    t = rc.normalize(text).replace("قرعهکشی", "قرعه کشی")
    db = sync_to_async

    async def reply(msg, markup=None):
        await rc.reply(message, msg, markup)
        return True

    # کاما/٬ در عدد بماند («15,000»)؛ normalize علائم را حذف می‌کند
    light = " ".join((text or "").translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
                     .replace("\u200c", " ").replace("ي", "ی").replace("ك", "ک").split())
    cfg_cmd = parse_wheel_config_command(light)
    if cfg_cmd is not None:
        if not can_manage(uid):
            return False
        kind, payload = cfg_cmd
        if kind == "help":
            return await reply("❌ فرمتِ نامعتبر.\n\n" + WHEEL_CONFIG_HELP)
        if kind == "show":
            return await reply(format_wheels_settings(await db(wheels_for_sync)(cid)))
        if kind == "reset":
            await db(_save_wheels_sync)(cid, {})
            return await reply("✅ هر ۳ گردونه به تنظیمِ پیش‌فرض برگشت.\n\n"
                               + format_wheels_settings(await db(wheels_for_sync)(cid)))
        raw = await db(_get_overrides_sync)(cid)
        wid = int(payload[0])
        item = dict(raw.get(str(wid)) or {})
        if kind == "min":
            item["min_wager"] = int(payload[1])
        else:
            item["prize_min"], item["prize_max"] = int(payload[1]), int(payload[2])
        raw[str(wid)] = item
        err = validate_wheels(raw)
        if err:
            return await reply(f"❌ ذخیره نشد: {err}")
        await db(_save_wheels_sync)(cid, raw)
        return await reply("✅ ذخیره شد.\n\n" + format_wheels_settings(await db(wheels_for_sync)(cid)))

    action = ADMIN_CMDS.get(t)
    if action:
        if not can_manage(uid):
            return await reply("⛔️ فقط سازنده‌ی ربات می‌تواند گردونه را روشن/خاموش کند.")
        if action == "status":
            g = await db(_group_sync)(cid)
            return await reply(f"🎰 وضعیتِ گردونه: {rc.onoff(g.get('roulette_enabled'))}")
        on = action == "on"
        await db(rc.group_update_sync)(cid, roulette_enabled=on)
        return await reply(f"✅ گردونه {'روشن' if on else 'خاموش'} شد.\n\n"
                           "دستورِ اعضا: <code>گردونه</code> یا <code>قرعه کشی</code>")

    if t not in OPEN_CMDS:
        if t.startswith("گردونه"):
            return await reply(
                "دستوراتِ گردونه:\n"
                "• <code>گردونه</code> / <code>قرعه کشی</code>\n"
                "• <code>گردونه روشن</code> / <code>گردونه خاموش</code> (سازنده)\n"
                "• <code>گردونه وضعیت</code>\n"
                "• <code>گردونه تنظیمات</code> — حداقل و جایزه‌ی هر گردونه (سازنده)")
        return False

    g = await db(_group_sync)(cid)
    if not g.get("roulette_enabled"):
        return await reply("⛔️ گردونه در این گروه خاموش است.")
    msg, kb = await _menu_payload(cid, uid, bot)
    return await reply(msg, kb)


_INFLIGHT: set[tuple[int, int]] = set()


async def handle_callback(cb) -> None:
    """rl:<uid>:<action>:<wid> — فقط صاحبِ منو؛ پیام درجا ویرایش می‌شود."""
    parts = (cb.data or "").split(":")
    msg = cb.message
    if len(parts) != 4 or msg is None or not parts[1].lstrip("-").isdigit():
        await cb.answer()
        return
    owner, action = int(parts[1]), parts[2]
    try:
        wid = int(parts[3])
    except ValueError:
        wid = 0
    uid = int(cb.from_user.id)
    if uid != owner:
        await cb.answer("این گردونه مالِ شما نیست؛ خودتان «گردونه» را بزنید.")
        return
    cid = int(msg.chat.id)
    bot = cb.bot
    db = sync_to_async
    g = await db(_group_sync)(cid)
    if not g.get("roulette_enabled"):
        await cb.answer("⛔️ گردونه خاموش است.", show_alert=True)
        return
    wheels = merge_wheels(g.get("roulette_wheels") or {})

    if action == "odds":
        await rc.edit(bot, cid, msg.message_id, format_odds_text(wheels), back_kb(uid))
        await cb.answer()
        return
    if action == "back":
        text, kb = await _menu_payload(cid, uid, bot)
        await rc.edit(bot, cid, msg.message_id, text, kb)
        await cb.answer()
        return
    if wid not in wheels:
        await cb.answer()
        return
    if action == "pick":
        daily = await db(qualified_daily_wager_sync)(cid, uid)
        w = wheels[wid]
        if daily < int(w["min_wager"]):
            await cb.answer(f"🔒 برای {w['name']} باید {int(w['min_wager']) - daily:,} سکه‌ی دیگر بازی کنید.",
                            show_alert=True)
            return
        if await db(_today_spin_sync)(cid, uid):
            await cb.answer("امروز قبلاً چرخانده‌اید.", show_alert=True)
            return
        await rc.edit(bot, cid, msg.message_id, format_confirm_text(wid, wheels), confirm_kb(uid, wid))
        await cb.answer()
        return
    if action != "yes":
        await cb.answer()
        return

    key = (cid, uid)
    if key in _INFLIGHT:
        await cb.answer()                 # کلیکِ هم‌زمان؛ بی‌صدا
        return
    _INFLIGHT.add(key)
    try:
        await rc.edit(bot, cid, msg.message_id, f"{wheels[wid]['emoji']} گردونه می‌چرخه… 🎡")
        result = await db(perform_spin_sync)(cid, uid, wid)
    finally:
        _INFLIGHT.discard(key)
    status = result.get("status")
    tag = await rc.mention(bot, cid, uid)
    if status == "paid":
        text = (f"{result['wheel_emoji']} <b>{result['wheel_name']}</b>\n\n"
                f"🎉 تبریک {tag}! <b>{int(result['prize']):,} سکه</b> بردی و به موجودی‌ات اضافه شد.\n"
                f"💰 موجودی: {rc.fmt(result.get('balance'))}")
    elif status == "empty":
        text = (f"{result['wheel_emoji']} <b>{result['wheel_name']}</b>\n\n"
                f"😶 {tag} پوچ شد!\nامروز دیگر نمی‌شود چرخاند — فردا شانسِ دوباره داری.")
    elif status == "already":
        text = f"ℹ️ {tag} امروز قبلاً گردونه چرخاندی."
    elif status == "ineligible":
        text = f"{tag}\n" + format_need_more(int(result.get("daily") or 0),
                                             int(result.get("need") or wheels[1]["min_wager"]), wheels)
    elif status == "disabled":
        text = "⛔️ گردونه خاموش است."
    else:
        text = "❌ خطا در چرخشِ گردونه. دوباره تلاش کنید."
    await rc.edit(bot, cid, msg.message_id, text)
    await cb.answer()
