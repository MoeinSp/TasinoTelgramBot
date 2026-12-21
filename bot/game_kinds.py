"""
انواعِ مسابقه‌ی شرطی — همه «دقیقاً به سبکِ تاس» (پورت از روبیکا، bot/game_kinds.py).

موتورِ مسابقه‌ی گروهی (ثبت‌نام، تعیین، انتخابِ راند، نوبت، تسویه، کارمزد، لیگ، چالش، آمار)
برای همه‌ی بازی‌ها همان موتورِ تاس (bot/dice_game.py) است. فرقِ بازی‌ها فقط این‌هاست:

  • کلمه‌ی دستور       تاس / پنالتی / دارت / …
  • امتیازِ هر پرتاب    تاس ۱ تا ۶، پنالتی گل=۱، دارت ۱۰/۲۵/۵۰/۱۰۰ و …
  • متنِ نتیجه‌ی پرتاب
  • واژه‌های پیام‌ها   «تاس» → «پنالتی»، 🎲 → ⚽ و …

پیشرفته‌تر از روبیکا: وقتی «ایموجی تلگرام» در گروه روشن است، پرتابِ تکی با انیمیشنِ واقعیِ
تلگرام (⚽ 🏀 🎯 🎳 🎰) زده می‌شود و عددِ همان انیمیشن امتیاز را تعیین می‌کند (TG_VALUE_MAP)؛
بازیکن می‌تواند خودش هم همان ایموجی را بفرستد.

نوعِ "dice" همان تاسِ فعلی است و هیچ‌کدام از توابعِ این فایل رفتارِ آن را عوض نمی‌کنند.
"""
from __future__ import annotations

import html
import math
import random
import re
import secrets
from dataclasses import dataclass, field

DICE = "dice"


@dataclass(frozen=True)
class GameKind:
    key: str
    keyword: str              # کلمه‌ی دستور — «پنالتی 2 100»
    emoji: str
    title: str                # «رقابت پنالتی»
    throw_noun: str           # واژه‌ی جایگزینِ «تاس» به معنیِ یک پرتاب: «ضربه»
    outcomes: tuple = field(default_factory=tuple)   # (امتیاز، وزن، متن)
    aliases: tuple = ()
    tg_emoji: str = ""        # ایموجیِ بازیِ تلگرام (send_dice) — خالی = ندارد
    pv_only: bool = False     # فقط مسابقه‌ی پیوی (سنگ کاغذ قیچی)
    phrases: tuple = ()       # جایگزینیِ عبارت‌به‌عبارت به‌جای قواعدِ کلیِ localize

    @property
    def max_points(self) -> int:
        pts = [p for p, _w, _l in self.outcomes]
        pts += [p for p, _l in TG_VALUE_MAP.get(self.key, {}).values()]
        return max(pts)

    @property
    def min_points(self) -> int:
        pts = [p for p, _w, _l in self.outcomes]
        pts += [p for p, _l in TG_VALUE_MAP.get(self.key, {}).values()]
        return min(pts)

    @property
    def total_weight(self) -> int:
        return sum(w for _p, w, _l in self.outcomes)


def _uniform(values, label_fn):
    return tuple((v, 1, label_fn(v)) for v in values)


KINDS: dict[str, GameKind] = {
    DICE: GameKind(
        key=DICE, keyword="تاس", emoji="🎲", title="تاس", throw_noun="تاس",
        outcomes=_uniform(range(1, 7), lambda v: f"🎲 {v}"), tg_emoji="🎲",
    ),
    "penalty": GameKind(
        key="penalty", keyword="پنالتی", emoji="⚽", title="پنالتی", throw_noun="ضربه",
        outcomes=((1, 1, "⚽✅ گل!"), (0, 1, "🧤 گل نشد ❌")),
        aliases=("فوتبال",), tg_emoji="⚽",
    ),
    "basketball": GameKind(
        key="basketball", keyword="بسکتبال", emoji="🏀", title="بسکتبال", throw_noun="پرتاب",
        outcomes=((1, 1, "🏀✅ گل شد!"), (0, 1, "🏀❌ گل نشد!")), tg_emoji="🏀",
    ),
    "dart": GameKind(
        key="dart", keyword="دارت", emoji="🎯", title="دارت", throw_noun="دارت",
        outcomes=((10, 1, "🎯 10 امتیاز"), (25, 1, "🎯 25 امتیاز"),
                  (50, 1, "🎯 50 امتیاز"), (100, 1, "🎯 100 امتیاز!")),
        tg_emoji="🎯",
    ),
    "bowling": GameKind(
        key="bowling", keyword="بولینگ", emoji="🎳", title="بولینگ", throw_noun="ضربه",
        outcomes=_uniform(range(0, 11), lambda v: "🎳 STRIKE! 10 پین" if v == 10 else f"🎳 {v} پین"),
        tg_emoji="🎳",
    ),
    "luck": GameKind(
        key="luck", keyword="شانس", emoji="🍀", title="شانس", throw_noun="شانس",
        outcomes=_uniform(range(1, 101), lambda v: f"🍀 {v}٪"),
    ),
    "coin": GameKind(
        key="coin", keyword="سکه", emoji="🪙", title="شیر یا خط", throw_noun="پرتاب",
        outcomes=((1, 1, "🪙 شیر ✅"), (0, 1, "🪙 خط ❌")),
    ),
    # اسلات: ۳ حلقه‌ی ۶ نمادی (۲۱۶ حالت) — وزن‌ها دقیقاً از همین شمارش.
    "slots": GameKind(
        key="slots", keyword="اسلات", emoji="🎰", title="اسلات", throw_noun="چرخش",
        outcomes=((500, 1, "🎰 7️⃣7️⃣7️⃣ جک‌پات!"), (100, 5, "🎰 سه‌تایی!"),
                  (20, 90, "🎰 دوتایی"), (0, 120, "🎰 بدون جفت")),
        tg_emoji="🎰",
    ),
}


# ─── امتیازِ انیمیشنِ تلگرام ────────────────────────────────────────────────
def _slot_map() -> dict[int, tuple[int, str]]:
    # value-1 = چپ + ۴×وسط + ۱۶×راست ؛ نمادها: 0=BAR 1=انگور 2=لیمو 3=هفت
    names = ("BAR", "🍇", "🍋", "7️⃣")
    out = {}
    for v in range(1, 65):
        n = v - 1
        reel = (n % 4, (n // 4) % 4, (n // 16) % 4)
        face = "".join(names[r] for r in reel)
        if reel == (3, 3, 3):
            out[v] = (500, "🎰 7️⃣7️⃣7️⃣ جک‌پات!")
        elif reel[0] == reel[1] == reel[2]:
            out[v] = (100, f"🎰 {face} سه‌تایی!")
        elif len(set(reel)) == 2:
            out[v] = (20, f"🎰 {face} دوتایی")
        else:
            out[v] = (0, f"🎰 {face} بدون جفت")
    return out


TG_VALUE_MAP: dict[str, dict[int, tuple[int, str]]] = {
    "penalty": {v: ((1, "⚽✅ گل!") if v >= 3 else (0, "🧤 گل نشد ❌")) for v in range(1, 6)},
    "basketball": {v: ((1, "🏀✅ گل شد!") if v >= 4 else (0, "🏀❌ گل نشد!")) for v in range(1, 6)},
    "dart": {1: (0, "🎯 بیرون زد! 0 امتیاز"), 2: (10, "🎯 10 امتیاز"), 3: (25, "🎯 25 امتیاز"),
             4: (50, "🎯 50 امتیاز"), 5: (75, "🎯 75 امتیاز"), 6: (100, "🎯 وسطِ وسط! 100 امتیاز")},
    "bowling": {1: (0, "🎳 0 پین"), 2: (1, "🎳 1 پین"), 3: (3, "🎳 3 پین"), 4: (4, "🎳 4 پین"),
                5: (5, "🎳 5 پین"), 6: (10, "🎳 STRIKE! 10 پین")},
    "slots": _slot_map(),
}

# سنگ کاغذ قیچی پیوی — منطقِ بازی در bot/pv_rps.py؛ outcomes فقط برای max_points (برد راند = ۱)
KINDS["rps"] = GameKind(
    key="rps", keyword="سنگ کاغذ قیچی", emoji="✂️", title="سنگ کاغذ قیچی",
    throw_noun="حرکت",
    outcomes=((1, 1, "🏆 برد راند"), (0, 1, "راند")),
    aliases=("سنگ", "کاغذ", "قیچی"),
    pv_only=True,
    phrases=(
        ("چالش تاس پیوی", "چالش سنگ کاغذ قیچی پیوی"),
        ("مسابقه تاس پیوی", "مسابقه سنگ کاغذ قیچی پیوی"),
        ("مسابقه تاس", "مسابقه سنگ کاغذ قیچی"),
        ("رقابت تاس", "رقابت سنگ کاغذ قیچی"),
        ("در مهلت مقرر تاس نزنید", "در مهلت مقرر حرکت نکنید"),
        ("در مهلت مقرر تاس نریخت", "در مهلت مقرر انتخاب نکرد"),
        ("مسابقه تاس در پیوی", "مسابقه سنگ کاغذ قیچی در پیوی"),
        ("مسابقه پیوی تمام شد", "مسابقه سنگ کاغذ قیچی پیوی تمام شد"),
        ("تعداد راند مسابقه را بنویسید (مثلاً <code>20</code>)", "تعداد راند مسابقه را بنویسید (مثلاً <code>3</code>)"),
        ("تعداد راند را بنویسید (مثلاً <code>20</code>)", "تعداد راند را بنویسید (مثلاً <code>3</code>، بین ۱ تا ۵)"),
        ("مثال: <code>20</code> یا <code>۲۰</code>", "مثال: <code>3</code> یا <code>۳</code>"),
        ("بین ۱ تا یک میلیارد", "بین ۱ تا ۵"),
    ),
)
RPS = "rps"

BETTING_KINDS = tuple(k for k in KINDS if k != DICE and not KINDS[k].pv_only)

_KEYWORD_TO_KIND: dict[str, str] = {}
for _k in KINDS.values():
    _KEYWORD_TO_KIND[_k.keyword] = _k.key
    for _a in _k.aliases:
        _KEYWORD_TO_KIND[_a] = _k.key
_KEYWORDS_SORTED = sorted(_KEYWORD_TO_KIND, key=len, reverse=True)
_EMOJI_TO_KIND = {k.tg_emoji: k.key for k in KINDS.values() if k.tg_emoji}


def get(kind: str | None) -> GameKind:
    return KINDS.get(kind or DICE, KINDS[DICE])


def kind_of_game(game: dict | None) -> str:
    """نوعِ بازیِ ذخیره‌شده؛ بازی‌های قدیمی که کلید ندارند «تاس» هستند."""
    if not game:
        return DICE
    k = game.get("kind") or DICE
    return k if k in KINDS else DICE


def kind_for_tg_emoji(emoji: str | None) -> str | None:
    return _EMOJI_TO_KIND.get(emoji or "")


def native_points(kind_key: str, value: int) -> tuple[int, str] | None:
    """امتیاز + متنِ یک انیمیشنِ تلگرام برای این بازی؛ None = این بازی انیمیشن ندارد."""
    if kind_key == DICE:
        v = int(value)
        return v, f"🎲 {v}"
    return TG_VALUE_MAP.get(kind_key, {}).get(int(value))


# ─── تشخیصِ دستور ────────────────────────────────────────────────────────────
_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_MODE_WORDS = {
    "فیکس": "fixed", "fix": "fixed", "fixed": "fixed",
    "اضافه": "extra", "شرط": "extra", "extra": "extra",
}
_GLUED_DIGITS = re.compile(r"(?<=\d)(?=[^\W\d_])|(?<=[^\W\d_])(?=\d)")


def _norm(text: str) -> str:
    return " ".join((text or "").translate(_FA_DIGITS).replace("\u200c", " ").replace("\u200b", "").split())


def space_digits(text: str) -> str:
    """«پنالتی2 100» → «پنالتی 2 100»."""
    return _GLUED_DIGITS.sub(" ", text or "")


def parse_command(text: str) -> dict | None:
    """
      «پنالتی 5» / «پنالتی5»         → پرتابِ ۵          {"action": "throw", "count": 5}
      «پنالتی» (تنها)                → پرتابِ ۱
      «پنالتی 2 100 [فیکس|اضافه]»    → شروعِ گروهی       {"action": "start", ...}
      «شروع پنالتی 2 100» / «شروع 2 پنالتی 100» هم قبول است.
      «پنالتی [2] 100 [فیکس|اضافه] پیوی» → مسابقه‌ی پیوی  {"action": "start_pv", ...}
    هر متنِ دیگری None است؛ پس «سکه ندارم» یا «پنالتی بزن» دستور نیستند. تاس None است.
    """
    norm = space_digits(_norm(text))
    if not norm:
        return None
    parsed = _parse_norm(norm)
    if parsed is not None:
        return parsed
    tokens = norm.split()
    if "شروع" not in tokens:
        return None
    tokens.remove("شروع")
    for kw in _KEYWORDS_SORTED:
        kw_tokens = kw.split()
        n = len(kw_tokens)
        for i in range(len(tokens) - n + 1):
            if tokens[i:i + n] == kw_tokens:
                moved = " ".join([kw] + tokens[:i] + tokens[i + n:])
                parsed = _parse_norm(moved)
                if parsed and parsed["action"] in ("start", "start_pv", "pv_only"):
                    return parsed
                return None
    return None


def _parse_norm(norm: str) -> dict | None:
    keyword = next((kw for kw in _KEYWORDS_SORTED if norm == kw or norm.startswith(kw + " ")), None)
    if keyword is None:
        return None
    kind = _KEYWORD_TO_KIND[keyword]
    if kind == DICE:
        return None
    rest = norm[len(keyword):].strip()
    if not rest:
        # «سنگ کاغذ قیچی» خالی همان بازیِ سرگرمیِ قبلی است؛ «سنگ» خالی دستور نیست
        if KINDS[kind].pv_only:
            return None
        return {"kind": kind, "action": "throw", "count": 1}
    parts = rest.split()
    is_pv = False
    if parts and parts[-1] == "پیوی":
        is_pv = True
        parts = parts[:-1]
    mode = None
    if parts and parts[-1].lower() in _MODE_WORDS:
        mode = _MODE_WORDS[parts[-1].lower()]
        parts = parts[:-1]
    if parts and not all(p.isdigit() for p in parts):
        return None
    nums = [int(p) for p in parts]
    if len(nums) > 2:
        return None
    if is_pv:
        parsed = pv_players_and_bet(nums)
        return {"kind": kind, "action": "start_pv",
                "players": parsed["players"], "bet": parsed["bet"], "mode": mode}
    if not nums:
        return None
    if KINDS[kind].pv_only:
        # فقط پیوی؛ راهنما فقط برای شکلِ واضحِ دستور («سنگ 2 100») — «کاغذ 3» جمله‌ی عادی است
        return {"kind": kind, "action": "pv_only"} if len(nums) == 2 else None
    if len(nums) == 1 and mode is None:
        return {"kind": kind, "action": "throw", "count": nums[0]} if nums[0] > 0 else None
    if len(nums) == 2:
        return {"kind": kind, "action": "start", "players": nums[0], "bet": nums[1], "mode": mode}
    return None


def pv_players_and_bet(nums: list[int]) -> dict:
    """
    عددهای دستورِ پیوی → نفرات و مبلغ (پیوی همیشه دونفره است؛ «2» اختیاری):
      []        → رایگان        [2]       → رایگان
      [100]     → ۲ نفر، ۱۰۰    [2, 100]  → ۲ نفر، ۱۰۰
    عددِ تنها اگر ۲ نباشد مبلغ است (حداقلِ مبلغ از ۲ بزرگ‌تر است).
    """
    nums = [int(n) for n in nums or []]
    if not nums:
        return {"players": 2, "bet": 0, "has_bet": False}
    if len(nums) == 1:
        if nums[0] == 2:
            return {"players": 2, "bet": 0, "has_bet": False}
        return {"players": 2, "bet": nums[0], "has_bet": True}
    return {"players": nums[0], "bet": nums[1], "has_bet": True}


def start_text_as_dice(parsed: dict) -> str:
    """«پنالتی 2 100 فیکس» → «شروع 2 100 فیکس» تا مسیرِ شروعِ تاس بدون تغییر اجرا شود
    (پیوی: «… پیوی»؛ مسابقه‌ی پیویِ رایگان → «شروع 2 پیوی»)."""
    parts = ["شروع", str(parsed.get("players") or 2)]
    if int(parsed.get("bet") or 0) > 0:
        parts.append(str(parsed["bet"]))
    if parsed.get("mode") == "fixed":
        parts.append("فیکس")
    elif parsed.get("mode") == "extra":
        parts.append("اضافه")
    if parsed.get("action") == "start_pv":
        parts.append("پیوی")
    return " ".join(parts)


def throw_text_as_dice(count: int) -> str:
    """«پنالتی 5» → «تاس 5» — موتورِ تاس همین متن را انتظار دارد."""
    return "تاس" if int(count) <= 1 else f"تاس {int(count)}"


# ─── تولیدِ امتیاز ───────────────────────────────────────────────────────────
EXACT_LIMIT = 2000


def qualifying_uses_dice(kind_key: str | None) -> bool:
    """تاس و سنگ‌کاغذقیچی (که پرتاب ندارد) «تعیین» را با تاسِ ۱ تا ۶ می‌زنند؛ بقیه با یک پرتابِ همان بازی."""
    kind = get(kind_key)
    return kind.key == DICE or kind.pv_only


def roll_qualifying(kind_key: str | None = DICE) -> tuple[int, str]:
    """«تعیین» با یک پرتابِ همان بازی (دارت → یک دارت). خروجی (امتیاز، متن).
    تساوی را خودِ پیوی/گروه با پرتابِ دوباره حل می‌کند، پس بازی‌های ۰/۱ هم کار می‌کنند."""
    if qualifying_uses_dice(kind_key):
        value = secrets.randbelow(6) + 1
        return value, f"🎲 {value}"
    return _weighted_pick(get(kind_key))


def _weighted_pick(kind: GameKind) -> tuple[int, str]:
    r = secrets.randbelow(kind.total_weight)
    for points, weight, label in kind.outcomes:
        if r < weight:
            return points, label
        r -= weight
    points, _w, label = kind.outcomes[-1]
    return points, label


def _binomial_approx(n: int, p: float) -> int:
    if n <= 0 or p <= 0.0:
        return 0
    if p >= 1.0:
        return n
    std = math.sqrt(n * p * (1.0 - p))
    mean = n * p
    if std < 1e-9:
        return max(0, min(n, int(round(mean))))
    k = int(math.floor(random.gauss(mean, std) + 0.5))
    return max(0, min(n, k))


def roll(kind_key: str, count: int) -> dict:
    """count پرتاب. خروجی: total, count, results [(امتیاز، متن)] (تا EXACT_LIMIT), freq."""
    kind = get(kind_key)
    count = max(0, int(count or 0))
    freq: dict[int, int] = {}
    total = 0
    results: list[tuple[int, str]] = []
    if count <= EXACT_LIMIT:
        for _ in range(count):
            points, label = _weighted_pick(kind)
            results.append((points, label))
            freq[points] = freq.get(points, 0) + 1
            total += points
        return {"total": total, "count": count, "results": results, "freq": freq}
    remaining = count
    weight_left = kind.total_weight
    for i, (points, weight, _label) in enumerate(kind.outcomes):
        x = remaining if i == len(kind.outcomes) - 1 else _binomial_approx(remaining, weight / weight_left)
        weight_left -= weight
        remaining -= x
        if x:
            freq[points] = freq.get(points, 0) + x
            total += points * x
    return {"total": total, "count": count, "results": [], "freq": freq}


MULTI_LINES_LIMIT = 30


def render_throw(kind_key: str, outcome: dict) -> str:
    """متنِ نتیجه‌ی پرتاب (HTML-safe)."""
    kind = get(kind_key)
    count = int(outcome["count"])
    total = int(outcome["total"])
    results = outcome.get("results") or []
    if count == 1 and results:
        points, label = results[0]
        return (f"{kind.emoji} <b>{html.escape(kind.title)}</b>\n━━━━━━━━━━━━\n"
                f"{html.escape(label)}\n━━━━━━━━━━━━\n📊 امتیاز: <b>{points}</b>")
    lines = [f"{kind.emoji} <b>{count:,} {html.escape(kind.throw_noun)}</b>", "━━━━━━━━━━━━"]
    if results and count <= MULTI_LINES_LIMIT:
        for i, (_points, label) in enumerate(results, start=1):
            lines.append(f"{i}. {html.escape(label)}")
    else:
        labels = {p: l for p, _w, l in kind.outcomes}
        for points, _w, _l in sorted(kind.outcomes, key=lambda o: -o[0]):
            n = int(outcome["freq"].get(points, 0))
            if n:
                lines.append(f"{html.escape(labels[points])} × {n:,}")
    lines += ["━━━━━━━━━━━━", f"📊 مجموع امتیاز: <b>{total:,}</b>"]
    return "\n".join(lines)


# ─── واژه‌های پیام‌ها ───────────────────────────────────────────────────────
_PERSIAN_LETTER = r"؀-ۿ"
_TAS_IN_QUOTES = re.compile(r"«\s*تاس(\s*[0-9۰-۹]*)\s*»")
_TAS_IN_TICKS = re.compile(r"<code>\s*تاس(\s*[0-9۰-۹N]*)\s*</code>")
_TAS_WORD = re.compile(rf"(?<![{_PERSIAN_LETTER}])تاس(?![{_PERSIAN_LETTER}])")
_GAME_NAME_PREFIXES = ("مسابقه", "رقابت", "چالش", "بازی")
_MOVE_PHRASES = (
    ("تاس نریخت", "پرتاب نکرد"),
    ("تاس نزنید", "پرتاب نکنید"),
    ("تاس نزدند", "پرتاب نکردند"),
    ("تاس نزد", "پرتاب نکرد"),
    ("تاس نریز", "پرتاب نکن"),
)


def localize(text: str, kind_key: str | None) -> str:
    """
    متنِ ساخته‌شده برای تاس را برای بازیِ دیگری بازنویسی می‌کند:
      «تاس» / «تاس 3»  → «پنالتی» / «پنالتی 3»   (دستور)
      تاس (واژه)       → ضربه                    (یک پرتاب)
      🎲               → ⚽
    برای تاس همان متن را برمی‌گرداند. «تاسینو» (اسمِ ربات) دست نمی‌خورد.
    """
    if not text or not kind_key or kind_key == DICE or kind_key not in KINDS:
        return text
    kind = KINDS[kind_key]
    if kind.phrases:
        for old, new in kind.phrases:
            text = text.replace(old, new)
        return text
    for word in _GAME_NAME_PREFIXES:
        text = text.replace(f"{word} تاس", f"{word} {kind.title}")
    for old, new in _MOVE_PHRASES:
        text = text.replace(old, new)
    out = _TAS_IN_QUOTES.sub(lambda m: f"«{kind.keyword}{m.group(1).rstrip()}»", text)
    out = _TAS_IN_TICKS.sub(lambda m: f"<code>{kind.keyword}{m.group(1).rstrip()}</code>", out)
    out = _TAS_WORD.sub(kind.throw_noun, out)
    return out.replace("🎲", kind.emoji)


def session_key(kind_key: str | None, base: str) -> str:
    """game_session در DiceGameHistory: تاس بدون تغییر، بقیه با پیشوندِ نوع (۶۴ کاراکتر)."""
    if not kind_key or kind_key == DICE:
        return base[:64]
    return f"{kind_key}:{base}"[:64]


def kind_from_session(session: str | None) -> str:
    head, sep, _rest = (session or "").strip().partition(":")
    return head if sep and head in KINDS else DICE


# ─── بازیِ «بدون امتیاز» (پورت روبیکا) ────────────────────────────────────────
# بازیِ بی‌اعتبار (تساوی، یا کسی که اصلاً پرتاب نکرد) در تاریخچه با این پسوند ثبت می‌شود.
# آمارِ عادی می‌شماردش، ولی جوایزِ آمارِ روزانه («پربازی‌ترین» / «بیشترین شرط»)، شرطِ «حداقل
# بازیِ امروز» و چالش/لیگ/گردونه نه. ردیف‌های قدیمی پسوند ندارند و مثل قبل شمرده می‌شوند.
NO_REWARD_SESSION_SUFFIX = "~nr"


def mark_no_reward(session: str) -> str:
    s = session or ""
    if s.endswith(NO_REWARD_SESSION_SUFFIX):
        return s
    return s[: 64 - len(NO_REWARD_SESSION_SUFFIX)] + NO_REWARD_SESSION_SUFFIX


def session_counts_for_rewards(session: str | None) -> bool:
    return not (session or "").endswith(NO_REWARD_SESSION_SUFFIX)


# ─── «تساوی روشن / خاموش» (سراسری، فقط سازنده — پورت روبیکا) ─────────────────
# روشن (پیش‌فرض): مسابقه‌ی مساوی همان‌جا مساوی تمام می‌شود (رفتارِ قبلی).
# خاموش: نفراتِ مساوی یک پرتابِ اضافه می‌زنند و این تا مشخص شدنِ برنده تکرار می‌شود
#        (گروهی و پیوی). ورودی دوباره کسر نمی‌شود.
# در همان JSONِ enabled_games با کلیدِ «_ties» ذخیره می‌شود (بدون ستونِ تازه).
TIES_KEY = "_ties"
_TIES_ON = {"تساوی روشن", "مساوی روشن", "تساوی فعال", "مساوی فعال"}
_TIES_OFF = {"تساوی خاموش", "مساوی خاموش", "تساوی غیرفعال", "مساوی غیرفعال"}
_TIES_STATUS = {"تساوی وضعیت", "مساوی وضعیت", "وضعیت تساوی", "وضعیت مساوی"}
_TIES_RAM: dict = {"on": True}


def ties_enabled() -> bool:
    return bool(_TIES_RAM.get("on", True))


def set_ties_enabled_sync(on: bool) -> bool:
    from django.db import transaction
    from bot_setting.models import BotSiteConfig
    with transaction.atomic():
        BotSiteConfig.objects.get_or_create(pk=1)
        cfg = BotSiteConfig.objects.select_for_update().get(pk=1)
        data = dict(cfg.enabled_games or {})
        data[TIES_KEY] = bool(on)
        cfg.enabled_games = data
        cfg.save(update_fields=["enabled_games", "updated_at"])
    _TIES_RAM["on"] = bool(on)
    return bool(on)


def parse_ties_command(text: str) -> str | None:
    t = " ".join(_norm(text).split())
    if t in _TIES_ON:
        return "on"
    if t in _TIES_OFF:
        return "off"
    if t in _TIES_STATUS:
        return "status"
    return None


def format_ties_status() -> str:
    if ties_enabled():
        return ("⚖️ تساوی: 🟢 روشن\n"
                "مسابقه‌ی مساوی همان‌جا مساوی تمام می‌شود.\n"
                "خاموش کردن (فقط سازنده): <code>تساوی خاموش</code>")
    return ("⚖️ تساوی: 🔴 خاموش\n"
            "در مساوی، نفراتِ مساوی یک پرتابِ اضافه می‌زنند تا برنده مشخص شود (گروهی و پیوی).\n"
            "روشن کردن (فقط سازنده): <code>تساوی روشن</code>")


# ─── روشن/خاموشِ سراسریِ «مسابقه»ی هر بازی (فقط سازنده) ─────────────────────
# پیش‌فرض: همه روشن (تصمیم مالک ۲۰۲۶-۱۲-۲۱)؛ سازنده می‌تواند هر کدام را خاموش کند. فقط جلوی «مسابقه» را می‌گیرد؛ دستورِ تکیِ سرگرمی
# («دارت») ربطی ندارد و با ادمین‌های گپ است.
GAMES_ENABLED_CACHE_KEY = "TG_GAME_KINDS_ENABLED"
ALWAYS_ON = frozenset({DICE})
_ON_WORDS = {"روشن", "فعال", "باز", "on"}
_OFF_WORDS = {"خاموش", "غیرفعال", "بسته", "off"}
_STATUS_WORDS = {"وضعیت", "status"}
_ENABLED_RAM: dict = {}


def enabled_map() -> dict:
    """از رم؛ در استارت و هر دقیقه از دیتابیس پر می‌شود (refresh_enabled_cache)."""
    return dict(_ENABLED_RAM)


def is_enabled(kind_key: str | None) -> bool:
    k = kind_key if kind_key in KINDS else DICE
    return k in ALWAYS_ON or bool(_ENABLED_RAM.get(k, True))


def off_message(kind_key: str | None) -> str:
    k = get(kind_key)
    return (f"⛔️ مسابقه‌ی {k.title} فعلاً خاموش است.\n"
            "فقط سازنده‌ی ربات می‌تواند روشنش کند.\n"
            f"ℹ️ دستورِ تکیِ «{k.keyword}» سرگرمی است و ربطی به این ندارد.")


def refresh_enabled_cache() -> dict:
    """sync — از دیتابیس می‌خواند و در رم می‌گذارد."""
    try:
        from bot_setting.models import BotSiteConfig
        data = dict(BotSiteConfig.objects.filter(pk=1).values_list("enabled_games", flat=True).first() or {})
    except Exception:
        return dict(_ENABLED_RAM)
    _ENABLED_RAM.clear()
    _ENABLED_RAM.update({k: bool(v) for k, v in data.items() if k in KINDS})
    _TIES_RAM["on"] = bool(data.get(TIES_KEY, True))
    return dict(_ENABLED_RAM)


def set_enabled_sync(kind_key: str, on: bool) -> bool:
    from django.db import transaction
    from bot_setting.models import BotSiteConfig
    with transaction.atomic():
        BotSiteConfig.objects.get_or_create(pk=1)
        cfg = BotSiteConfig.objects.select_for_update().get(pk=1)
        data = dict(cfg.enabled_games or {})
        data[kind_key] = bool(on)
        cfg.enabled_games = data
        cfg.save(update_fields=["enabled_games", "updated_at"])
    _ENABLED_RAM[kind_key] = bool(on)
    return bool(on)


def parse_toggle_command(text: str) -> dict | None:
    """«شروع دارت روشن/خاموش/وضعیت» · «شروع بازی ها» → {"kind": key|None, "on": bool|None}."""
    norm = _norm(text)
    if not norm.startswith("شروع"):
        return None
    rest = norm[len("شروع"):].strip()
    if not rest:
        return None
    if rest in ("بازی ها", "بازیها", "بازی"):
        return {"kind": None, "on": None}
    parts = rest.split()
    tail = parts[-1].lower()
    if tail in _ON_WORDS:
        on = True
    elif tail in _OFF_WORDS:
        on = False
    elif tail in _STATUS_WORDS:
        on = None
    else:
        return None
    kind = _KEYWORD_TO_KIND.get(" ".join(parts[:-1]).strip())
    if kind is None or kind == DICE:
        return None
    return {"kind": kind, "on": on}


def format_enabled_status() -> str:
    flags = enabled_map()
    lines = ["🎮 <b>وضعیت مسابقه‌ها (سراسری)</b>", "━━━━━━━━━━━━━━━━━━━━"]
    for key, k in KINDS.items():
        if key in ALWAYS_ON:
            state = "🟢 روشن (همیشه)"
        else:
            state = "🟢 روشن" if flags.get(key, True) else "🔴 خاموش"
        lines.append(f"{k.emoji} {k.title} — {state}")
    lines += ["", "تغییر (فقط سازنده): <code>شروع دارت روشن</code> یا <code>شروع دارت خاموش</code>",
              "شروع مسابقه: <code>دارت 2 100</code> · پرتاب: <code>دارت</code> یا <code>دارت 5</code>",
              "ℹ️ این فقط مسابقه‌هاست؛ دستورِ تکیِ سرگرمی با ادمینِ گپ است."]
    return "\n".join(lines)


# ─── bot محلی‌ساز ───────────────────────────────────────────────────────────
class KindBot:
    """
    wrapperِ نازک دورِ Bot برای مسیرهای موتورِ مسابقه: متنِ هر پیامی که موتور برای «همان
    مسابقه» می‌فرستد localize می‌شود؛ پیام‌های دیگرِ گروه (آمار تاس، بازیِ سرگرمی) دست نمی‌خورند.
    """
    __slots__ = ("_bot", "_kind")

    def __init__(self, bot, kind_key: str):
        object.__setattr__(self, "_bot", bot)
        object.__setattr__(self, "_kind", kind_key)

    @staticmethod
    def wrap(bot, kind_key: str | None):
        if not kind_key or kind_key == DICE or kind_key not in KINDS:
            return bot
        if isinstance(bot, KindBot):
            return bot
        return KindBot(bot, kind_key)

    @staticmethod
    def unwrap(bot):
        return bot._bot if isinstance(bot, KindBot) else bot

    @property
    def kind(self) -> str:
        return self._kind

    def _loc(self, args, kwargs, text_pos: int):
        if "text" in kwargs:
            kwargs["text"] = localize(kwargs["text"], self._kind)
        elif len(args) > text_pos and isinstance(args[text_pos], str):
            args = list(args)
            args[text_pos] = localize(args[text_pos], self._kind)
        return args, kwargs

    async def send_message(self, *args, **kwargs):
        args, kwargs = self._loc(args, dict(kwargs), 1)       # (chat_id, text, …)
        return await self._bot.send_message(*args, **kwargs)

    async def edit_message_text(self, *args, **kwargs):
        args, kwargs = self._loc(args, dict(kwargs), 0)       # aiogram: (text, chat_id=…, …)
        return await self._bot.edit_message_text(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._bot, name)

    async def __call__(self, *args, **kwargs):
        return await self._bot(*args, **kwargs)
