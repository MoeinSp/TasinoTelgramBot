"""سکه‌ی فعالیت، کوئیز رندوم و لول‌آپ گروه — پورت از باتِ روبیکا (۲۰۲۶-۱۲).

۱. سکه‌ی فعالیت: هر `activity_every` پیامِ «شمرده‌شده» یک جایزه‌ی `activity_coin_amount`
   سکه. پیام فقط وقتی شمرده می‌شود که دست‌کم COUNT_COOLDOWN ثانیه از پیامِ شمرده‌شده‌ی
   قبلیِ همان نفر گذشته باشد، متنش حداقل دو حرف باشد و تکرارِ عینِ پیامِ قبلی‌اش نباشد.
   سقفِ روزانه‌ی هر نفر `activity_daily_cap`.
۲. کوئیز رندوم: ساعتی `quiz_per_day` بار (۱ تا ۴) در زمانِ تصادفی، ۱۰ صبح تا ۱۲ شبِ تهران؛
   هر کوئیز ۵ دقیقه بعد پاک می‌شود. اولین جوابِ درست `quiz_prize` سکه؛ بی‌جواب = بسته.
۳. لول: از جمعِ همه‌ی سکه‌های جایزه‌ی همین سیستم (نه موجودی که با بازی بالا/پایین می‌رود).
   رسیدن به سطحِ تازه در گروه اعلام می‌شود.

جایزه‌ها از کیف‌پولِ واقعیِ همان گروه است (type="bonus") و در گزارشِ سودِ مالک جزو جوایز
می‌آید. همه‌چیز برای هر گروه جدا و پیش‌فرض خاموش است.

مسیرِ داغ (هر پیامِ گروه) هیچ کوئری نمی‌زند: تنظیماتِ گروه‌های روشن هر REFRESH_SECONDS
یک بار در پس‌زمینه خوانده می‌شود و شمارشِ پیام‌ها در رم است.
"""
from __future__ import annotations

import asyncio
import logging
import random
import time
from datetime import datetime, timezone

from aiogram.types import InlineKeyboardMarkup
from asgiref.sync import sync_to_async

from bot import quiz_bank
from bot import rewards_common as rc
from bot.button_emoji import btn

logger = logging.getLogger(__name__)

TEHRAN = rc.TEHRAN
COUNT_COOLDOWN = 20            # ثانیه بین دو پیامِ شمرده‌شده‌ی یک نفر
MIN_TEXT_LEN = 2
REFRESH_SECONDS = 60
QUIZ_ANSWER_SECONDS = 300
QUIZ_START_HOUR, QUIZ_END_HOUR = 10, 24     # آخرین کوئیز در ساعت ۲۳
QUIZ_MAX_PER_HOUR = 4
QUIZ_LATE_LIMIT = 240          # نوبتی که بیش از ۴ دقیقه دیر شده (مثلاً ری‌استارت) نمی‌رود
QUIZ_HINT_AFTER = QUIZ_ANSWER_SECONDS // 2   # تلگرام: نصفِ وقت بی‌جواب → راهنما روی همان پیام
QUIZ_REVEAL_SECONDS = 60       # تلگرام: بعد از پایانِ وقت، جوابِ درست این‌قدر روی پیام می‌ماند
USER_STATE_TTL = 6 * 3600

LIMITS = {
    "activity_coin_amount": (1, 1000),
    "activity_every": (5, 500),
    "activity_daily_cap": (1, 100_000),
    "quiz_prize": (1, 100_000),
    "quiz_per_day": (1, QUIZ_MAX_PER_HOUR),
}

DESC = {"activity": "جایزه فعالیت گروه", "quiz": "جایزه کوئیز"}

# (حداقل سکه‌ی جایزه، لقب)
LEVELS: list[tuple[int, str]] = [
    (0, "🌱 تازه‌وارد"),
    (30, "🔥 فعال"),
    (100, "⚡ پرتلاش"),
    (250, "🎖 باتجربه"),
    (500, "🏅 حرفه‌ای"),
    (1000, "🥇 استاد"),
    (2000, "🏆 قهرمان"),
    (4000, "👑 اسطوره"),
    (8000, "💎 افسانه"),
]


def level_for(earned: int) -> int:
    lvl = 1
    for i, (need, _title) in enumerate(LEVELS):
        if int(earned or 0) >= need:
            lvl = i + 1
    return lvl


def level_title(level: int) -> str:
    level = max(1, min(int(level or 1), len(LEVELS)))
    return LEVELS[level - 1][1]


def next_level_need(level: int) -> int | None:
    return LEVELS[level][0] if level < len(LEVELS) else None


day_key = rc.day_key
normalize_answer = rc.normalize


# ─── وضعیت در رم ─────────────────────────────────────────────────────────────
_ENABLED: dict = {"ts": 0.0, "activity": {}, "quiz": {}}
_refresh_task: asyncio.Task | None = None
_USER: dict[tuple[int, int], list] = {}        # (گروه، کاربر) → [آخرین زمانِ شمرده‌شده، شمار، هشِ متن]
_ACTIVE_QUIZ: dict[int, dict] = {}             # گروه → {id, answers, answer, prize, expires}
_CLAIMING: set[int] = set()
_UNDELETED = [True]     # اول کار (بعد از ری‌استارت) یک بار دنبالِ کوئیزهای پاک‌نشده بگرد


def _group_cfg(row: dict) -> dict:
    return {
        "amount": int(row.get("activity_coin_amount") or 1),
        "every": max(1, int(row.get("activity_every") or 20)),
        "cap": int(row.get("activity_daily_cap") or 0),
        "quiz_prize": int(row.get("quiz_prize") or 0),
        "quiz_per_day": max(1, int(row.get("quiz_per_day") or 1)),
    }


_CFG_FIELDS = ("telegram_chat_id", "activity_coins_enabled", "quiz_enabled", "activity_coin_amount",
               "activity_every", "activity_daily_cap", "quiz_prize", "quiz_per_day")


def _load_enabled_sync() -> tuple[dict, dict, list]:
    from django.db.models import Q
    from django.utils import timezone as djtz
    from account.models import QuizRound, TelegramGroup

    activity, quiz = {}, {}
    for row in TelegramGroup.objects.filter(
        Q(activity_coins_enabled=True) | Q(quiz_enabled=True)
    ).values(*_CFG_FIELDS):
        cid = int(row["telegram_chat_id"])
        cfg = _group_cfg(row)
        if row["activity_coins_enabled"]:
            activity[cid] = cfg
        if row["quiz_enabled"]:
            quiz[cid] = cfg
    open_rounds = list(
        QuizRound.objects.filter(status="open", expires_at__gt=djtz.now())
        .values("id", "telegram_chat_id", "answers", "prize", "expires_at", "message_id", "question")
    )
    return activity, quiz, open_rounds


def _quiz_entry(rid: int, answers: str, prize: int, expires_ts: float,
                mid=None, question: str = "") -> dict:
    accepted = [a for a in (answers or "").split("|") if a.strip()]
    try:
        mid = int(mid) if mid else None
    except (TypeError, ValueError):
        mid = None
    return {
        "id": int(rid),
        "answers": {normalize_answer(a) for a in accepted},
        "answer": accepted[0] if accepted else "",
        "prize": int(prize or 0),
        "expires": float(expires_ts),
        "mid": mid,                 # پیامِ کوئیز (برای ادیتِ برنده/راهنما/جواب)
        "question": question or "",
        "hinted": False,
    }


async def refresh(force: bool = False) -> None:
    if not force and time.time() - _ENABLED["ts"] < REFRESH_SECONDS:
        return
    _ENABLED["ts"] = time.time()
    try:
        activity, quiz, open_rounds = await sync_to_async(_load_enabled_sync)()
    except Exception as exc:
        logger.warning("activity refresh failed: %s", exc)
        return
    _ENABLED["activity"], _ENABLED["quiz"] = activity, quiz
    for r in open_rounds:
        cid = int(r["telegram_chat_id"])
        if cid not in _ACTIVE_QUIZ:
            _ACTIVE_QUIZ[cid] = _quiz_entry(r["id"], r["answers"], r["prize"], r["expires_at"].timestamp(),
                                            r.get("message_id"), r.get("question") or "")
    cutoff = time.time() - USER_STATE_TTL
    for key in [k for k, st in _USER.items() if st[0] < cutoff]:
        _USER.pop(key, None)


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


# ─── پرداخت ─────────────────────────────────────────────────────────────────

def credit_sync(chat_id: int, user_id: int, amount: int, *, kind: str, cap: int = 0) -> dict | None:
    """جایزه به کیف‌پول + پروفایلِ لول، در یک تراکنش. خروجی None یعنی چیزی پرداخت نشد."""
    from django.db import IntegrityError, transaction
    from account.models import ActivityProfile

    cid, uid = int(chat_id), int(user_id)
    amount = int(amount or 0)
    if amount <= 0:
        return None
    today = day_key()
    for _attempt in range(2):
        try:
            with transaction.atomic():
                prof, _ = ActivityProfile.objects.select_for_update().get_or_create(
                    telegram_chat_id=cid, telegram_user_id=uid)
                if prof.day_key != today:
                    prof.day_key, prof.day_activity = today, 0
                if kind == "activity":
                    room = int(cap) - int(prof.day_activity) if cap else amount
                    if room <= 0:
                        prof.save(update_fields=["day_key", "day_activity", "updated_at"])
                        return None
                    amount = min(amount, room)
                    prof.day_activity += amount
                else:
                    prof.quiz_wins += 1
                balance = rc.pay_locked(cid, uid, amount, DESC.get(kind, DESC["activity"]))
                old = int(prof.level or 1)
                prof.earned_total = int(prof.earned_total or 0) + amount
                prof.level = max(old, level_for(prof.earned_total))
                prof.save()
                return {"paid": amount, "level": prof.level, "level_up": prof.level > old,
                        "earned": prof.earned_total, "balance": balance}
        except IntegrityError:
            continue                       # ساختِ هم‌زمانِ پروفایل؛ یک بار دیگر
    return None


def level_up_text(tag: str, level: int) -> str:
    nxt = next_level_need(level)
    return (
        f"🎉 تبریک {tag}!\n"
        f"به سطح {level} رسیدی؛ لقبِ جدیدت: «{level_title(level)}»\n"
        + (f"⏭ سطحِ بعد با {rc.fmt(nxt)} سکه‌ی جایزه." if nxt else "🏁 به بالاترین سطح رسیدی!")
    )


async def _reward_activity(bot, cid: int, uid: int, cfg: dict) -> None:
    try:
        res = await sync_to_async(credit_sync)(cid, uid, cfg["amount"], kind="activity", cap=cfg["cap"])
        if res and res["level_up"]:
            await rc.send(bot, cid, level_up_text(await rc.mention(bot, cid, uid), res["level"]))
    except Exception:
        logger.exception("activity reward failed chat=%s user=%s", cid, uid)


# ─── مسیرِ داغ: هر پیامِ گروه ──────────────────────────────────────────────────

def on_group_message(bot, chat_id: int, sender_id: int, text: str,
                     message_id: int | None = None, now: float | None = None) -> None:
    """هیچ await و هیچ کوئری؛ فقط وقتی جایزه/جوابِ کوئیز در کار است تسک می‌سازد."""
    _maybe_refresh()
    try:
        cid, uid = int(chat_id), int(sender_id)
    except (TypeError, ValueError):
        return
    now = time.time() if now is None else now
    t = (text or "").strip()

    q = _ACTIVE_QUIZ.get(cid)
    if q and t and q["expires"] > now and cid not in _CLAIMING and normalize_answer(t) in q["answers"]:
        _CLAIMING.add(cid)
        _spawn(_claim_quiz(bot, cid, uid, message_id, q))
        return

    cfg = _ENABLED["activity"].get(cid)
    if not cfg or len(t) < MIN_TEXT_LEN:
        return
    h = hash(t)
    st = _USER.get((cid, uid))
    if st is None:
        st = _USER[(cid, uid)] = [0.0, 0, None]
    if h == st[2] or now - st[0] < COUNT_COOLDOWN:
        return
    st[0], st[2] = now, h
    st[1] += 1
    if st[1] >= cfg["every"]:
        st[1] = 0
        _spawn(_reward_activity(bot, cid, uid, cfg))


# ─── کوئیز ──────────────────────────────────────────────────────────────────

def quiz_slots(chat_id: int, day: str, per_hour: int) -> list[tuple[int, float]]:
    """نوبت‌های امروزِ این گروه: [(شماره‌ی نوبت، زمان epoch)]. هر ساعت به per_hour تکه تقسیم
    می‌شود و در هر تکه یک زمانِ تصادفی (ثابت برای همان روز) هست؛ فاصله طوری است که کوئیزِ
    قبلی (۵ دقیقه) همیشه پیش از بعدی تمام شود. شماره‌ی نوبت = ساعت×۱۰ + تکه."""
    d = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=TEHRAN)
    per = max(1, min(QUIZ_MAX_PER_HOUR, int(per_hour or 1)))
    seg = 3600 // per
    rng = random.Random(f"quiz:{chat_id}:{day}")
    out = []
    for hour in range(QUIZ_START_HOUR, QUIZ_END_HOUR):
        base = d.replace(hour=hour).timestamp()
        for k in range(per):
            lo, hi = k * seg + 60, (k + 1) * seg - QUIZ_ANSWER_SECONDS - 60
            out.append((hour * 10 + k, base + rng.uniform(lo, max(lo, hi))))
    return out


def _create_round_sync(cid: int, day: str, slot: int, question: str, answers: list[str],
                       prize: int, expires_ts: float) -> int | None:
    from django.db import IntegrityError
    from account.models import QuizRound
    try:
        r = QuizRound.objects.create(
            telegram_chat_id=cid, day_key=day, slot=slot, question=question[:400],
            answers="|".join(answers)[:400], prize=int(prize),
            expires_at=datetime.fromtimestamp(expires_ts, timezone.utc),
        )
        return r.id
    except IntegrityError:
        return None


def _existing_slots_sync(day: str, chat_ids: list[int]) -> set:
    from account.models import QuizRound
    return set(QuizRound.objects.filter(day_key=day, telegram_chat_id__in=chat_ids)
               .values_list("telegram_chat_id", "slot"))


def _set_round_message_sync(rid: int, message_id) -> None:
    from account.models import QuizRound
    QuizRound.objects.filter(pk=rid).update(message_id=str(message_id)[:64])


def _due_deletions_sync(now_ts: float, limit: int = 50) -> tuple[list, bool]:
    """کوئیزهایی که وقتشان تمام شده و پیامشان هنوز پاک نشده. خروجی (ردیف‌ها، باز هم مانده؟)."""
    from account.models import QuizRound
    now_dt = datetime.fromtimestamp(now_ts - QUIZ_REVEAL_SECONDS, timezone.utc)
    rows = list(QuizRound.objects.filter(message_id__gt="", expires_at__lte=now_dt)
                .values_list("id", "telegram_chat_id", "message_id")[:limit])
    if rows:
        QuizRound.objects.filter(id__in=[r[0] for r in rows]).update(message_id="")
    return rows, QuizRound.objects.filter(message_id__gt="").exists()


def _expire_sync(rid: int) -> bool:
    from account.models import QuizRound
    return QuizRound.objects.filter(pk=rid, status="open").update(status="expired") == 1


def _claim_and_pay_sync(rid: int, cid: int, uid: int, prize: int) -> dict | None:
    from django.db import transaction
    from account.models import QuizRound
    with transaction.atomic():
        if QuizRound.objects.filter(pk=rid, status="open").update(status="won", winner_id=uid) != 1:
            return None
        return credit_sync(cid, uid, prize, kind="quiz") or {"paid": 0, "level_up": False, "level": 1}


def quiz_text(question: str, prize: int, hint: str = "") -> str:
    text = (
        "🧠 <b>کوئیز!</b>\n"
        f"اولین کسی که جوابِ درست بده <b>{rc.fmt(prize)} سکه</b> جایزه می‌گیره 🎁\n\n"
        f"❓ {rc.esc(question)}\n\n"
    )
    if hint:
        text += f"💡 راهنما: {hint}\n"
        text += "⏳ وقت رو به پایانه؛ جواب رو در گروه بنویسید."
    else:
        text += f"⏳ {QUIZ_ANSWER_SECONDS // 60} دقیقه وقت دارید؛ فقط جواب رو در گروه بنویسید."
    return text


def quiz_hint(answer: str) -> str:
    """راهنمای کوتاه: عدد → تعدادِ رقم؛ کلمه → حرفِ اول + تعدادِ حروف (بی‌فاصله)."""
    a = (answer or "").strip()
    if not a:
        return ""
    digits = a.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")).lstrip("-")
    if digits.isdigit():
        return f"جواب یک عددِ {len(digits)} رقمی است"
    letters = len(a.replace(" ", "").replace("\u200c", ""))
    return f"با «{rc.esc(a[0])}» شروع می‌شه · {letters} حرف"


def quiz_solved_text(question: str, answer: str, winner_tag: str, seconds: int, prize: int) -> str:
    return (
        "✅ <b>کوئیز حل شد!</b>\n\n"
        f"❓ {rc.esc(question)}\n"
        f"✔️ جواب: «{rc.esc(answer)}»\n"
        f"🏆 برنده: {winner_tag} · در {max(1, int(seconds))} ثانیه\n"
        f"🎁 جایزه: {rc.fmt(prize)} سکه"
    )


def quiz_expired_text(question: str, answer: str) -> str:
    return (
        "⌛ <b>وقتِ کوئیز تمام شد</b> — کسی جواب نداد.\n\n"
        f"❓ {rc.esc(question)}\n"
        f"✔️ جوابِ درست: «{rc.esc(answer)}»"
    )


async def send_quiz(bot, cid: int, day: str, slot: int, prize: int) -> bool:
    question, answers = quiz_bank.pick()
    expires = time.time() + QUIZ_ANSWER_SECONDS
    rid = await sync_to_async(_create_round_sync)(cid, day, slot, question, answers, prize, expires)
    if not rid:
        return False
    _ACTIVE_QUIZ[cid] = _quiz_entry(rid, "|".join(answers), prize, expires, None, question)
    msg = await rc.send(bot, cid, quiz_text(question, prize))
    mid = getattr(msg, "message_id", None)
    if mid:
        if _ACTIVE_QUIZ.get(cid, {}).get("id") == rid:
            _ACTIVE_QUIZ[cid]["mid"] = int(mid)
        await sync_to_async(_set_round_message_sync)(rid, mid)
        _UNDELETED[0] = True
    return True


async def _claim_quiz(bot, cid: int, uid: int, message_id, q: dict) -> None:
    try:
        res = await sync_to_async(_claim_and_pay_sync)(q["id"], cid, uid, q["prize"])
        if res is None:
            return
        if _ACTIVE_QUIZ.get(cid, {}).get("id") == q["id"]:
            _ACTIVE_QUIZ.pop(cid, None)
        tag = await rc.mention(bot, cid, uid)
        if q.get("mid") and q.get("question"):
            took = time.time() - (q["expires"] - QUIZ_ANSWER_SECONDS)
            await rc.edit(bot, cid, q["mid"],
                          quiz_solved_text(q["question"], q["answer"], tag, took, res.get("paid", 0)))
        text = (
            f"✅ آفرین {tag}! جوابِ درست: «{rc.esc(q['answer'])}»\n"
            f"🎁 {rc.fmt(res.get('paid', 0))} سکه به موجودی‌ات اضافه شد."
        )
        if res.get("level_up"):
            text += "\n\n" + level_up_text(tag, res["level"])
        from bot import daily_rewards
        done = await daily_rewards.record(cid, uid, "quiz")
        if done:
            text += "\n\n" + "\n".join(daily_rewards.done_lines(done))
        await rc.send(bot, cid, text, reply_to=message_id)
    except Exception:
        logger.exception("quiz claim failed chat=%s user=%s", cid, uid)
    finally:
        _CLAIMING.discard(cid)


async def _delete_finished_quizzes(bot, now: float) -> int:
    """پیامِ کوئیزهایی که ۵ دقیقه‌شان تمام شده (جواب داده‌شده یا نه) پاک شود."""
    if not _UNDELETED[0]:
        return 0
    try:
        rows, more = await sync_to_async(_due_deletions_sync)(now)
    except Exception:
        logger.exception("quiz deletion query failed")
        return 0
    _UNDELETED[0] = more
    for _rid, cid, mid in rows:
        try:
            await bot.delete_message(int(cid), int(mid))
        except Exception as exc:
            logger.info("quiz message delete failed chat=%s: %s", cid, exc)
    return len(rows)


async def quiz_tick(bot, now: float | None = None) -> int:
    """هر دقیقه (APScheduler): بستنِ کوئیزهای بی‌جواب و فرستادنِ نوبت‌های رسیده. خروجی: تعدادِ ارسال."""
    await refresh()
    now = time.time() if now is None else now
    for cid, q in list(_ACTIVE_QUIZ.items()):
        if q["expires"] <= now and cid not in _CLAIMING:
            _ACTIVE_QUIZ.pop(cid, None)
            try:
                expired = await sync_to_async(_expire_sync)(q["id"])
                # پیامِ تازه نمی‌رود؛ همان کوئیز جواب را نشان می‌دهد و QUIZ_REVEAL_SECONDS بعد پاک می‌شود
                if expired and q.get("mid") and q.get("question"):
                    await rc.edit(bot, cid, q["mid"], quiz_expired_text(q["question"], q["answer"]))
            except Exception:
                logger.exception("quiz expire failed chat=%s", cid)
        elif (not q.get("hinted") and q.get("mid") and q.get("question") and cid not in _CLAIMING
              and now >= q["expires"] - QUIZ_ANSWER_SECONDS + QUIZ_HINT_AFTER):
            q["hinted"] = True
            hint = quiz_hint(q["answer"])
            if hint:
                await rc.edit(bot, cid, q["mid"], quiz_text(q["question"], q["prize"], hint))
    await _delete_finished_quizzes(bot, now)

    groups = _ENABLED["quiz"]
    if not groups:
        return 0
    tnow = datetime.fromtimestamp(now, TEHRAN)
    day = day_key(tnow)
    from bot import cache as bot_cache
    due = []
    for cid, cfg in groups.items():
        if cid in _ACTIVE_QUIZ or cid in bot_cache.OFF_GROUP:
            continue
        slot = None
        for i, ts in quiz_slots(cid, day, cfg["quiz_per_day"]):
            if ts <= now < ts + QUIZ_LATE_LIMIT:
                slot = i
        if slot is not None:
            due.append((cid, slot, cfg))
    if not due:
        return 0
    sent_before = await sync_to_async(_existing_slots_sync)(day, [c for c, _, _ in due])
    sent = 0
    for cid, slot, cfg in due:
        if (cid, slot) in sent_before or rc.group_has_live_game(cid):
            continue                               # وسطِ مسابقه نه؛ دقیقه‌ی بعد دوباره (تا ۴ دقیقه)
        try:
            if await send_quiz(bot, cid, day, slot, cfg["quiz_prize"]):
                sent += 1
                await asyncio.sleep(0.2)
        except Exception:
            logger.exception("quiz send failed chat=%s", cid)
    return sent


# ─── دستورها ─────────────────────────────────────────────────────────────────
_PREFIXES = ("سکه فعالیت", "کوئیز", "لول", "سطح من", "برترین لول", "جدول لول")
_ONOFF_ACTIONS = {"وضعیت", "روشن", "فعال", "خاموش", "غیرفعال"}
_ACTIVITY_ACTIONS = _ONOFF_ACTIONS | {"مقدار", "هر", "سقف"}
_QUIZ_ACTIONS = _ONOFF_ACTIONS | {"جایزه", "تعداد", "بفرست"}
_LEVEL_ME = ("لول", "لول من", "سطح من")
_LEVEL_TOP = ("برترین لول", "جدول لول", "لول برترین", "لول جدول")

# کلیدِ کلی: همه‌ی قابلیت‌های جایزه/سرگرمیِ گروه با یک دستور (فقط مالک)
MASTER_FIELDS = ("activity_coins_enabled", "quiz_enabled", "pets_enabled", "daily_reward_enabled", "quests_enabled")
MASTER_TITLES = {
    "activity_coins_enabled": "💬 سکه فعالیت",
    "quiz_enabled": "🧠 کوئیز رندوم",
    "pets_enabled": "🐾 پت جنگی و دوئل",
    "daily_reward_enabled": "🎁 جایزه روزانه",
    "quests_enabled": "🎯 ماموریت روزانه",
}
_MASTER_CMDS = {
    "سیستم جوایز روشن": True, "سیستم جوایز فعال": True,
    "سیستم جوایز خاموش": False, "سیستم جوایز غیرفعال": False,
    "سیستم جوایز": None, "سیستم جوایز وضعیت": None,
}


def is_command(text: str) -> bool:
    # مسیرِ داغ: پیام‌های عادی بدونِ regex رد می‌شوند
    if not isinstance(text, str) or len(text) > 60 or text.lstrip()[:1] not in "سکلبجك":
        return False
    t = normalize_answer(text)
    if not t:
        return False
    if t in _MASTER_CMDS or t in _LEVEL_ME or t in _LEVEL_TOP:
        return True
    return t.startswith(("سکه فعالیت", "کوئیز"))


def _settings_sync(cid: int) -> dict:
    return rc.group_values_sync(cid, *_CFG_FIELDS, *MASTER_FIELDS[2:])


def _update_group_sync(cid: int, **fields) -> dict:
    rc.group_update_sync(cid, **fields)
    return _settings_sync(cid)


def _master_sync(cid: int, on: bool | None) -> dict:
    if on is not None:
        rc.group_update_sync(cid, **{f: on for f in MASTER_FIELDS})
    return _settings_sync(cid)


def master_status_text(row: dict, changed: bool | None = None) -> str:
    head = {True: "✅ همه‌ی سیستمِ جوایز روشن شد!", False: "⛔️ همه‌ی سیستمِ جوایز خاموش شد.",
            None: "🎛 <b>سیستم جوایز گروه</b>"}[changed]
    lines = [head, ""]
    lines += [f"{'✅' if row.get(f) else '⛔️'} {title}" for f, title in MASTER_TITLES.items()]
    if changed is not False:
        lines += [
            "",
            "👥 دستورهای اعضا: «لول من»، «جایزه روزانه»، «ماموریت»، «فروشگاه پت»، ریپلای + «دوئل»",
            "⚙️ تنظیمِ جزئی: «سکه فعالیت مقدار 1»، «کوئیز جایزه 5»، «جایزه روزانه مقدار 10»، "
            "«ماموریت جایزه 3»، «قیمت پت 100»",
        ]
    lines += ["", "روشن/خاموشِ همه: «سیستم جوایز روشن» / «سیستم جوایز خاموش»"]
    return "\n".join(lines)


def _profile_sync(cid: int, uid: int) -> dict:
    from account.models import ActivityProfile
    p = ActivityProfile.objects.filter(telegram_chat_id=cid, telegram_user_id=uid).values(
        "earned_total", "level", "day_key", "day_activity", "quiz_wins").first()
    return p or {"earned_total": 0, "level": 1, "day_key": "", "day_activity": 0, "quiz_wins": 0}


TOP_PAGE_SIZE = 10
TOP_MAX_PAGES = 10


def _top_sync(cid: int, n: int = TOP_PAGE_SIZE, offset: int = 0) -> list:
    from account.models import ActivityProfile
    return list(ActivityProfile.objects.filter(telegram_chat_id=cid, earned_total__gt=0)
                .order_by("-earned_total", "id")
                .values("telegram_user_id", "earned_total", "level")[offset:offset + n])


def _rank_sync(cid: int, uid: int) -> tuple[int, int]:
    """(رتبه‌ی کاربر یا 0، تعدادِ کلِ صاحبانِ سکه‌ی جایزه در گروه)."""
    from django.db.models import Q
    from account.models import ActivityProfile
    qs = ActivityProfile.objects.filter(telegram_chat_id=cid, earned_total__gt=0)
    total = qs.count()
    me = qs.filter(telegram_user_id=uid).values("id", "earned_total").first()
    if not me:
        return 0, total
    ahead = qs.filter(Q(earned_total__gt=me["earned_total"])
                      | Q(earned_total=me["earned_total"], id__lt=me["id"])).count()
    return ahead + 1, total


def level_me_kb(uid: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [btn("برترین‌ها", "rw_lvl_top", callback_data=f"lv:{uid}:top:0")],
    ])


def level_top_kb(uid: int, page: int, has_next: bool) -> InlineKeyboardMarkup:
    nav = []
    if page > 0:
        nav.append(btn("قبلی", "rw_prev", callback_data=f"lv:{uid}:top:{page - 1}"))
    if has_next:
        nav.append(btn("بعدی", "rw_next", callback_data=f"lv:{uid}:top:{page + 1}"))
    rows = [nav] if nav else []
    rows.append([btn("لول من", "rw_lvl_me", callback_data=f"lv:{uid}:me:0")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def level_card_text(bot, cid: int, target: int, viewer: int) -> str:
    db = sync_to_async
    p = await db(_profile_sync)(cid, target)
    rank, total = await db(_rank_sync)(cid, target)
    lvl, earned = int(p["level"] or 1), int(p["earned_total"] or 0)
    nxt = next_level_need(lvl)
    today = int(p["day_activity"] or 0) if p.get("day_key") == day_key() else 0
    lines = []
    if target != viewer:
        lines.append(f"👤 {await rc.mention(bot, cid, target)}")
    lines += [
        f"🏷 سطح {lvl}: «{level_title(lvl)}»",
        f"💰 کلِ سکه‌ی جایزه: {rc.fmt(earned)}",
    ]
    if nxt:
        lines.append(f"{rc.progress_bar(earned, LEVELS[lvl - 1][0], nxt)} تا سطحِ بعد: "
                     f"{rc.fmt(max(0, nxt - earned))} سکه")
    else:
        lines.append("🌟 بالاترین سطح!")
    if rank:
        lines.append(f"📍 رتبه در گروه: {rank} از {total}")
    lines += [f"💬 سکه فعالیتِ امروز: {rc.fmt(today)}", f"🧠 کوئیزهای برده: {int(p['quiz_wins'] or 0)}"]
    return "\n".join(lines)


async def level_top_payload(bot, cid: int, viewer: int, page: int) -> tuple[str, InlineKeyboardMarkup]:
    db = sync_to_async
    page = max(0, min(int(page), TOP_MAX_PAGES - 1))
    rows = await db(_top_sync)(cid, TOP_PAGE_SIZE + 1, page * TOP_PAGE_SIZE)
    has_next = len(rows) > TOP_PAGE_SIZE and page + 1 < TOP_MAX_PAGES
    rows = rows[:TOP_PAGE_SIZE]
    if not rows:
        return "هنوز کسی سکه‌ی جایزه نگرفته است.", level_top_kb(viewer, 0, False)
    tags = await rc.mentions(bot, cid, [r["telegram_user_id"] for r in rows])
    medals = ["🥇", "🥈", "🥉"]
    lines = []
    for i, r in enumerate(rows):
        pos = page * TOP_PAGE_SIZE + i
        mark = medals[pos] if pos < 3 else f"{pos + 1}."
        lines.append(f"{mark} {tags.get(int(r['telegram_user_id']), 'کاربر')} — "
                     f"سطح {r['level']} ({rc.fmt(r['earned_total'])} سکه)")
    head = "🏆 <b>برترین‌های لولِ این گروه</b>"
    if page:
        head += f" · صفحه {page + 1}"
    rank, total = await db(_rank_sync)(cid, viewer)
    foot = f"\n\n📍 رتبه‌ی شما: {rank} از {total}" if rank else ""
    return head + "\n\n" + "\n".join(lines) + foot, level_top_kb(viewer, page, has_next)


async def handle_callback(cb) -> None:
    """lv:<uid>:<me|top>:<page> — فقط کسی که دستور را زده؛ همان پیام ادیت می‌شود."""
    parts = (cb.data or "").split(":")
    msg = cb.message
    if len(parts) != 4 or msg is None or not parts[1].isdigit() or not parts[3].isdigit():
        await cb.answer()
        return
    owner, action, page = int(parts[1]), parts[2], int(parts[3])
    uid = int(cb.from_user.id)
    if uid != owner:
        await cb.answer("این دکمه مالِ شما نیست؛ خودتان «لول من» را بنویسید.")
        return
    cid = int(msg.chat.id)
    row = await sync_to_async(_settings_sync)(cid)
    if not (row.get("activity_coins_enabled") or row.get("quiz_enabled")):
        await cb.answer("⛔️ سیستم لول در این گروه خاموش است.", show_alert=True)
        return
    bot = cb.bot
    if action == "me":
        await rc.edit(bot, cid, msg.message_id, await level_card_text(bot, cid, uid, uid), level_me_kb(uid))
    elif action == "top":
        text, kb = await level_top_payload(bot, cid, uid, page)
        await rc.edit(bot, cid, msg.message_id, text, kb)
    await cb.answer()


def _apply_memo(cid: int, row: dict) -> None:
    """تغییرِ تنظیمات بی‌معطلی در همین پروسه اثر کند (بقیه با refresh دقیقه‌ای)."""
    if not row:
        return
    cfg = _group_cfg(row)
    for key, flag in (("activity", "activity_coins_enabled"), ("quiz", "quiz_enabled")):
        if row.get(flag):
            _ENABLED[key][cid] = cfg
        else:
            _ENABLED[key].pop(cid, None)


def activity_status_text(row: dict) -> str:
    return (
        "💬 <b>سکه فعالیت</b>\n"
        f"وضعیت: {rc.onoff(row.get('activity_coins_enabled'))}\n"
        f"🎁 هر {row.get('activity_every')} پیام = {row.get('activity_coin_amount')} سکه\n"
        f"⏱ پیام‌ها با فاصله‌ی حداقل {COUNT_COOLDOWN} ثانیه شمرده می‌شوند (ضدِ اسپم)\n"
        f"📈 سقفِ روزانه‌ی هر نفر: {row.get('activity_daily_cap')} سکه\n\n"
        "دستورهای مالک:\n"
        "<code>سکه فعالیت روشن</code> / <code>سکه فعالیت خاموش</code>\n"
        "<code>سکه فعالیت مقدار 2</code>\n"
        "<code>سکه فعالیت هر 20</code>\n"
        "<code>سکه فعالیت سقف 10</code>"
    )


def quiz_status_text(row: dict) -> str:
    return (
        "🧠 <b>کوئیز رندوم</b>\n"
        f"وضعیت: {rc.onoff(row.get('quiz_enabled'))}\n"
        f"🎁 جایزه‌ی هر کوئیز: {row.get('quiz_prize')} سکه\n"
        f"🕰 ساعتی {row.get('quiz_per_day')} بار در زمانِ تصادفی ({QUIZ_START_HOUR} صبح تا 12 شب)\n"
        f"🗑 هر کوئیز {QUIZ_ANSWER_SECONDS // 60} دقیقه بعد پاک می‌شود\n\n"
        "دستورهای مالک:\n"
        "<code>کوئیز روشن</code> / <code>کوئیز خاموش</code>\n"
        "<code>کوئیز جایزه 5</code>\n"
        f"<code>کوئیز تعداد 4</code> (در ساعت، 1 تا {QUIZ_MAX_PER_HOUR})"
    )


async def handle(message) -> bool:
    """دستورهای گروه؛ False یعنی «مالِ من نیست» (هندلرهای بعدی امتحان شوند)."""
    text = message.text or ""
    if not is_command(text):
        return False
    bot = message.bot
    cid, uid = int(message.chat.id), int(message.from_user.id)
    t = normalize_answer(text)
    db = sync_to_async

    async def reply(msg):
        await rc.reply(message, msg)
        return True

    if t in _MASTER_CMDS:
        if not await rc.is_owner(cid, uid):
            return False                       # فقط مالک؛ بقیه بی‌جواب
        on = _MASTER_CMDS[t]
        row = await db(_master_sync)(cid, on)
        if on is not None:
            _apply_memo(cid, row)
            try:
                from bot import battle_pets, daily_rewards
                battle_pets.forget_cfg(cid)
                await daily_rewards.refresh(force=True)
            except Exception:
                logger.exception("master switch cache refresh failed chat=%s", cid)
        # تلگرام: همان پیام پنلِ دکمه‌ای است (روشن/خاموش و عددها با یک ضربه، درجا ادیت)
        try:
            from bot import rewards_panel
            ptext, kb = await rewards_panel.render(cid)
            head = {True: "✅ همه‌ی سیستمِ جوایز روشن شد!\n\n",
                    False: "⛔️ همه‌ی سیستمِ جوایز خاموش شد.\n\n", None: ""}[on]
            await rc.reply(message, head + ptext, kb)
            return True
        except Exception:
            logger.exception("rewards panel render failed chat=%s", cid)
        return await reply(master_status_text(row, on))

    if t in _LEVEL_ME or t in _LEVEL_TOP:
        row = await db(_settings_sync)(cid)
        if not (row.get("activity_coins_enabled") or row.get("quiz_enabled")):
            return False                       # گروهی که روشن نکرده: برای اعضا بی‌جواب

    if t in _LEVEL_ME:
        target = rc.reply_target(message) or uid
        await rc.reply(message, await level_card_text(bot, cid, target, uid), level_me_kb(uid))
        return True

    if t in _LEVEL_TOP:
        text, kb = await level_top_payload(bot, cid, uid, 0)
        await rc.reply(message, text, kb)
        return True

    # ── تنظیمات (سکه فعالیت / کوئیز) ──
    is_activity = t.startswith("سکه فعالیت")
    rest = t[len("سکه فعالیت"):].strip() if is_activity else t[len("کوئیز"):].strip()
    if not is_activity and t[len("کوئیز"):len("کوئیز") + 1] not in ("", " "):
        return False                       # «کوئیزها …» گفتگوست، نه دستور
    first = rest.split()[0] if rest else ""
    known = _ACTIVITY_ACTIONS if is_activity else _QUIZ_ACTIONS
    if first and first not in known:
        return False
    row = await db(_settings_sync)(cid)
    feature_on = bool(row.get("activity_coins_enabled" if is_activity else "quiz_enabled"))
    owner = await rc.is_owner(cid, uid)
    if not feature_on and not owner:
        return False                       # خاموش: عضوِ عادی هیچ جوابی نمی‌گیرد
    if rest in ("", "وضعیت"):
        return await reply(activity_status_text(row) if is_activity else quiz_status_text(row))

    if not owner:
        return await reply("⛔️ تنظیمِ این بخش فقط با مالکِ گروه است.")

    parts = rest.split()
    action = parts[0]
    if action in ("روشن", "فعال", "خاموش", "غیرفعال"):
        on = action in ("روشن", "فعال")
        row = await db(_update_group_sync)(cid, **{("activity_coins_enabled" if is_activity else "quiz_enabled"): on})
        _apply_memo(cid, row)
        return await reply(activity_status_text(row) if is_activity else quiz_status_text(row))

    if not is_activity and action == "بفرست":
        # کوئیز فقط خودکار و تصادفی است (خواسته‌ی مالک در روبیکا)؛ دستی فرستاده نمی‌شود
        return await reply(
            f"🎲 کوئیزها خودکار و تصادفی‌اند: ساعتی {row.get('quiz_per_day')} بار بین "
            f"{QUIZ_START_HOUR} صبح تا 12 شب.\n"
            + ("" if feature_on else "⛔️ الان خاموش است؛ روشن کردن: «کوئیز روشن»")
        )

    field = {
        ("activity", "مقدار"): "activity_coin_amount",
        ("activity", "هر"): "activity_every",
        ("activity", "سقف"): "activity_daily_cap",
        ("quiz", "جایزه"): "quiz_prize",
        ("quiz", "تعداد"): "quiz_per_day",
    }.get(("activity" if is_activity else "quiz", action))
    if field and len(parts) == 2 and parts[1].isdigit():
        lo, hi = LIMITS[field]
        val = int(parts[1])
        if not lo <= val <= hi:
            return await reply(f"❌ عدد باید بین {lo} و {hi} باشد.")
        row = await db(_update_group_sync)(cid, **{field: val})
        _apply_memo(cid, row)
        return await reply(activity_status_text(row) if is_activity else quiz_status_text(row))

    return await reply(activity_status_text(row) if is_activity else quiz_status_text(row))
