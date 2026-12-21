"""
«💰 سود مالک» — پنلِ مالیِ پیوی، فقط مالکِ گروه (پورت از روبیکا bot/owner_profit.py ۲۰۲۶-۱۰-۱۷).

یک روز (۰۰:۰۰ تا ۲۴:۰۰ تهران؛ امروز تا همین لحظه) یا یک هفته (شنبه تا جمعه):
- حقِ واسطه‌ی کل = ورودی‌ها − بردها − ورودی‌های برگشتی (لغو) همه‌ی مسابقه‌ها (گروهی و پیوی).
  هر مسابقه مالِ روزی است که تمام شده (آخرین ردیفِ «آیدی بازی»)، نه روزی که ورودی کسر شد.
- سهمِ هر ادمین = حقِ واسطه‌ی ثبت‌شده به نامِ او (type=fee) × درصدِ سهمش (AdminAccounting).
- سهمِ مالک = حقِ واسطه‌ی کل − سهمِ ادمین‌ها.
- جوایزی که مالک می‌دهد: چالش، لیگ (پله + نفراتِ برتر)، گردونه، آمارِ روزانه، فعالیت/کوئیز/
  جایزه روزانه/ماموریت.
- تاس ضریبی: بازیِ مستقیم با خانه؛ سود/ضررش ۱۰۰٪ مالِ مالک (از MultiplierDiceGame).
- فروشگاه پت: سکه‌ای که اعضا خرج کرده‌اند درآمدِ مالک است.
- سودِ خالصِ مالک = سهمِ مالک − جوایز + نتیجه‌ی تاس ضریبی + فروشگاه پت.
پیشرفته‌تر از روبیکا: جوایزِ آمارِ روزانه جدا شمرده می‌شوند و جوایزِ type=win (لیگ/آمار) دیگر
به‌اشتباه از حقِ واسطه کم نمی‌شوند.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta

import jdatetime
from aiogram.types import InlineKeyboardButton as IKB, InlineKeyboardMarkup
from asgiref.sync import sync_to_async
from django.db.models import Count, Q, Sum
from django.utils import timezone

PREFIX = "pf:op:"
MAX_DAYS_BACK = 400
MAX_WEEKS_BACK = 60
DAY_SHIFT = timedelta(minutes=5)     # مسابقه‌ای که چند دقیقه بعد از نیمه‌شب تسویه شد مالِ همان روز
_BET_TYPES = ("bet",)
_WIN_TYPES = ("win",)
_PRIZE_TYPES = ("admin_increase", "bonus", "win")
_GAME_ID_RE = re.compile(r"آیدی بازی (\d+)")
_WEEKDAYS = ("دوشنبه", "سه‌شنبه", "چهارشنبه", "پنج‌شنبه", "جمعه", "شنبه", "یکشنبه")
_ACTIVITY_DESCS = ("جایزه فعالیت گروه", "جایزه کوئیز", "جایزه روزانه", "جایزه ماموریت روزانه")
_PLUS_TYPES = ("admin_increase", "win", "bonus")
_MINUS_TYPES = ("admin_decrease", "bet", "pet_shop")


def clamp_offset(mode: str, offset) -> int:
    try:
        n = int(offset)
    except (TypeError, ValueError):
        n = 0
    return max(0, min(MAX_WEEKS_BACK if mode == "w" else MAX_DAYS_BACK, n))


def period_bounds(mode: str, offset: int, now=None):
    """(شروع، پایانِ مؤثر، پایانِ کامل) — پایانِ مؤثر برای امروز/این هفته همین لحظه است."""
    now = now or timezone.now()
    today = (timezone.localtime(now) - DAY_SHIFT).date()
    if mode == "w":
        week_start = today - timedelta(days=(today.weekday() - 5) % 7)      # شنبه
        first = week_start - timedelta(days=7 * offset)
        last = first + timedelta(days=7)
    else:
        first = today - timedelta(days=offset)
        last = first + timedelta(days=1)
    start = timezone.make_aware(datetime.combine(first, datetime.min.time())) + DAY_SHIFT
    full_end = timezone.make_aware(datetime.combine(last, datetime.min.time())) + DAY_SHIFT
    return start, min(full_end, now), full_end


def _jdate(d) -> str:
    return jdatetime.date.fromgregorian(date=d).strftime("%Y/%m/%d")


def period_title(mode: str, offset: int, now=None) -> tuple[str, str]:
    start, end, full_end = period_bounds(mode, offset, now)
    first_day = (timezone.localtime(start) - DAY_SHIFT).date()
    if mode == "w":
        head = "این هفته" if offset == 0 else ("هفته قبل" if offset == 1 else f"{offset} هفته قبل")
        title = f"{head} · {_jdate(first_day)} تا {_jdate(first_day + timedelta(days=6))}"
        rng = "از شنبه تا جمعه"
    else:
        head = "امروز" if offset == 0 else ("دیروز" if offset == 1 else f"{offset} روز قبل")
        title = f"{head} · {_WEEKDAYS[first_day.weekday()]} {_jdate(first_day)}"
        rng = "از 00:00 تا 24:00"
    if end < full_end:
        rng += f" (تا الان {timezone.localtime(end):%H:%M})"
    return title, rng


# ─── محاسبه ─────────────────────────────────────────────────────────────────
def compute_sync(chat_id: int, start, end) -> dict:
    from account.models import AdminAccounting, MultiplierDiceGame, WalletTransaction
    from bot.cache_manager import is_owner

    cid = int(chat_id)
    qs = WalletTransaction.objects.filter(telegram_chat_id=cid, created_at__gte=start, created_at__lt=end)

    wide = WalletTransaction.objects.filter(
        telegram_chat_id=cid, created_at__gte=start - timedelta(days=1), created_at__lt=end + timedelta(days=1),
        type__in=_BET_TYPES + _WIN_TYPES, description__contains="آیدی بازی",
    )
    per_game = defaultdict(lambda: [0, None])          # gid → [ورودی − برد، آخرین زمان]
    for typ, amount, desc, at in wide.values_list("type", "amount", "description", "created_at").iterator():
        m = _GAME_ID_RE.search(desc or "")
        if not m:
            continue
        g = per_game[m.group(1)]
        g[0] += abs(int(amount or 0)) * (1 if typ in _BET_TYPES else -1)
        if g[1] is None or at > g[1]:
            g[1] = at
    games = {gid: v[0] for gid, v in per_game.items() if start <= v[1] < end}

    no_id = (qs.filter(type__in=_BET_TYPES + _WIN_TYPES).exclude(description__contains="آیدی بازی")
             .exclude(description__contains="تاس ضریبی").exclude(description__contains="جایزه"))
    bets = abs(int(no_id.filter(type__in=_BET_TYPES).aggregate(v=Sum("amount"))["v"] or 0))
    wins = abs(int(no_id.filter(type__in=_WIN_TYPES).aggregate(v=Sum("amount"))["v"] or 0))
    refunds = abs(int(qs.filter(type__in=("admin_increase", "bonus"), description__startswith="بازگشت ورودی")
                      .exclude(description__contains="تاس ضریبی").aggregate(v=Sum("amount"))["v"] or 0))
    total_fee = sum(games.values()) + bets - wins - refunds

    collected: dict[int, dict] = {}
    for aid, amount, at in qs.filter(type="fee").values_list("telegram_user_id", "amount", "created_at").iterator():
        r = collected.setdefault(int(aid), {"fee": 0, "games": 0, "first": at, "last": at, "days": set()})
        r["fee"] += abs(int(amount or 0))
        r["games"] += 1
        r["first"] = min(r["first"], at)
        r["last"] = max(r["last"], at)
        r["days"].add(timezone.localtime(at).date())
    pcts = dict(AdminAccounting.objects.filter(telegram_chat_id=cid, admin_id__in=list(collected))
                .values_list("admin_id", "share_percent"))
    admins = []
    for aid, r in collected.items():
        if is_owner(cid, aid):                       # مالک: همه‌اش سهمِ مالک است
            continue
        pct = max(0, min(100, int(pcts.get(aid, 50))))
        admins.append({"admin_id": aid, "fee": r["fee"], "percent": pct, "share": r["fee"] * pct // 100,
                       "games": r["games"], "first": r["first"], "last": r["last"], "days": len(r["days"])})
    admins.sort(key=lambda r: (-r["share"], r["admin_id"]))
    admin_total = sum(r["share"] for r in admins)

    def _prize(cond) -> int:
        return abs(int(qs.filter(cond).aggregate(v=Sum("amount"))["v"] or 0))

    challenge = _prize(Q(type__in=_PRIZE_TYPES, description__icontains="جایزه چالش"))
    league = _prize(Q(type__in=_PRIZE_TYPES) & (Q(description__icontains="(لیگ پله")
                                                 | Q(description__icontains="جایزه لیگ")))
    wheel = _prize(Q(type__in=_PRIZE_TYPES, description__icontains="جایزه گردونه"))
    stat = _prize(Q(type__in=_PRIZE_TYPES, description__icontains="جایزه آمار روزانه"))
    activity = _prize(Q(type="bonus", description__in=_ACTIVITY_DESCS))
    pet_shop = abs(int(qs.filter(type="pet_shop").aggregate(v=Sum("amount"))["v"] or 0))

    mp = (MultiplierDiceGame.objects.filter(telegram_chat_id=cid, created_at__gte=start, created_at__lt=end)
          .exclude(result="refund")
          .aggregate(cnt=Count("id"), bets=Sum("bet_amount"), payouts=Sum("payout"), fees=Sum("fee_amount")))
    mp_count, mp_bets = int(mp["cnt"] or 0), int(mp["bets"] or 0)
    mp_payouts, mp_fee = int(mp["payouts"] or 0), int(mp["fees"] or 0)
    mp_net = mp_bets - mp_payouts                    # مثبت = سودِ مالک

    owner_fee = total_fee - admin_total
    prizes = challenge + league + wheel + stat + activity
    net = owner_fee - prizes + mp_net + pet_shop
    return {
        "total_fee": total_fee, "games": len(games), "admins": admins, "admin_total": admin_total,
        "owner_fee": owner_fee, "challenge": challenge, "league": league, "wheel": wheel, "stat": stat,
        "activity": activity, "pet_shop": pet_shop, "prizes": prizes,
        "multiplier_count": mp_count, "multiplier_bets": mp_bets, "multiplier_payouts": mp_payouts,
        "multiplier_fee": mp_fee, "multiplier_net": mp_net, "net": net,
        "balance_start": group_balance_at(cid, start), "balance_end": group_balance_at(cid, end),
    }


def group_balance_at(chat_id: int, at) -> int:
    """ترازِ کلِ گروه (جمعِ موجودیِ اعضا) در لحظه‌ی at — از balance_afterِ آخرین تراکنشِ هر نفر."""
    from account.models import TelegramGroupMember, WalletTransaction

    cid = int(chat_id)
    current = {int(u): int(b or 0) for u, b in
               TelegramGroupMember.objects.filter(telegram_chat_id=cid).values_list("telegram_user_id", "point")}
    if at >= timezone.now():
        return sum(current.values())
    base = WalletTransaction.objects.filter(telegram_chat_id=cid).exclude(type__in=("fee", "game_note"))
    before = {int(u): int(b or 0) for u, b in
              base.filter(created_at__lt=at).order_by("telegram_user_id", "-created_at", "-id")
              .distinct("telegram_user_id").values_list("telegram_user_id", "balance_after")}
    after = {}
    for u, typ, amount, bal in (base.filter(created_at__gte=at).exclude(telegram_user_id__in=list(before))
                                .order_by("telegram_user_id", "created_at", "id").distinct("telegram_user_id")
                                .values_list("telegram_user_id", "type", "amount", "balance_after")):
        amount = abs(int(amount or 0))
        delta = amount if typ in _PLUS_TYPES else (-amount if typ in _MINUS_TYPES else 0)
        if typ == "admin_clear":
            delta = -amount
        after[int(u)] = int(bal or 0) - delta
    total = sum(before.values()) + sum(after.values())
    total += sum(b for u, b in current.items() if u not in before and u not in after)
    return total


# ─── متن و دکمه ─────────────────────────────────────────────────────────────
def _n(n) -> str:
    return f"{int(n):,}"


def _balance_change_line(diff: int) -> str:
    if diff > 0:
        return f"📈 تغییر تراز: <code>{_n(diff)}</code> افزایش"
    if diff < 0:
        return f"📉 تغییر تراز: <code>{_n(-diff)}</code> کاهش"
    return "➖ تغییر تراز: بدون تغییر"


def build_text(group_name: str, mode: str, offset: int, data: dict, names: dict, now=None) -> str:
    import html as _h
    title, rng = period_title(mode, offset, now)
    sep = "➖➖➖➖➖➖➖➖➖"
    net = data["net"]
    lines = [
        f"💰 <b>سود مالک</b> | {title}",
        f"📍 گروه: {_h.escape(group_name or '')}",
        f"🕛 بازه: {rng}",
        f"🎲 تعداد مسابقه: <code>{_n(data['games'])}</code>",
        sep,
        f"💹 حق واسطه کل: <b>{_n(data['total_fee'])}</b>",
        f"👥 سهم ادمین‌ها: <code>{_n(data['admin_total'])}</code>",
        f"👑 سهم مالک: <b>{_n(data['owner_fee'])}</b>",
        sep,
    ]
    if data.get("multiplier_count"):
        mp_net = data["multiplier_net"]
        if mp_net > 0:
            mp_res = f"🟢 سود مالک: <b>{_n(mp_net)}</b>"
        elif mp_net < 0:
            mp_res = f"🔴 ضرر مالک: <b>{_n(-mp_net)}</b>"
        else:
            mp_res = "⚪️ نتیجه: 0 (سربه‌سر)"
        lines += [
            "🎲 <b>تاس ضریبی (اختصاصی مالک)</b>",
            f"🎯 تعداد بازی: <code>{_n(data['multiplier_count'])}</code>",
            f"📥 مجموع ورودی: <code>{_n(data['multiplier_bets'])}</code>",
            f"📤 مجموع خروجی: <code>{_n(data['multiplier_payouts'])}</code>",
            mp_res,
            "ℹ️ سود/ضرر تماماً با مالک است (سهمی به ادمین نمی‌رسد).",
            sep,
        ]
    lines += [
        f"💼 تراز شروع: <code>{_n(data['balance_start'])}</code>",
        f"💼 تراز پایان: <code>{_n(data['balance_end'])}</code>",
        _balance_change_line(data["balance_end"] - data["balance_start"]),
        sep,
        f"🎁 جوایز مالک: <b>{_n(data['prizes'])}</b>",
        f"🏆 جوایز چالش: <code>{_n(data['challenge'])}</code>",
        f"🥇 جوایز لیگ: <code>{_n(data['league'])}</code>",
        f"🎡 جوایز گردونه: <code>{_n(data['wheel'])}</code>",
        f"🎖 جوایز آمار روزانه: <code>{_n(data['stat'])}</code>",
        f"💬 فعالیت، کوئیز، روزانه و ماموریت: <code>{_n(data['activity'])}</code>",
        sep,
    ]
    if data.get("pet_shop"):
        lines += [f"🐾 درآمد فروشگاه پت: <code>{_n(data['pet_shop'])}</code>", sep]
    lines.append(f"✅ <b>سود خالص مالک: {_n(net)}</b>" if net >= 0 else f"🔻 <b>زیان مالک: {_n(-net)}</b>")
    if data["admins"]:
        lines += [sep, "👮 <b>ادمین‌ها</b> (سهم از حق واسطه)"]
        for r in data["admins"]:
            name = names.get(r["admin_id"]) or str(r["admin_id"])
            if mode == "w":
                when = f"🕐 روزهای فعال: {r['days']}"
            else:
                first, last = timezone.localtime(r["first"]), timezone.localtime(r["last"])
                when = f"🕐 ساعت کار: <code>{first:%H:%M} - {last:%H:%M}</code>"
            lines += ["", f"👤 ادمین: {name}", f"📊 درصد سهم: {r['percent']}٪",
                      f"💹 حق واسطه: <code>{_n(r['fee'])}</code>", f"💰 سهم ادمین: <b>{_n(r['share'])}</b>",
                      when, f"🎲 تعداد مسابقه: <code>{_n(r['games'])}</code>"]
    else:
        lines += [sep, "👮 هیچ ادمینی حق واسطه نداشته؛ همه‌ی سهم مالِ مالک است."]
    return "\n".join(lines)


def btn_data(group_id: int, mode: str = "d", offset: int = 0) -> str:
    return f"{PREFIX}{int(group_id)}:{mode}:{int(offset)}"


def parse_data(data: str):
    """pf:op:<gid>:<d|w>:<offset> → (gid, mode, offset) یا None"""
    if not (data or "").startswith(PREFIX):
        return None
    parts = data[len(PREFIX):].split(":")
    if len(parts) != 3 or parts[1] not in ("d", "w"):
        return None
    try:
        gid = int(parts[0])
    except ValueError:
        return None
    return gid, parts[1], clamp_offset(parts[1], parts[2])


def keyboard(group_id: int, mode: str, offset: int) -> InlineKeyboardMarkup:
    unit = "هفته" if mode == "w" else "روز"
    nav = []
    if offset < (MAX_WEEKS_BACK if mode == "w" else MAX_DAYS_BACK):
        nav.append(IKB(text=f"◀️ {unit} قبل", callback_data=btn_data(group_id, mode, offset + 1)))
    if offset > 0:
        nav.append(IKB(text="این هفته" if mode == "w" else "امروز", callback_data=btn_data(group_id, mode, 0)))
        nav.append(IKB(text=f"{unit} بعد ▶️", callback_data=btn_data(group_id, mode, offset - 1)))
    from bot.button_emoji import btn
    rows = [nav] if nav else []
    if mode == "w":
        rows.append([btn("نمایش روزانه", "op_daily", callback_data=btn_data(group_id, "d", 0))])
    else:
        rows.append([btn("نمایش هفتگی", "op_weekly", callback_data=btn_data(group_id, "w", 0))])
    rows.append([btn("بروزرسانی", "op_refresh", callback_data=btn_data(group_id, mode, offset)),
                 btn("پنل مالی", "op_back", callback_data="pf:h")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def build(bot, group_id: int, group_name: str, mode: str = "d", offset: int = 0):
    from bot.rewards_common import mentions
    mode = "w" if mode == "w" else "d"
    offset = clamp_offset(mode, offset)
    start, end, _ = period_bounds(mode, offset)
    data = await sync_to_async(compute_sync)(group_id, start, end)
    names = {}
    ids = [r["admin_id"] for r in data["admins"]]
    if ids:
        try:
            names = await mentions(bot, group_id, ids)
        except Exception:
            names = {}
    return build_text(group_name, mode, offset, data, names), keyboard(group_id, mode, offset)


async def handle_callback(call, bot) -> bool:
    """از pv_finance_panel: «pf:op» (دکمه‌ی پنل) یا «pf:op:<gid>:<d|w>:<n>» (ناوبری)."""
    from bot.pv_finance_panel import _resolve_group, get_finance_group
    data = call.data or ""
    uid = call.from_user.id
    parsed = parse_data(data)
    if parsed is None:
        gid = get_finance_group(uid)
        if not gid:
            await call.answer("ابتدا گروه را از پنل مالی انتخاب کنید.", show_alert=True)
            return True
        mode, offset, edit = "d", 0, False
    else:
        gid, mode, offset = parsed
        edit = True
    ctx = await _resolve_group(gid, uid)
    if not ctx or not ctx.get("is_owner"):
        await call.answer("فقط مالکِ گروه.", show_alert=True)
        return True
    await call.answer()
    text, kb = await build(bot, gid, ctx.get("group_name") or str(gid), mode, offset)
    if edit and call.message:
        try:
            await call.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
            return True
        except Exception:
            pass
    await bot.send_message(uid, text, parse_mode="HTML", reply_markup=kb)
    return True
