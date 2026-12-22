"""پنلِ دکمه‌ایِ «قوانین مسابقه» — صفحه‌ی زنده‌ی پنلِ مدیریتِ گروه.

  p:match              → نمایش
  cmd:mt_lock          → حالتِ بعدیِ «قفل وسط بازی» (مالک/ادمین، مثلِ دستورِ متنی)
  cmd:mt_owner|mt_mult → نمایشِ مالک / تاس ضریبی (فقط مالک)
  cmd:mn_<g|p>_<+|->   → حداقلِ مبلغِ مسابقه‌ی گروهی / پیوی (فقط مالک)
  p:kinds · cmd:mk_<kind|ties> → بازی‌ها و تساوی در همه‌ی گروه‌ها (فقط سازنده‌ی ربات)

همه‌ی نوشتن‌ها از همان توابعِ دستورهای متنی رد می‌شود تا کش‌ها هم‌زمان بمانند.
"""
from __future__ import annotations

from aiogram.types import InlineKeyboardButton as B, InlineKeyboardMarkup
from asgiref.sync import sync_to_async

from bot import game_kinds as gk
from bot import game_min_bet, live_game_lock, multiplier_dice, owner_privacy
from bot import rewards_common as rc
from bot.button_emoji import btn
from bot.panel_ui import SEP, toggle_label
from bot.rewards_panel import step

# 0 = بدونِ حداقلِ اختصاصیِ گروه (فقط حداقلِ سراسری)
MIN_LADDER = (0, 5, 10, 20, 30, 50, 100, 150, 200, 300, 500, 1000, 2000, 5000, 10000)
LOCK_LABELS = {
    live_game_lock.MODE_OFF: "خاموش",
    live_game_lock.MODE_PLAYERS: "معمولی",
    live_game_lock.MODE_STRICT: "سخت‌گیر (+)",
    live_game_lock.MODE_ALWAYS: "همیشگی (-)",
}
_LOCK_ORDER = tuple(LOCK_LABELS)
OWNER_ONLY = "🔐 فقط مالکِ گروه می‌تواند این را تغییر دهد."
CREATOR_ONLY = "🔐 این بخش فقط برای سازنده‌ی ربات است."
NOT_REGISTERED = "⚠️ این گروه هنوز ثبت نشده؛ یک بار «همگام‌سازی» بزنید."


def is_action(action: str) -> bool:
    return action.startswith(("mt_", "mn_", "mk_"))


def page_of(action: str) -> str:
    return "kinds" if action.startswith("mk_") else "match"


def _min_text(value: int) -> str:
    return rc.fmt(value) if value else "ندارد"


async def render(cid: int, uid: int | None) -> tuple[str, InlineKeyboardMarkup]:
    from bot.pv_dice import get_min_pv_bet
    cid = int(cid)
    g_min = int(await game_min_bet.get_min_group_bet(cid) or 0)
    p_min = int(await get_min_pv_bet(cid) or 0)
    mult = bool((await multiplier_dice.get_settings(cid, fresh=True)).get("enabled"))
    lock = LOCK_LABELS.get(live_game_lock.mode(cid), "خاموش")
    hidden = owner_privacy.is_hidden(cid)
    text = "\n".join([
        "⚖️ <b>قوانین مسابقه</b>",
        SEP,
        f"💰 حداقل مسابقه‌ی گروهی: {_min_text(g_min)}",
        f"💌 حداقل مسابقه‌ی پیوی: {_min_text(p_min)}",
        f"🔒 قفل وسط بازی: {lock}",
        f"🎲 تاس ضریبی: {rc.onoff(mult)}",
        f"👑 نمایش مالک: {rc.onoff(not hidden)}",
        "",
        f"💡 وقتی حداقل «ندارد» است، فقط حداقلِ سراسری ({game_min_bet.GLOBAL_MIN_BET} سکه) اعمال می‌شود.",
        "با حداقلِ گروهی، بازیِ رایگان هم شروع نمی‌شود.",
        "مبلغِ دلخواه: <code>حداقل گروه 150</code> · <code>حداقل پیوی 150</code>",
    ])

    def num(key: str, title: str, val: int) -> list[B]:
        return [B(text="➖", callback_data=f"cmd:mn_{key}_-"),
                B(text=f"{title}: {_min_text(val)}", callback_data="p:noop"),
                B(text="➕", callback_data=f"cmd:mn_{key}_+")]

    rows = [
        num("g", "حداقل گروه", g_min),
        num("p", "حداقل پیوی", p_min),
        [btn(f"قفل وسط بازی: {lock}", "mt_lock", callback_data="cmd:mt_lock")],
        [btn(toggle_label(mult, "تاس ضریبی"), "mt_mult", callback_data="cmd:mt_mult"),
         btn(toggle_label(not hidden, "نمایش مالک"), "mt_owner", callback_data="cmd:mt_owner")],
    ]
    if rc.is_creator(uid):
        rows.append([btn("بازی‌ها در همه‌ی گروه‌ها", "mt_kinds", callback_data="p:kinds")])
    rows.append([B(text="‹ بازگشت", callback_data="p:game"), B(text="خانه", callback_data="p:0")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _kind_keys() -> list[str]:
    return [k for k in gk.KINDS if k not in gk.ALWAYS_ON]


def render_kinds() -> tuple[str, InlineKeyboardMarkup]:
    text = "\n".join([
        "🌐 <b>بازی‌های مسابقه‌ای — همه‌ی گروه‌ها</b>",
        SEP,
        "⚠️ هر تغییر در <b>همه‌ی گروه‌های ربات</b> اعمال می‌شود.",
        "با خاموش کردن، مسابقه‌های در جریان تمام می‌شوند و مسابقه‌ی تازه ساخته نمی‌شود.",
        "تساویِ خاموش = راندِ اضافه تا برنده مشخص شود.",
    ])
    items = [B(text=toggle_label(gk.is_enabled(k), f"{gk.get(k).emoji} {gk.get(k).title}"),
               callback_data=f"cmd:mk_{k}") for k in _kind_keys()]
    rows = [items[i:i + 2] for i in range(0, len(items), 2)]
    rows.append([B(text=toggle_label(gk.ties_enabled(), "⚖️ تساوی"), callback_data="cmd:mk_ties")])
    rows.append([B(text="‹ بازگشت", callback_data="p:match"), B(text="خانه", callback_data="p:0")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


async def apply_action(action: str, cid: int, uid: int) -> tuple[bool, str]:
    """خروجی: (تغییر کرد؟، پیامِ toast)."""
    cid, uid = int(cid), int(uid)
    db = sync_to_async

    if action.startswith("mk_"):
        if not rc.is_creator(uid):
            return False, CREATOR_ONLY
        key = action[3:]
        if key == "ties":
            on = not gk.ties_enabled()
            await db(gk.set_ties_enabled_sync)(on)
            return True, toggle_label(on, "تساوی")
        if key not in _kind_keys():
            return False, "❌ نامعتبر"
        on = not gk.is_enabled(key)
        await db(gk.set_enabled_sync)(key, on)
        return True, toggle_label(on, gk.get(key).title)

    if action == "mt_lock":
        if not await rc.is_admin_or_owner(cid, uid):
            return False, "🔐 فقط مالک و ادمین‌ها."
        cur = live_game_lock.mode(cid)
        i = _LOCK_ORDER.index(cur) if cur in _LOCK_ORDER else 0
        new = _LOCK_ORDER[(i + 1) % len(_LOCK_ORDER)]
        if not await db(rc.group_update_sync)(cid, live_game_lock=int(new)):
            return False, NOT_REGISTERED
        live_game_lock._set_cache(cid, int(new))
        return True, f"قفل وسط بازی: {LOCK_LABELS[new]}"

    if not await rc.is_owner(cid, uid):
        return False, OWNER_ONLY

    if action == "mt_mult":
        on = not (await multiplier_dice.get_settings(cid, fresh=True)).get("enabled")
        cfg = await multiplier_dice.set_settings(cid, enabled=on)
        if not cfg.get("exists"):
            return False, NOT_REGISTERED
        return True, toggle_label(on, "تاس ضریبی")

    if action == "mt_owner":
        hide = not owner_privacy.is_hidden(cid)
        if not await db(rc.group_update_sync)(cid, owner_hidden=hide):
            return False, NOT_REGISTERED
        (owner_privacy._HIDDEN.add if hide else owner_privacy._HIDDEN.discard)(cid)
        return True, toggle_label(not hide, "نمایش مالک")

    parts = action.split("_")
    if len(parts) == 3 and parts[0] == "mn" and parts[1] in ("g", "p") and parts[2] in ("+", "-"):
        from bot.pv_dice import get_min_pv_bet, set_min_pv_bet
        group = parts[1] == "g"
        old = int(await (game_min_bet.get_min_group_bet if group else get_min_pv_bet)(cid) or 0)
        new = step(old, MIN_LADDER, parts[2])
        # مقدارِ دستیِ بزرگ‌تر از آخرین پله با «+» نباید کم شود
        if new == old or (parts[2] == "+" and new < old):
            return False, "این آخرین پله است."
        if group:
            if await game_min_bet.set_min_group_bet(cid, new) is None:
                return False, NOT_REGISTERED
        else:
            await set_min_pv_bet(cid, new)
        return True, f"حداقل {'گروه' if group else 'پیوی'}: {_min_text(new)}"
    return False, "❌ نامعتبر"
