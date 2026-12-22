"""پنلِ دکمه‌ایِ «جوایز و سرگرمی» گروه — نسخه‌ی تلگرامیِ دستورهای متنیِ روبیکا.

داخلِ پنلِ مدیریتِ گروه (هم در گروه، هم در پیوی با گروهِ انتخاب‌شده) یک صفحه‌ی زنده است:
  p:rewards           → نمایش
  cmd:rwt_<key>       → روشن/خاموشِ یک بخش (یا all_on / all_off)
  cmd:rwn_<key>_<+|-> → کم/زیادِ یک عدد روی پله‌های ازپیش‌تعیین‌شده

دیدن برای هر کسی که پنل را می‌بیند (مالک/ادمین)؛ تغییر فقط با مالکِ گروه (جایزه‌ها از
کیف پولِ همین گروه پرداخت می‌شود). گردونه مثلِ دستورِ متنی‌اش فقط با سازنده/مجازِ لیگ.
"""
from __future__ import annotations

import logging

from aiogram.types import InlineKeyboardButton as B, InlineKeyboardMarkup
from asgiref.sync import sync_to_async

from bot import rewards_common as rc
from bot.button_emoji import btn
from bot.panel_ui import SEP, toggle_label

logger = logging.getLogger(__name__)

# کلیدِ کوتاهِ callback → (فیلدِ گروه، عنوان)
TOGGLES: dict[str, tuple[str, str]] = {
    "act": ("activity_coins_enabled", "💬 سکه فعالیت"),
    "quiz": ("quiz_enabled", "🧠 کوئیز"),
    "pet": ("pets_enabled", "🐾 پت جنگی"),
    "daily": ("daily_reward_enabled", "🎁 جایزه روزانه"),
    "quest": ("quests_enabled", "🎯 ماموریت"),
    "wheel": ("roulette_enabled", "🎡 گردونه"),
}
_MASTER_KEYS = ("act", "quiz", "pet", "daily", "quest")   # همان «سیستم جوایز روشن/خاموش»

# کلیدِ کوتاه → (فیلد، عنوانِ کوتاه، پسوند، پله‌ها)
NUMBERS: dict[str, tuple[str, str, str, tuple[int, ...]]] = {
    "aa": ("activity_coin_amount", "💬 سکه هر نوبت", "", (1, 2, 3, 5, 10, 20, 50, 100, 200, 500, 1000)),
    "ae": ("activity_every", "💬 هر چند پیام", "", (5, 10, 15, 20, 30, 50, 100, 200, 500)),
    "qp": ("quiz_prize", "🧠 جایزه کوئیز", "", (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 5000)),
    "qn": ("quiz_per_day", "🧠 کوئیز در ساعت", "", (1, 2, 3, 4)),
    "dr": ("daily_reward_amount", "🎁 جایزه روزانه", "", (1, 5, 10, 20, 50, 100, 200, 500, 1000)),
    "qs": ("quest_prize", "🎯 جایزه ماموریت", "", (1, 2, 3, 5, 10, 20, 50, 100, 200, 500)),
    "pp": ("pet_price_percent", "🐾 قیمت پت", "٪", (25, 50, 75, 100, 150, 200, 300, 500, 1000)),
}

# activity_daily_cap: _apply_memo کلِ cfg را از همین ردیف می‌سازد؛ نبودنش = سقفِ صفر (بی‌سقف)
_ALL_FIELDS = (tuple(f for f, _ in TOGGLES.values()) + tuple(v[0] for v in NUMBERS.values())
               + ("activity_daily_cap",))


def step(value: int, ladder: tuple[int, ...], direction: str) -> int:
    """پله‌ی بعدی/قبلی؛ مقدارِ بیرونِ پله‌ها به نزدیک‌ترین پله در همان جهت می‌رود."""
    v = int(value or 0)
    if direction == "+":
        return next((x for x in ladder if x > v), ladder[-1])
    return next((x for x in reversed(ladder) if x < v), ladder[0])


def _values_sync(cid: int) -> dict:
    return rc.group_values_sync(cid, *_ALL_FIELDS)


def _update_sync(cid: int, **fields) -> dict:
    rc.group_update_sync(cid, **fields)
    return _values_sync(cid)


def panel_text(row: dict) -> str:
    def on(key: str) -> str:
        return "✅" if row.get(TOGGLES[key][0]) else "⛔️"

    lines = [
        "🎁 <b>جوایز و سرگرمی گروه</b>",
        SEP,
        f"{on('act')} 💬 سکه فعالیت — هر {row.get('activity_every') or 0} پیام = "
        f"{rc.fmt(row.get('activity_coin_amount') or 0)} سکه",
        f"{on('quiz')} 🧠 کوئیز — جایزه {rc.fmt(row.get('quiz_prize') or 0)} · ساعتی "
        f"{row.get('quiz_per_day') or 1} بار",
        f"{on('pet')} 🐾 پت جنگی — قیمت {row.get('pet_price_percent') or 100}٪",
        f"{on('daily')} 🎁 جایزه روزانه — پایه {rc.fmt(row.get('daily_reward_amount') or 0)} سکه",
        f"{on('quest')} 🎯 ماموریت روزانه — هر کدام {rc.fmt(row.get('quest_prize') or 0)} سکه",
        f"{on('wheel')} 🎡 گردونه روزانه",
        "",
        "💡 همه‌ی جایزه‌ها از کیف پولِ همین گروه پرداخت می‌شود.",
        "🔐 تغییر فقط با مالکِ گروه · گردونه با سازنده‌ی ربات.",
        "👥 دستورِ اعضا: «لول من»، «جایزه روزانه»، «ماموریت»، «پت من»، «گردونه»",
    ]
    return "\n".join(lines)


def panel_kb(row: dict, *, back: str = "game") -> InlineKeyboardMarkup:
    def tg(key: str) -> B:
        field, title = TOGGLES[key]
        return B(text=toggle_label(bool(row.get(field)), title), callback_data=f"cmd:rwt_{key}")

    rows = [
        [tg("act"), tg("quiz")],
        [tg("pet"), tg("daily")],
        [tg("quest"), tg("wheel")],
        [btn("همه روشن", "rw_all_on", callback_data="cmd:rwt_all_on"),
         btn("همه خاموش", "rw_all_off", callback_data="cmd:rwt_all_off")],
    ]
    for key, (field, title, suffix, _ladder) in NUMBERS.items():
        val = row.get(field) or 0
        rows.append([
            B(text="➖", callback_data=f"cmd:rwn_{key}_-"),
            B(text=f"{title}: {rc.fmt(val)}{suffix}", callback_data="p:noop"),
            B(text="➕", callback_data=f"cmd:rwn_{key}_+"),
        ])
    rows.append([btn("راهنمای جوایز", "rw_help", callback_data="p:4.6")])
    rows.append([B(text="‹ بازگشت", callback_data=f"p:{back}"), B(text="خانه", callback_data="p:0")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def render(cid: int) -> tuple[str, InlineKeyboardMarkup]:
    row = await sync_to_async(_values_sync)(int(cid))
    return panel_text(row), panel_kb(row)


async def _after_change(cid: int, row: dict) -> None:
    """اثرِ فوری در همین پروسه (بقیه‌ی کش‌ها با refresh دقیقه‌ای)."""
    try:
        from bot import activity_rewards, battle_pets, daily_rewards
        activity_rewards._apply_memo(cid, row)
        battle_pets.forget_cfg(cid)
        await daily_rewards.refresh(force=True)
    except Exception:
        logger.exception("rewards panel cache refresh failed chat=%s", cid)


async def apply_action(action: str, cid: int, uid: int) -> tuple[bool, str]:
    """action بدونِ «cmd:»؛ خروجی: (تغییر کرد؟، پیامِ toast)."""
    cid, uid = int(cid), int(uid)
    db = sync_to_async
    if action.startswith("rwt_"):
        key = action[4:]
        if key == "wheel":
            from bot import roulette
            if not roulette.can_manage(uid):
                return False, "🎡 گردونه را فقط سازنده‌ی ربات روشن/خاموش می‌کند."
        elif not await rc.is_owner(cid, uid):
            return False, "🔐 فقط مالکِ گروه می‌تواند جوایز را تغییر دهد."
        if key in ("all_on", "all_off"):
            on = key == "all_on"
            row = await db(_update_sync)(cid, **{TOGGLES[k][0]: on for k in _MASTER_KEYS})
            await _after_change(cid, row)
            return True, "✅ همه‌ی جوایز روشن شد" if on else "⛔️ همه‌ی جوایز خاموش شد"
        if key not in TOGGLES:
            return False, "❌ نامعتبر"
        field, title = TOGGLES[key]
        cur = await db(_values_sync)(cid)
        new = not bool(cur.get(field))
        row = await db(_update_sync)(cid, **{field: new})
        await _after_change(cid, row)
        return True, toggle_label(new, title)

    if action.startswith("rwn_"):
        body = action[4:]
        key, _, direction = body.rpartition("_")
        if key not in NUMBERS or direction not in ("+", "-"):
            return False, "❌ نامعتبر"
        if not await rc.is_owner(cid, uid):
            return False, "🔐 فقط مالکِ گروه می‌تواند جوایز را تغییر دهد."
        field, title, suffix, ladder = NUMBERS[key]
        cur = await db(_values_sync)(cid)
        old = int(cur.get(field) or 0)
        new = step(old, ladder, direction)
        # مقدارِ دستیِ بزرگ‌تر از آخرین پله (مثلاً کوئیز 100000) با «+» نباید کم شود
        if new == old or (direction == "+" and new < old) or (direction == "-" and new > old):
            return False, "این آخرین پله است."
        row = await db(_update_sync)(cid, **{field: new})
        await _after_change(cid, row)
        return True, f"{title}: {rc.fmt(new)}{suffix}"

    return False, "❌ نامعتبر"


def is_action(action: str) -> bool:
    return action.startswith(("rwt_", "rwn_"))
