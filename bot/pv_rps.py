"""
سنگ کاغذ قیچی پیوی — منطق خالص بازی (بدون شبکه و دیتابیس). پورتِ بدون تغییر از روبیکا.

مراحل کل مسابقه:
  ۱. دعوت / قبول / کسر ورودی / «تعیین» → دقیقاً مسیر تاس پیوی (bot/pv_dice.py)
  ۲. برنده‌ی تعیین تعداد راند را انتخاب می‌کند (حداکثر MAX_ROUNDS)
  ۳. راندبه‌راند (بدون نوبت): هر دو هم‌زمان انتخاب می‌کنند و انتخاب‌ها تا
     کامل شدن راند مخفی می‌ماند.
  ۴. راند مساوی (هر دو یک چیز) → «راند اضافه»؛ در شمارش راند نمی‌آید.
  ۵. هر کس بیشتر راند ببرد برنده است. به محض اینکه برنده قطعی شود (حریف دیگر
     نمی‌تواند برسد) مسابقه تمام می‌شود. اگر بعد از همه‌ی راندها امتیاز برابر
     بود: «تساوی روشن» (پیش‌فرض) → مساوی؛ «تساوی خاموش» → راند اضافه.
  ۶. حداکثر MAX_EXTRA_ROUNDS (۵) راند اضافه؛ بعد جلوتر برنده و برابر = مساوی
     (دو نفر ممکن است عمداً با هم مساوی بزنند).

مهلت هر حرکت MOVE_TTL ثانیه است و وقتی کمتر از WARN_AT ثانیه بماند هشدار
باخت داده می‌شود؛ خود تایمر و باخت در pv_dice (watchdog) انجام می‌شود.
"""

from __future__ import annotations

ROCK, PAPER, SCISSORS = "r", "p", "s"

CHOICES = {
    ROCK: ("🪨", "سنگ"),
    PAPER: ("📄", "کاغذ"),
    SCISSORS: ("✂️", "قیچی"),
}
# چه چیزی چه چیزی را می‌برد
BEATS = {ROCK: SCISSORS, SCISSORS: PAPER, PAPER: ROCK}

MAX_ROUNDS = 5
# حداکثر راند اضافه (دست‌های مساوی + راندهای بعد از تعداد انتخاب‌شده). بعدش
# جلوتر برنده و امتیاز برابر = مساوی. دو نفر ممکن است با هم هماهنگ کنند و
# عمداً مساوی بزنند؛ پس بی‌انتها نیست (تصمیم مالک ۲۰۲۶-۰۹). = game_kinds.RPS_EXTRA_CAP
MAX_EXTRA_ROUNDS = 5
MOVE_TTL = 60
WARN_AT = 30

_TEXT_TO_CHOICE = {
    "سنگ": ROCK, "🪨": ROCK, "r": ROCK,
    "کاغذ": PAPER, "📄": PAPER, "p": PAPER,
    "قیچی": SCISSORS, "✂️": SCISSORS, "✂": SCISSORS, "s": SCISSORS,
}


def parse_choice(text) -> str | None:
    raw = " ".join(str(text or "").replace("‌", " ").split())
    if not raw:
        return None
    if raw in _TEXT_TO_CHOICE:
        return _TEXT_TO_CHOICE[raw]
    # «🪨 سنگ» (متن دکمه)
    for part in raw.split():
        if part in _TEXT_TO_CHOICE and len(raw.split()) <= 2:
            return _TEXT_TO_CHOICE[part]
    return None


def label(choice: str) -> str:
    emoji, name = CHOICES[choice]
    return f"{emoji} {name}"


def round_winner(choice_a: str, choice_b: str) -> int:
    """۰ = برابر، ۱ = اولی برد، ۲ = دومی برد."""
    if choice_a == choice_b:
        return 0
    return 1 if BEATS[choice_a] == choice_b else 2


def _sid(v) -> str:
    return str(v).strip()


def new_state(players, first) -> dict:
    a, b = (_sid(p) for p in players)
    return {
        "scores": {a: 0, b: 0},
        "decisive": 0,      # راندهای برد/باخت (برابرها حساب نمی‌شوند)
        "played": 0,        # همه‌ی راندهای بازی‌شده، شامل برابرها
        "first": _sid(first),
        "picks": {},        # انتخاب‌های راند جاری — تا کامل شدن مخفی
        "history": [],
    }


def other_player(players, uid):
    su = _sid(uid)
    for p in players:
        if _sid(p) != su:
            return _sid(p)
    return None


def pending_pickers(state: dict, players) -> list:
    """کسانی که هنوز در این راند انتخاب نکرده‌اند (بدون نوبت — راندبه‌راند)."""
    picks = state.get("picks") or {}
    return [_sid(p) for p in players if _sid(p) not in picks]


def record_pick(state: dict, uid, choice: str) -> None:
    state["picks"][_sid(uid)] = choice


def resolve_round(state: dict, players, total_rounds: int, *, ties_allowed: bool = True) -> dict:
    """
    هر دو انتخاب کرده‌اند → نتیجه‌ی راند و وضعیت مسابقه.

    ties_allowed («تساوی روشن»، پیش‌فرض): امتیاز برابر در پایان راندها = مساوی.
    خاموش: راند اضافه تا برنده. در هر دو حالت حداکثر MAX_EXTRA_ROUNDS راند
    بیشتر از تعداد انتخاب‌شده بازی می‌شود (دست‌های مساوی + راندهای اضافه)؛ بعد
    جلوتر برنده است و اگر برابر بودند مساوی — چون دو نفر ممکن است با هم هماهنگ
    کنند و بی‌انتها مساوی بزنند.

    خروجی:
      round_no      شماره‌ی راند (از همه‌ی راندهای بازی‌شده)
      picks         {uid: choice}
      winner        uid برنده‌ی راند یا None (برابر)
      match_winner  uid برنده‌ی مسابقه یا None
      match_tie     True اگر به سقف ایمنی رسیدیم و برنده نداریم
      sudden_death  True اگر همه‌ی راندها تمام شده و برابرند (راند بعد سرنوشت‌ساز)
      left          راندهای برد/باختِ باقی‌مانده از تعداد انتخاب‌شده
    """
    a, b = (_sid(p) for p in players)
    ca, cb = state["picks"][a], state["picks"][b]
    state["played"] += 1
    rw = round_winner(ca, cb)
    winner = None
    if rw:
        winner = a if rw == 1 else b
        state["scores"][winner] += 1
        state["decisive"] += 1
    state["history"].append({"no": state["played"], "picks": {a: ca, b: cb}, "winner": winner})
    state["picks"] = {}

    sa, sb = state["scores"][a], state["scores"][b]
    total_rounds = max(1, int(total_rounds))
    left = max(0, total_rounds - state["decisive"])

    match_winner = None
    if state["decisive"] >= total_rounds:
        if sa != sb:
            match_winner = a if sa > sb else b
    elif abs(sa - sb) > left:
        # حریفِ عقب‌افتاده حتی با بردن همه‌ی راندهای باقی هم نمی‌رسد
        match_winner = a if sa > sb else b

    match_tie = False
    if match_winner is None and ties_allowed and state["decisive"] >= total_rounds:
        # «تساوی روشن»: راندها تمام و امتیاز برابر → مساوی، بدون راند اضافه
        match_tie = True
    if (
        match_winner is None
        and not match_tie
        and state["played"] >= total_rounds + MAX_EXTRA_ROUNDS
    ):
        # سقف راند اضافه: جلوتر برنده است، امتیاز برابر = مساوی
        if sa != sb:
            match_winner = a if sa > sb else b
        else:
            match_tie = True

    sudden_death = (
        match_winner is None and not match_tie and state["decisive"] >= total_rounds
    )
    # راند بعدی «راند اضافه» است؟ (بعد از دست مساوی یا امتیاز برابر در پایان)
    # — عنوان پیام راند بعد و پیام «حریف انتخابش را کرد» از همین می‌خوانند.
    state["next_is_extra"] = bool(
        match_winner is None and not match_tie and (winner is None or sudden_death)
    )

    return {
        "round_no": state["played"],
        "picks": {a: ca, b: cb},
        "winner": winner,
        "match_winner": match_winner,
        "match_tie": match_tie,
        "sudden_death": sudden_death,
        "left": left,
    }


# ─── متن‌ها ───────────────────────────────────────────────────────────────
def _mins(seconds: int) -> str:
    return "۱ دقیقه" if seconds == 60 else f"{seconds} ثانیه"


def format_match_start(total_rounds: int, *, ties_allowed: bool = True) -> str:
    # متن کوتاه (خواسته‌ی مالک)؛ قوانین مساوی/راند اضافه همان لحظه اعلام می‌شوند.
    # ties_allowed فقط برای سازگاری با فراخوانی‌ها مانده.
    return (
        f"✂️ مسابقه سنگ کاغذ قیچی با {total_rounds} راند شروع شد!\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"⏱ مهلت هر راند: {_mins(MOVE_TTL)} — اگر انتخاب نکنید بازنده می‌شوید."
    )


def format_round_prompt(round_no: int, *, opponent_picked_name: str | None = None,
                        sudden_death: bool = False) -> str:
    head = f"➕ راند اضافه (راند {round_no})" if sudden_death else f"✂️ راند {round_no}"
    lines = [head]
    if opponent_picked_name:
        lines.append(f"🔒 {opponent_picked_name} انتخابش را کرد.")
    # مهلت در پیام شروع گفته شده و ۳۰ ثانیه مانده هشدار می‌آید؛ هر راند تکرار نمی‌شود
    lines.append("👉 انتخاب کنید: 🪨 سنگ | 📄 کاغذ | ✂️ قیچی")
    return "\n".join(lines)


def format_picked() -> str:
    return "✅ ثبت شد — منتظر حریف…"


def format_round_result(res: dict, players, names: dict, total_rounds: int) -> str:
    a, b = (_sid(p) for p in players)
    na, nb = names.get(a, a), names.get(b, b)
    lines = [
        f"✂️ نتیجه راند {res['round_no']}",
        "━━━━━━━━━━━━",
        f"{label(res['picks'][a])} — {na}",
        f"{label(res['picks'][b])} — {nb}",
        "━━━━━━━━━━━━",
    ]
    if res["winner"] is None and (res.get("match_tie") or res.get("match_winner")):
        # همین دست آخرین بود (سقف راند اضافه) — «راند اضافه» اعلام نشود
        lines.append("🤝 مساوی")
    elif res["winner"] is None:
        lines.append("🤝 مساوی — ➕ راند اضافه!")
    else:
        lines.append(f"🏆 برنده راند: {names.get(res['winner'], res['winner'])}")
    return "\n".join(lines)


def format_score(state: dict, players, names: dict, res: dict) -> str:
    a, b = (_sid(p) for p in players)
    sa, sb = state["scores"][a], state["scores"][b]
    line = f"📊 امتیاز: {names.get(a, a)} {sa} – {sb} {names.get(b, b)}"
    if res.get("match_winner"):
        return line + f"\n🏁 برنده‌ی مسابقه مشخص شد: {names.get(res['match_winner'], res['match_winner'])}"
    if res.get("match_tie"):
        return line + "\n⚖️ برنده‌ای مشخص نشد؛ مسابقه برابر اعلام می‌شود."
    if res.get("sudden_death"):
        return line + "\n⚖️ امتیاز مساوی — ➕ راند اضافه تا مشخص شدن برنده!"
    return line + f"\n🎯 راند باقی: {res['left']}"


def format_warning(soft: bool) -> str:
    tail = "بازی لغو می‌شود." if soft else "بازنده می‌شوید."
    return f"⏰ کمتر از {WARN_AT} ثانیه تا پایان این راند مانده!\nاگر انتخاب نکنید {tail}"
