"""پت جنگی گروه: خریدِ پت، فروشگاهِ ارتقا، تمرین و دوئل — پورت از باتِ روبیکا (۲۰۲۶-۱۲).

هر عضو در هر گروه یک پت دارد (گرگ، اژدها، ربات، عقاب، شیر) با آمارِ پایه و یک حرکتِ ویژه.
با سکه‌ی کیف‌پولِ همان گروه سلاح/زره/طلسم (۴ رده) و تمرین (XP) می‌خرد؛ خرید با نوعِ تراکنشِ
`pet_shop` از موجودی کم می‌شود (درآمدِ گروه در گزارشِ سود).

دوئل: ریپلای روی حریف + «دوئل» → حریف «⚔️ قبول» یا «🏳️ فرار» می‌زند. نبرد نوبتی است
(سرعت، جاخالی، ضربه‌ی بحرانی، خشم زیرِ ۲۵٪ جان، حرکتِ ویژه‌ی هر پت) و پیامش چند بار ویرایش
می‌شود تا نبرد زنده دیده شود. جایزه‌ی دوئل فقط امتیازِ رتبه (ELO) و XP است، نه سکه. هر جفت هر
۱۰ دقیقه یک بار امتیاز می‌گیرد و هر نفر روزی DAILY_RATED_DUELS دوئلِ امتیازی دارد.

نسخه‌ی تلگرام (پیشرفته‌تر): فروشگاه و کارتِ پت دکمه‌ی خرید/تمرین دارند (فقط برای صاحبِ پیام)
و خرید پیام را درجا به‌روز می‌کند.

پیش‌فرض برای هر گروه خاموش؛ روشن/خاموش و ضریبِ قیمت فقط با مالکِ گروه.
"""
from __future__ import annotations

import asyncio
import logging
import random
import secrets
import time

from aiogram.types import InlineKeyboardMarkup
from asgiref.sync import sync_to_async

from bot import rewards_common as rc

logger = logging.getLogger(__name__)

MAX_LEVEL = 30
MAX_TURNS = 12
DUEL_ACCEPT_SECONDS = 90
USER_DUEL_COOLDOWN = 45
PAIR_RATED_COOLDOWN = 600
DAILY_RATED_DUELS = 30
DAILY_TRAININGS = 5
TRAINING_XP = 60
TRAINING_PRICE = 8
ELO_K = 32
FRAME_DELAY = 1.6
CFG_TTL = 60
TX_TYPE = "pet_shop"

SPECIES: dict[str, dict] = {
    "wolf": {"name": "گرگ", "emoji": "🐺", "price": 30, "hp": 104, "atk": 14, "def": 8, "spd": 14, "crit": 12,
             "skill": "زوزه‌ی گله", "desc": "سریع و بی‌رحم؛ ضربه‌ی بحرانی زیاد. ویژه: دو ضربه‌ی پشت‌سرهم"},
    "dragon": {"name": "اژدها", "emoji": "🐉", "price": 60, "hp": 105, "atk": 15, "def": 9, "spd": 8, "crit": 8,
               "skill": "نفس آتشین", "desc": "قوی‌ترین حمله. ویژه: آتشی که از زره رد می‌شود"},
    "robot": {"name": "ربات", "emoji": "🤖", "price": 40, "hp": 120, "atk": 12.5, "def": 13, "spd": 7, "crit": 6,
              "skill": "سپر لیزری", "desc": "تانک آهنی. ویژه: سپری که ضربه‌ی بعدی را خنثی می‌کند"},
    "eagle": {"name": "عقاب", "emoji": "🦅", "price": 30, "hp": 96, "atk": 13, "def": 7, "spd": 18, "crit": 10,
              "skill": "شیرجه‌ی مرگبار", "desc": "سریع‌ترین؛ زیاد جاخالی می‌دهد. ویژه: ضربه‌ی بحرانی حتمی"},
    "lion": {"name": "شیر", "emoji": "🦁", "price": 40, "hp": 114, "atk": 14, "def": 10, "spd": 10, "crit": 7,
             "skill": "غرش پادشاه", "desc": "پرجان و متعادل. ویژه: غرشی که زخم‌ها را درمان می‌کند"},
}
SPECIES_BY_NAME = {v["name"]: k for k, v in SPECIES.items()}

# اسلات → رده (۱..۴) → (نام، قیمت، آمار)
ITEMS: dict[str, dict] = {
    "weapon": {"title": "⚔️ سلاح", "word": "سلاح", "tiers": [
        ("خنجر زنگ‌زده", 10, {"atk": 3}),
        ("شمشیر فولادی", 25, {"atk": 7}),
        ("تبر شعله", 60, {"atk": 12}),
        ("شمشیر اژدهاکُش", 150, {"atk": 18}),
    ]},
    "armor": {"title": "🛡 زره", "word": "زره", "tiers": [
        ("زره چرمی", 10, {"def": 3, "hp": 10}),
        ("زره زنجیری", 25, {"def": 6, "hp": 25}),
        ("زره فولادین", 60, {"def": 10, "hp": 45}),
        ("زره افسانه‌ای", 150, {"def": 15, "hp": 70}),
    ]},
    "charm": {"title": "🔮 طلسم", "word": "طلسم", "tiers": [
        ("طلسم شانس", 10, {"crit": 4, "spd": 1}),
        ("گردنبند باد", 25, {"crit": 7, "spd": 3}),
        ("چشم عقاب", 60, {"crit": 11, "spd": 5}),
        ("قلب ققنوس", 150, {"crit": 15, "spd": 8}),
    ]},
}
SLOT_BY_WORD = {v["word"]: k for k, v in ITEMS.items()}
TIER_BADGE = ["", "⚪️", "🟢", "🟣", "🟠"]
_STAT_FA = {"hp": "جان", "atk": "حمله", "def": "دفاع", "spd": "سرعت", "crit": "بحرانی"}

RANKS = [(0, "🥉 برنزی"), (1100, "🥈 نقره‌ای"), (1250, "🥇 طلایی"), (1400, "💠 الماس"), (1600, "👑 افسانه")]


def rank_title(rating: int) -> str:
    title = RANKS[0][1]
    for need, t in RANKS:
        if int(rating) >= need:
            title = t
    return title


def xp_need(level: int) -> int:
    return 40 + 20 * int(level)


day_key = rc.day_key


def scaled_price(base: int, percent: int) -> int:
    return max(1, (int(base) * int(percent or 100) + 50) // 100)


# ─── آمار و نبرد (خالص؛ بدونِ دیتابیس) ─────────────────────────────────────────

def pet_stats(p: dict) -> dict:
    sp = SPECIES[p["species"]]
    lv = max(1, min(MAX_LEVEL, int(p.get("level") or 1))) - 1
    st = {"hp": sp["hp"] + 8 * lv, "atk": sp["atk"] + 1.5 * lv, "def": sp["def"] + 1.0 * lv,
          "spd": sp["spd"] + 0.5 * lv, "crit": sp["crit"] + 0.3 * lv}
    for slot in ITEMS:
        tier = int(p.get(slot) or 0)
        if tier:
            for k, v in ITEMS[slot]["tiers"][tier - 1][2].items():
                st[k] += v
    st["crit"] = min(50.0, st["crit"])
    st = {k: round(v, 1) for k, v in st.items()}
    st["hp"] = int(st["hp"])
    st["power"] = int(round(st["hp"] * 0.5 + st["atk"] * 4 + st["def"] * 3 + st["spd"] * 2 + st["crit"] * 2))
    return st


def hp_bar(hp: int, max_hp: int, width: int = 10) -> str:
    full = 0 if max_hp <= 0 else int(round(max(0, hp) / max_hp * width))
    return "▰" * full + "▱" * (width - full)


def simulate(a: dict, b: dict, rng: random.Random | None = None) -> dict:
    """a/b: {"stats", "species", "label"}. خروجی: winner ("a"|"b"), events, frames (وضعیتِ جان)."""
    rng = rng or random.Random()
    side = {"a": dict(a), "b": dict(b)}
    for s in side.values():
        s["hp_now"], s["max"] = s["stats"]["hp"], s["stats"]["hp"]
        s["shield"], s["rage"], s["skills"] = False, False, 0
    events: list[str] = []
    frames: list[tuple[int, int, int]] = []

    def attack(att_key: str, def_key: str, *, mult: float = 1.0, force_crit: bool = False,
               pierce: bool = False, tag: str = "") -> None:
        att, dfn = side[att_key], side[def_key]
        if dfn["hp_now"] <= 0:
            return
        dodge = max(3.0, min(30.0, 5 + (dfn["stats"]["spd"] - att["stats"]["spd"]) * 1.0))
        if not force_crit and rng.random() * 100 < dodge:
            events.append(f"💨 {dfn['label']} جاخالی داد!")
            return
        atk = att["stats"]["atk"] * (1.25 if att["rage"] else 1.0)
        mitig = 100.0 / (100.0 + dfn["stats"]["def"] * (1.5 if pierce else 4))   # آتش نصفِ بیشترِ زره را رد می‌کند
        dmg = atk * rng.uniform(0.85, 1.15) * mitig * 1.4 * mult
        crit = force_crit or rng.random() * 100 < att["stats"]["crit"]
        if crit:
            dmg *= 1.8
        dmg = max(1, int(round(dmg)))
        if dfn["shield"]:
            dfn["shield"] = False
            dmg = max(1, int(round(dmg * 0.3)))
            events.append(f"🛡 سپر لیزری {dfn['label']} ضربه را خنثی کرد ({dmg})")
        dfn["hp_now"] -= dmg
        if crit:
            events.append(f"💥 ضربه‌ی بحرانی {att['label']}{tag}: {dmg}")
        elif tag:
            events.append(f"✨ {att['label']}{tag}: {dmg}")
        else:
            events.append(f"⚔️ {att['label']} زد: {dmg}")
        if dfn["hp_now"] > 0 and not dfn["rage"] and dfn["hp_now"] < dfn["max"] * 0.25:
            dfn["rage"] = True
            events.append(f"😡 {dfn['label']} به حالت خشم رفت! (+۲۵٪ حمله)")

    def act(att_key: str, def_key: str) -> None:
        att = side[att_key]
        if att["hp_now"] <= 0 or side[def_key]["hp_now"] <= 0:
            return
        sp = att["species"]
        if att["skills"] < 2 and rng.random() < 0.18:
            att["skills"] += 1
            skill = SPECIES[sp]["skill"]
            if sp == "wolf":
                events.append(f"🐺 {att['label']} «{skill}»!")
                attack(att_key, def_key, mult=0.65)
                attack(att_key, def_key, mult=0.65)
                return
            if sp == "dragon":
                attack(att_key, def_key, mult=1.5, pierce=True, tag=f" «{skill}» 🔥")
                return
            if sp == "robot":
                att["shield"] = True
                events.append(f"🤖 {att['label']} «{skill}» را روشن کرد")
                attack(att_key, def_key, mult=0.8)
                return
            if sp == "eagle":
                attack(att_key, def_key, force_crit=True, tag=f" «{skill}» 🦅")
                return
            if sp == "lion":
                heal = int(att["max"] * 0.15)
                att["hp_now"] = min(att["max"], att["hp_now"] + heal)
                events.append(f"🦁 {att['label']} «{skill}» سر داد و {heal} جان گرفت")
                return
        attack(att_key, def_key)

    turn = 0
    for turn in range(1, MAX_TURNS + 1):
        sa = side["a"]["stats"]["spd"] + rng.uniform(0, 6)
        sb = side["b"]["stats"]["spd"] + rng.uniform(0, 6)
        order = (("a", "b"), ("b", "a")) if sa >= sb else (("b", "a"), ("a", "b"))
        for x, y in order:
            act(x, y)
        frames.append((turn, max(0, side["a"]["hp_now"]), max(0, side["b"]["hp_now"])))
        if side["a"]["hp_now"] <= 0 or side["b"]["hp_now"] <= 0:
            break
    ra, rb = side["a"]["hp_now"] / side["a"]["max"], side["b"]["hp_now"] / side["b"]["max"]
    if side["a"]["hp_now"] <= 0 < side["b"]["hp_now"]:
        winner, how = "b", "ko"
    elif side["b"]["hp_now"] <= 0 < side["a"]["hp_now"]:
        winner, how = "a", "ko"
    else:
        winner, how = ("a" if ra >= rb else "b"), "points"
    return {"winner": winner, "how": how, "turns": turn, "events": events, "frames": frames,
            "max": (side["a"]["max"], side["b"]["max"])}


def elo_delta(r_win: int, r_lose: int) -> int:
    expected = 1.0 / (1.0 + 10 ** ((r_lose - r_win) / 400.0))
    return max(5, int(round(ELO_K * (1.0 - expected))))


def add_xp(level: int, xp: int, gain: int) -> tuple[int, int, bool]:
    level, xp = int(level), int(xp) + int(gain)
    up = False
    while level < MAX_LEVEL and xp >= xp_need(level):
        xp -= xp_need(level)
        level += 1
        up = True
    if level >= MAX_LEVEL:
        xp = 0
    return level, xp, up


# ─── دیتابیس ─────────────────────────────────────────────────────────────────
_PET_FIELDS = ("telegram_chat_id", "telegram_user_id", "species", "name", "level", "xp", "weapon", "armor",
               "charm", "rating", "wins", "losses", "streak", "best_streak", "day_key", "day_duels",
               "day_trainings")


def _get_pet_sync(cid: int, uid: int) -> dict | None:
    from account.models import BattlePet
    return BattlePet.objects.filter(telegram_chat_id=cid, telegram_user_id=uid).values(*_PET_FIELDS).first()


def _group_cfg_sync(cid: int) -> dict:
    return rc.group_values_sync(cid, "pets_enabled", "pet_price_percent")


class ShopError(Exception):
    pass


def _charge_locked(cid: int, uid: int, price: int, what: str) -> int:
    try:
        return rc.charge_locked(cid, uid, price, f"خرید فروشگاه پت: {what}", TX_TYPE)
    except rc.InsufficientFunds as e:
        raise ShopError(str(e)) from None


def buy_sync(cid: int, uid: int, kind: str, arg, percent: int) -> dict:
    """kind: species | item | train. خروجی {"text", "balance"}؛ خطای قابلِ نمایش → ShopError."""
    from django.db import transaction
    from account.models import BattlePet

    with transaction.atomic():
        pet = BattlePet.objects.select_for_update().filter(telegram_chat_id=cid, telegram_user_id=uid).first()
        today = day_key()
        if kind == "species":
            sp = SPECIES[arg]
            if pet and pet.species == arg:
                raise ShopError(f"شما همین الان {sp['emoji']} {sp['name']} دارید.")
            price = scaled_price(sp["price"], percent)
            bal = _charge_locked(cid, uid, price, f"پت {sp['name']}")
            if pet:
                pet.species = arg           # لول، تجهیزات و رتبه می‌ماند؛ فقط نوع عوض می‌شود
                pet.save(update_fields=["species", "updated_at"])
                return {"text": f"🔄 پتِ شما به {sp['emoji']} <b>{sp['name']}</b> تبدیل شد! (−{price} سکه)",
                        "balance": bal}
            BattlePet.objects.create(telegram_chat_id=cid, telegram_user_id=uid, species=arg,
                                     name=sp["name"], day_key=today)
            return {"text": f"🎉 {sp['emoji']} <b>{sp['name']}</b> مالِ شما شد! (−{price} سکه)\n"
                            "با «پت من» کارتش را ببینید و با «فروشگاه پت» قوی‌ترش کنید.", "balance": bal}

        if not pet:
            raise ShopError("اول یک پت بخرید: «خرید پت گرگ» (فهرست: «فروشگاه پت»)")
        if pet.day_key != today:
            pet.day_key, pet.day_duels, pet.day_trainings = today, 0, 0

        if kind == "item":
            slot, tier = arg
            cur = int(getattr(pet, slot) or 0)
            if tier <= cur:
                raise ShopError(f"{ITEMS[slot]['title']} شما الان رده‌ی {cur} است؛ فقط رده‌ی بالاتر خریدنی است.")
            name, base, bonus = ITEMS[slot]["tiers"][tier - 1]
            price = scaled_price(base, percent)
            bal = _charge_locked(cid, uid, price, name)
            setattr(pet, slot, tier)
            pet.save()
            plus = "، ".join(f"+{v} {_STAT_FA[k]}" for k, v in bonus.items())
            return {"text": f"{TIER_BADGE[tier]} <b>{name}</b> خریده شد! ({plus}) — −{price} سکه", "balance": bal}

        if kind == "train":
            if pet.level >= MAX_LEVEL:
                raise ShopError("🏁 پتِ شما به بالاترین سطح رسیده است.")
            if pet.day_trainings >= DAILY_TRAININGS:
                raise ShopError(f"⏳ امروز {DAILY_TRAININGS} بار تمرین کرده‌اید؛ فردا دوباره.")
            price = scaled_price(TRAINING_PRICE, percent)
            bal = _charge_locked(cid, uid, price, "تمرین")
            pet.day_trainings += 1
            pet.level, pet.xp, up = add_xp(pet.level, pet.xp, TRAINING_XP)
            pet.save()
            text = f"🏋️ تمرینِ سخت! +{TRAINING_XP} XP (−{price} سکه، تمرینِ امروز {pet.day_trainings}/{DAILY_TRAININGS})"
            if up:
                text += f"\n⬆️ <b>لول آپ!</b> پتِ شما حالا سطحِ {pet.level} است."
            return {"text": text, "balance": bal}
    raise ShopError("دستورِ نامعتبر")


def _rename_sync(cid: int, uid: int, name: str) -> bool:
    from account.models import BattlePet
    return BattlePet.objects.filter(telegram_chat_id=cid, telegram_user_id=uid).update(name=name) == 1


def _top_sync(cid: int, n: int = 10) -> list:
    from account.models import BattlePet
    return list(BattlePet.objects.filter(telegram_chat_id=cid).order_by("-rating", "-wins", "id")
                .values("telegram_user_id", "species", "name", "level", "rating", "wins", "losses")[:n])


def _set_cfg_sync(cid: int, **fields) -> dict:
    rc.group_update_sync(cid, **fields)
    return _group_cfg_sync(cid)


def settle_duel_sync(cid: int, a_uid: int, b_uid: int, winner_uid: int, rated: bool) -> dict:
    """نتیجه‌ی دوئل در یک تراکنش: رتبه، XP، برد/باخت، رکورد."""
    from django.db import transaction
    from account.models import BattlePet

    today = day_key()
    with transaction.atomic():
        pets = {int(p.telegram_user_id): p for p in BattlePet.objects.select_for_update().filter(
            telegram_chat_id=cid, telegram_user_id__in=[a_uid, b_uid])}
        if len(pets) != 2:
            return {}
        w, l = pets[winner_uid], pets[b_uid if winner_uid == a_uid else a_uid]
        for p in (w, l):
            if p.day_key != today:
                p.day_key, p.day_duels, p.day_trainings = today, 0, 0
        rated = rated and w.day_duels < DAILY_RATED_DUELS and l.day_duels < DAILY_RATED_DUELS
        delta = elo_delta(w.rating, l.rating) if rated else 0
        w_xp = (30 + max(0, l.level - w.level) * 5) if rated else 0
        l_xp = 10 if rated else 0
        w.rating += delta
        l.rating = max(0, l.rating - delta)
        w.wins += 1
        l.losses += 1
        w.streak = w.streak + 1
        l.streak = 0
        w.best_streak = max(w.best_streak, w.streak)
        if rated:
            w.day_duels += 1
            l.day_duels += 1
        w.level, w.xp, w_up = add_xp(w.level, w.xp, w_xp)
        l.level, l.xp, l_up = add_xp(l.level, l.xp, l_xp)
        w.save()
        l.save()
        return {"rated": rated, "delta": delta, "w_xp": w_xp, "l_xp": l_xp, "w_up": w_up, "l_up": l_up,
                "w_level": w.level, "l_level": l.level, "w_rating": w.rating, "l_rating": l.rating,
                "streak": w.streak}


# ─── وضعیت در رم ─────────────────────────────────────────────────────────────
_CFG: dict[int, tuple[float, dict]] = {}
_DUELS: dict[str, dict] = {}                   # شناسه → {cid, a, b, created, msg_id}
_LAST_DUEL: dict[tuple[int, int], float] = {}  # (گروه، کاربر) → زمانِ آخرین دوئل
_PAIR_RATED: dict[tuple, float] = {}           # (گروه، کاربر ۱، کاربر ۲) → زمانِ آخرین دوئلِ امتیازی
_FIGHTING: set[int] = set()                    # کاربرهایی که الان وسطِ نبردند


async def group_cfg(cid: int) -> dict:
    hit = _CFG.get(cid)
    if hit and time.time() - hit[0] < CFG_TTL:
        return hit[1]
    cfg = await sync_to_async(_group_cfg_sync)(cid)
    _CFG[cid] = (time.time(), cfg)
    return cfg


def forget_cfg(cid) -> None:
    try:
        _CFG.pop(int(cid), None)
    except (TypeError, ValueError):
        pass


def _remember_cfg(cid: int, cfg: dict) -> None:
    _CFG[cid] = (time.time(), cfg)


# ─── متن‌ها و دکمه‌ها ─────────────────────────────────────────────────────────

def pet_card(p: dict, tag: str = "") -> str:
    sp = SPECIES[p["species"]]
    st = pet_stats(p)
    lv = int(p["level"])
    need = xp_need(lv)
    xp_line = "🏁 حداکثر سطح" if lv >= MAX_LEVEL else f"{hp_bar(int(p['xp']), need)} {p['xp']}/{need} XP"
    gear = []
    for slot, info in ITEMS.items():
        tier = int(p.get(slot) or 0)
        gear.append(f"{info['title']}: " + (f"{TIER_BADGE[tier]} {info['tiers'][tier - 1][0]}" if tier else "—"))
    wins, losses = int(p["wins"]), int(p["losses"])
    total = wins + losses
    rate = f" ({wins * 100 // total}٪)" if total else ""
    return (
        f"{sp['emoji']} <b>{rc.esc(p['name'])}</b> — {sp['name']} سطحِ {lv}" + (f"\n👤 {tag}" if tag else "") + "\n"
        f"{xp_line}\n"
        "━━━━━━━━━━━━━━\n"
        f"❤️ جان {st['hp']}  ⚔️ حمله {st['atk']}  🛡 دفاع {st['def']}\n"
        f"💨 سرعت {st['spd']}  🎯 بحرانی {st['crit']}٪\n"
        f"💪 قدرتِ کل: <b>{st['power']}</b>\n"
        f"🌟 حرکتِ ویژه: «{sp['skill']}»\n"
        "━━━━━━━━━━━━━━\n"
        + "\n".join(gear) + "\n"
        "━━━━━━━━━━━━━━\n"
        f"🏆 رتبه: {p['rating']} {rank_title(p['rating'])}\n"
        f"⚔️ برد {wins} / باخت {losses}{rate}  🔥 بردِ پیاپی {p['streak']} (رکورد {p['best_streak']})"
    )


def shop_text(pet: dict | None, percent: int) -> str:
    lines = ["🏪 <b>فروشگاه پت</b>", ""]
    if not pet:
        lines.append("🐾 <b>پت‌ها</b> (یکی انتخاب کنید):")
        for sp in SPECIES.values():
            lines.append(f"{sp['emoji']} {sp['name']} — {scaled_price(sp['price'], percent)} سکه\n   {sp['desc']}")
        lines += ["", "خرید: دکمه‌ی زیر یا «خرید پت گرگ»"]
        return "\n".join(lines)
    for slot, info in ITEMS.items():
        cur = int(pet.get(slot) or 0)
        lines.append(f"{info['title']} (فعلی: رده {cur})")
        for i, (name, base, bonus) in enumerate(info["tiers"], start=1):
            plus = "، ".join(f"+{v} {_STAT_FA[k]}" for k, v in bonus.items())
            mark = "✅" if i <= cur else TIER_BADGE[i]
            lines.append(f"  {mark} {i}. {name} ({plus}) — {scaled_price(base, percent)} سکه")
        lines.append("")
    lines += [
        f"🏋️ تمرین: +{TRAINING_XP} XP — {scaled_price(TRAINING_PRICE, percent)} سکه (روزی {DAILY_TRAININGS} بار)",
        "",
        "خرید: دکمه‌های زیر، یا «خرید سلاح 2» / «خرید زره 1» / «خرید طلسم 3» / «تمرین پت»",
        "تعویضِ نوعِ پت (لول و تجهیزات می‌ماند): «خرید پت اژدها»",
    ]
    return "\n".join(lines)


def shop_kb(uid: int, pet: dict | None, percent: int) -> InlineKeyboardMarkup:
    """دکمه‌های خریدِ سریع؛ callback: pet:buy:<uid>:<kind>:<arg>"""
    from aiogram.types import InlineKeyboardButton
    from bot.button_emoji import btn
    rows = []
    if not pet:
        row = []
        for key, sp in SPECIES.items():
            row.append(InlineKeyboardButton(
                text=f"{sp['emoji']} {sp['name']} ({scaled_price(sp['price'], percent)})",
                callback_data=f"pet:buy:{uid}:sp:{key}"))
            if len(row) == 2:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
        return InlineKeyboardMarkup(inline_keyboard=rows)
    row = []
    for slot, info in ITEMS.items():
        cur = int(pet.get(slot) or 0)
        if cur >= 4:
            continue
        name, base, _bonus = info["tiers"][cur]
        row.append(InlineKeyboardButton(
            text=f"{TIER_BADGE[cur + 1]} {info['word']} {cur + 1} ({scaled_price(base, percent)})",
            callback_data=f"pet:buy:{uid}:it:{slot}.{cur + 1}"))
    if row:
        rows.append(row)
    rows.append([
        btn(f"تمرین ({scaled_price(TRAINING_PRICE, percent)})", "rw_pet_train", callback_data=f"pet:buy:{uid}:tr:0"),
        btn("پت من", "rw_pet_card", callback_data=f"pet:card:{uid}"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def card_kb(uid: int) -> InlineKeyboardMarkup:
    from bot.button_emoji import btn
    return InlineKeyboardMarkup(inline_keyboard=[[
        btn("فروشگاه پت", "rw_pet_shop", callback_data=f"pet:shop:{uid}"),
    ]])


HELP_TEXT = (
    "🐾 <b>پت جنگی</b>\n\n"
    "• «فروشگاه پت» — پت‌ها، سلاح، زره، طلسم و تمرین (با دکمه)\n"
    "• «خرید پت گرگ» — گرگ / اژدها / ربات / عقاب / شیر\n"
    "• «پت من» — کارتِ پت (ریپلای روی کسی: پتِ او)\n"
    "• «اسم پت رعد» — نام‌گذاریِ پت\n"
    "• ریپلای روی حریف + «دوئل» — دعوت به نبرد ⚔️\n"
    "• «برترین جنگجو» — جدولِ رتبه‌ی گروه\n\n"
    "🏆 جایزه‌ی دوئل: امتیازِ رتبه و XP؛ هر جفت هر ۱۰ دقیقه یک بار امتیاز می‌گیرد.\n"
    "تنظیمِ مالک: «پت روشن» / «پت خاموش» / «قیمت پت 100» (درصد)"
)


# ─── دستورهای گروه ───────────────────────────────────────────────────────────
_EXACT = {"پت", "پت من", "راهنمای پت", "فروشگاه پت", "تمرین پت", "برترین جنگجو", "برترین جنگجوها",
          "جدول پت", "پت روشن", "پت خاموش", "دوئل", "دوئل پ", "دوئل کن"}
_FIRST_WORDS = ("پت", "راهنمای", "فروشگاه", "تمرین", "برترین", "جدول", "دوئل", "خرید", "اسم", "قیمت")


def is_command(text: str) -> bool:
    if not isinstance(text, str) or len(text) > 40 or not text.lstrip().startswith(_FIRST_WORDS):
        return False                                   # مسیرِ داغ: بدونِ regex برای پیام‌های عادی
    t = rc.normalize(text)
    if not t:
        return False
    if t in _EXACT:
        return True
    return t.startswith(("خرید پت ", "خرید سلاح ", "خرید زره ", "خرید طلسم ", "اسم پت ", "قیمت پت "))


async def _buy(bot, cid: int, uid: int, kind: str, arg, percent: int) -> str:
    if rc.money_locked_in_game(cid, uid):
        raise ShopError("⏳ وسطِ مسابقه نمی‌شود خرید کرد؛ بعد از بازی دوباره بزنید.")
    res = await sync_to_async(buy_sync)(cid, uid, kind, arg, percent)
    text = f"{res['text']}\n💰 موجودی: {rc.fmt(res['balance'])} سکه"
    if kind == "train":
        from bot import daily_rewards
        done = await daily_rewards.record(cid, uid, "train")
        if done:
            text += "\n\n" + "\n".join(daily_rewards.done_lines(done))
    return text


async def handle(message) -> bool:
    text = message.text or ""
    if not is_command(text):
        return False
    bot = message.bot
    cid, uid = int(message.chat.id), int(message.from_user.id)
    t = rc.normalize(text)
    db = sync_to_async

    async def reply(msg, markup=None):
        await rc.reply(message, msg, markup)
        return True

    if t in ("پت روشن", "پت خاموش") or t.startswith("قیمت پت "):
        if not await rc.is_owner(cid, uid):
            return await reply("⛔️ این تنظیم فقط با مالکِ گروه است.")
        if t.startswith("قیمت پت "):
            val = t.split()[-1]
            if not val.isdigit() or not 25 <= int(val) <= 1000:
                return await reply("❌ درصدِ قیمت باید بین 25 و 1000 باشد (100 = قیمتِ پایه).")
            cfg = await db(_set_cfg_sync)(cid, pet_price_percent=int(val))
            _remember_cfg(cid, cfg)
            return await reply(f"✅ قیمت‌های فروشگاهِ پت: {val}٪ قیمتِ پایه.")
        cfg = await db(_set_cfg_sync)(cid, pets_enabled=(t == "پت روشن"))
        _remember_cfg(cid, cfg)
        try:
            from bot import daily_rewards
            await daily_rewards.refresh(force=True)
        except Exception:
            pass
        return await reply(("✅ پت جنگی روشن شد!\n\n" + HELP_TEXT) if cfg.get("pets_enabled") else "⛔️ پت جنگی خاموش شد.")

    cfg = await group_cfg(cid)
    if not cfg.get("pets_enabled"):
        if t in ("پت", "راهنمای پت", "فروشگاه پت") and await rc.is_owner(cid, uid):
            return await reply("⛔️ پت جنگی در این گروه خاموش است؛ روشن کردن: «پت روشن»")
        return False                                   # گروهِ خاموش: دستورهای دیگر بی‌صدا رد می‌شوند
    percent = int(cfg.get("pet_price_percent") or 100)

    if t in ("پت", "راهنمای پت"):
        return await reply(HELP_TEXT)

    if t == "پت من":
        target = rc.reply_target(message) or uid
        pet = await db(_get_pet_sync)(cid, target)
        if not pet:
            if target != uid:
                return await reply("🐾 هنوز پتی ندارد.")
            return await reply("🐾 هنوز پت ندارید! یکی بخرید:", shop_kb(uid, None, percent))
        tag = await rc.mention(bot, cid, target)
        return await reply(pet_card(pet, tag), card_kb(uid) if target == uid else None)

    if t == "فروشگاه پت":
        pet = await db(_get_pet_sync)(cid, uid)
        return await reply(shop_text(pet, percent), shop_kb(uid, pet, percent))

    if t in ("برترین جنگجو", "برترین جنگجوها", "جدول پت"):
        top = await db(_top_sync)(cid)
        if not top:
            return await reply("هنوز کسی پت ندارد.")
        tags = await rc.mentions(bot, cid, [r["telegram_user_id"] for r in top])
        medals = ["🥇", "🥈", "🥉"]
        rows = [f"{medals[i] if i < 3 else f'{i + 1}.'} {SPECIES[r['species']]['emoji']} "
                f"{tags.get(int(r['telegram_user_id']), 'کاربر')}"
                f" — {r['rating']} {rank_title(r['rating'])} (سطح {r['level']}، {r['wins']}/{r['losses']})"
                for i, r in enumerate(top)]
        return await reply("⚔️ <b>برترین جنگجوهای گروه</b>\n\n" + "\n".join(rows))

    if t.startswith("اسم پت "):
        raw = " ".join(str(text).split()[2:]).strip()
        try:
            from bot.profanity import is_offensive
            if is_offensive(raw):
                return await reply("❌ از به‌کار بردنِ کلماتِ توهین‌آمیز و نامناسب خودداری کنید.")
        except Exception:
            pass
        raw = "".join(ch for ch in raw if ch not in "<>[]()*_`~|@&")[:16].strip()
        if not raw:
            return await reply("❌ اسم معتبر نیست.")
        if not await db(_rename_sync)(cid, uid, raw):
            return await reply("🐾 اول یک پت بخرید.")
        return await reply(f"✅ اسمِ پتِ شما شد «{rc.esc(raw)}»")

    # ── خرید ──
    kind, arg = None, None
    if t.startswith("خرید پت "):
        sp = SPECIES_BY_NAME.get(t[len("خرید پت "):].strip())
        if not sp:
            return await reply("❌ پت‌ها: " + " / ".join(v["name"] for v in SPECIES.values()))
        kind, arg = "species", sp
    elif t.startswith(("خرید سلاح ", "خرید زره ", "خرید طلسم ")):
        word, num = t.split()[1], t.split()[-1]
        if not num.isdigit() or not 1 <= int(num) <= 4:
            return await reply("❌ رده باید بین 1 تا 4 باشد. مثال: «خرید سلاح 2»")
        kind, arg = "item", (SLOT_BY_WORD[word], int(num))
    elif t == "تمرین پت":
        kind = "train"
    if kind:
        try:
            return await reply(await _buy(bot, cid, uid, kind, arg, percent))
        except ShopError as e:
            return await reply(str(e))

    if t in ("دوئل", "دوئل پ", "دوئل کن"):
        return await _start_duel(message, cid, uid)
    return False


# ─── دوئل ────────────────────────────────────────────────────────────────────

def _pair_key(cid, a, b):
    return (cid,) + tuple(sorted((a, b)))


def _duel_kb(duel_id: str) -> InlineKeyboardMarkup:
    from bot.button_emoji import btn
    return InlineKeyboardMarkup(inline_keyboard=[[
        btn("قبول دوئل", "rw_pet_accept", callback_data=f"pet:acc:{duel_id}"),
        btn("فرار!", "rw_pet_run", callback_data=f"pet:run:{duel_id}"),
    ]])


async def _start_duel(message, cid: int, uid: int) -> bool:
    bot = message.bot
    db = sync_to_async
    r = message.reply_to_message
    if r is None:
        await rc.reply(message, "⚔️ روی پیامِ حریف ریپلای کنید و بنویسید «دوئل».")
        return True
    if r.from_user is None or r.from_user.is_bot:
        await rc.reply(message, "🤖 با ربات نمی‌شود دوئل کرد!")
        return True
    target = int(r.from_user.id)
    if target == uid:
        await rc.reply(message, "😅 با خودت دوئل؟ یه حریفِ واقعی پیدا کن!")
        return True
    now = time.time()
    if len(_LAST_DUEL) > 5000 or len(_PAIR_RATED) > 5000:          # جلوی رشدِ بی‌پایانِ رم
        for store, ttl in ((_LAST_DUEL, USER_DUEL_COOLDOWN), (_PAIR_RATED, PAIR_RATED_COOLDOWN)):
            for k in [k for k, v in store.items() if now - v > ttl]:
                store.pop(k, None)
    left = USER_DUEL_COOLDOWN - (now - _LAST_DUEL.get((cid, uid), 0))
    if left > 0:
        await rc.reply(message, f"⏳ پتِ شما هنوز خسته است؛ {int(left)} ثانیه‌ی دیگر.")
        return True
    if uid in _FIGHTING or target in _FIGHTING or any(
            d["cid"] == cid and {d["a"], d["b"]} & {uid, target} for d in _DUELS.values()):
        await rc.reply(message, "⏳ یکی از شما الان درگیرِ دوئلِ دیگری است.")
        return True
    mine = await db(_get_pet_sync)(cid, uid)
    if not mine:
        await rc.reply(message, "🐾 اول یک پت بخرید: «فروشگاه پت»")
        return True
    theirs = await db(_get_pet_sync)(cid, target)
    tags = await rc.mentions(bot, cid, [uid, target])
    if not theirs:
        await rc.reply(message, f"🐾 {tags.get(target, 'حریف')} هنوز پت ندارد!")
        return True
    duel_id = secrets.token_hex(4)
    sa, sb = pet_stats(mine), pet_stats(theirs)
    a_sp, b_sp = SPECIES[mine["species"]], SPECIES[theirs["species"]]
    text = (
        "⚔️ <b>چالشِ دوئل!</b>\n\n"
        f"{a_sp['emoji']} {tags.get(uid, 'کاربر')} با «{rc.esc(mine['name'])}» (سطح {mine['level']}، قدرت {sa['power']})\n"
        "🆚\n"
        f"{b_sp['emoji']} {tags.get(target, 'کاربر')} با «{rc.esc(theirs['name'])}» (سطح {theirs['level']}، قدرت {sb['power']})\n\n"
        f"⏳ {DUEL_ACCEPT_SECONDS} ثانیه برای قبول وقت هست…"
    )
    _DUELS[duel_id] = {"cid": cid, "a": uid, "b": target, "created": now, "msg_id": None}
    _LAST_DUEL[(cid, uid)] = now
    msg = await rc.reply(message, text, _duel_kb(duel_id))
    _DUELS[duel_id]["msg_id"] = getattr(msg, "message_id", None)
    try:
        asyncio.get_running_loop().create_task(_expire_later(bot, duel_id))
    except RuntimeError:
        pass
    return True


async def _expire_later(bot, duel_id: str, delay: float = DUEL_ACCEPT_SECONDS) -> None:
    await asyncio.sleep(delay)
    d = _DUELS.pop(duel_id, None)
    if not d:
        return
    tag = await rc.mention(bot, d["cid"], d["b"])
    await rc.edit_or_send(bot, d["cid"], d["msg_id"], f"⌛ {tag} جواب نداد؛ دوئل لغو شد.")


def _frame_text(title: str, la: str, lb: str, hp: tuple, mx: tuple, events: list[str]) -> str:
    return (
        f"{title}\n\n"
        f"{la}\n❤️ {hp_bar(hp[0], mx[0])} {hp[0]}/{mx[0]}\n\n"
        f"{lb}\n❤️ {hp_bar(hp[1], mx[1])} {hp[1]}/{mx[1]}\n"
        + ("\n" + "\n".join(rc.esc(e) for e in events[-6:]) if events else "")
    )


async def run_duel(bot, d: dict, rng: random.Random | None = None, delay: float = FRAME_DELAY) -> dict | None:
    cid, a_uid, b_uid = d["cid"], d["a"], d["b"]
    db = sync_to_async
    _FIGHTING.update((a_uid, b_uid))
    try:
        pa, pb = await db(_get_pet_sync)(cid, a_uid), await db(_get_pet_sync)(cid, b_uid)
        if not pa or not pb:
            await rc.edit_or_send(bot, cid, d["msg_id"], "❌ یکی از پت‌ها پیدا نشد؛ دوئل لغو شد.")
            return None
        tags = await rc.mentions(bot, cid, [a_uid, b_uid])
        la = f"{SPECIES[pa['species']]['emoji']} {rc.esc(pa['name'])} ({tags.get(a_uid, 'کاربر')})"
        lb = f"{SPECIES[pb['species']]['emoji']} {rc.esc(pb['name'])} ({tags.get(b_uid, 'کاربر')})"
        res = simulate({"stats": pet_stats(pa), "species": pa["species"], "label": pa["name"]},
                       {"stats": pet_stats(pb), "species": pb["species"], "label": pb["name"]}, rng)
        mx = res["max"]
        frames = res["frames"]
        # دو قابِ میانی (نبردِ زنده) + قابِ نهایی
        picks = sorted({max(0, len(frames) // 3 - 1), max(0, (2 * len(frames)) // 3 - 1)})
        ev_per_frame = max(1, len(res["events"]) // 3)
        msg_id = d["msg_id"]
        for n, i in enumerate(picks[:2], start=1):
            turn, ha, hb = frames[i]
            msg_id = await rc.edit_or_send(bot, cid, msg_id, _frame_text(
                f"⚔️ <b>نبرد!</b> — دورِ {turn}", la, lb, (ha, hb), mx, res["events"][: ev_per_frame * n]))
            await asyncio.sleep(delay)

        now = time.time()
        pk = _pair_key(cid, a_uid, b_uid)
        rated = now - _PAIR_RATED.get(pk, 0) >= PAIR_RATED_COOLDOWN
        winner = a_uid if res["winner"] == "a" else b_uid
        loser = b_uid if winner == a_uid else a_uid
        out = await db(settle_duel_sync)(cid, a_uid, b_uid, winner, rated)
        if out.get("rated"):
            _PAIR_RATED[pk] = now
        _LAST_DUEL[(cid, a_uid)] = _LAST_DUEL[(cid, b_uid)] = now
        _, ha, hb = frames[-1]
        wp = pa if winner == a_uid else pb
        how = "🥊 ناک‌اوت!" if res["how"] == "ko" else "⏱ پایانِ وقت؛ بردِ امتیازی!"
        lines = [
            _frame_text(f"🏁 <b>پایانِ نبرد</b> — {res['turns']} دور", la, lb, (ha, hb), mx, res["events"]),
            "",
            how,
            f"🏆 برنده: {SPECIES[wp['species']]['emoji']} {tags.get(winner, 'کاربر')}",
        ]
        if out.get("rated"):
            lines.append(f"📈 رتبه: +{out['delta']} ({out['w_rating']} {rank_title(out['w_rating'])}) — "
                         f"بازنده −{out['delta']}")
            lines.append(f"✨ XP: برنده +{out['w_xp']}، بازنده +{out['l_xp']}")
        elif out:
            lines.append("ℹ️ دوئلِ دوستانه (این جفت تازه دوئلِ امتیازی داشتند یا سقفِ روزانه پر است)")
        if out.get("streak", 0) >= 3:
            lines.append(f"🔥 {out['streak']} بردِ پیاپی!")
        if out.get("w_up"):
            lines.append(f"⬆️ پتِ {tags.get(winner, 'برنده')} به سطحِ {out['w_level']} رسید!")
        if out.get("l_up"):
            lines.append(f"⬆️ پتِ {tags.get(loser, 'بازنده')} به سطحِ {out['l_level']} رسید!")
        if out:
            from bot import daily_rewards
            for who in (winner, loser):
                done = await daily_rewards.record(cid, who, "duel")
                if who == winner:
                    done += await daily_rewards.record(cid, who, "duel_win")
                if done:
                    lines += ["", f"{tags.get(who, 'کاربر')}:"] + daily_rewards.done_lines(done)
        await rc.edit_or_send(bot, cid, msg_id, "\n".join(lines))
        return {"winner": winner, **out}
    except Exception:
        logger.exception("duel failed chat=%s", cid)
        return None
    finally:
        _FIGHTING.difference_update((a_uid, b_uid))


# ─── دکمه‌ها (callback: pet:…) ───────────────────────────────────────────────

async def handle_callback(cb) -> None:
    parts = (cb.data or "").split(":")
    msg = cb.message
    if len(parts) < 3 or msg is None or msg.chat.type not in rc.GROUP_TYPES:
        await cb.answer()
        return
    action = parts[1]
    uid = int(cb.from_user.id)
    cid = int(msg.chat.id)
    bot = cb.bot

    if action in ("acc", "run"):
        d = _DUELS.get(parts[2])
        if not d:
            await cb.answer("این دوئل تمام شده یا منقضی شده.")
            return
        if uid != d["b"]:
            if uid == d["a"] and action == "run":
                _DUELS.pop(parts[2], None)
                await rc.edit(bot, d["cid"], d["msg_id"], "🚫 دعوت‌کننده دوئل را پس گرفت.")
                await cb.answer()
                return
            await cb.answer("این دعوت برای شما نیست.")
            return
        _DUELS.pop(parts[2], None)
        await cb.answer()
        if action == "run":
            tag = await rc.mention(bot, d["cid"], d["b"])
            await rc.edit(bot, d["cid"], d["msg_id"], f"🏳️ {tag} فرار کرد! 🐔")
            return
        await run_duel(bot, d)
        return

    # بقیه: pet:<action>:<owner_uid>[:...] — فقط صاحبِ دکمه
    if not parts[2].lstrip("-").isdigit() or int(parts[2]) != uid:
        await cb.answer("این دکمه مالِ شما نیست؛ خودتان «فروشگاه پت» را بزنید.")
        return
    cfg = await group_cfg(cid)
    if not cfg.get("pets_enabled"):
        await cb.answer("پت جنگی در این گروه خاموش است.", show_alert=True)
        return
    percent = int(cfg.get("pet_price_percent") or 100)

    if action == "buy" and len(parts) == 5:
        kind_code, raw = parts[3], parts[4]
        try:
            if kind_code == "sp" and raw in SPECIES:
                kind, arg = "species", raw
            elif kind_code == "it":
                slot, tier = raw.split(".")
                if slot not in ITEMS:
                    raise ValueError
                kind, arg = "item", (slot, int(tier))
            elif kind_code == "tr":
                kind, arg = "train", None
            else:
                raise ValueError
        except ValueError:
            await cb.answer()
            return
        try:
            result = await _buy(bot, cid, uid, kind, arg, percent)
        except ShopError as e:
            await cb.answer(str(e)[:190], show_alert=True)
            return
        await cb.answer("✅ انجام شد")
        pet = await sync_to_async(_get_pet_sync)(cid, uid)
        await rc.edit(bot, cid, msg.message_id, result + "\n\n" + shop_text(pet, percent),
                      shop_kb(uid, pet, percent))
        return

    if action == "shop":
        pet = await sync_to_async(_get_pet_sync)(cid, uid)
        await rc.edit(bot, cid, msg.message_id, shop_text(pet, percent), shop_kb(uid, pet, percent))
        await cb.answer()
        return

    if action == "card":
        pet = await sync_to_async(_get_pet_sync)(cid, uid)
        if not pet:
            await cb.answer("هنوز پت ندارید.")
            return
        await rc.edit(bot, cid, msg.message_id, pet_card(pet, await rc.mention(bot, cid, uid)), card_kb(uid))
        await cb.answer()
        return
    await cb.answer()
