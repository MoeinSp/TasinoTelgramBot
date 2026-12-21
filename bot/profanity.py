"""تشخیص فحش/توهین در نام و لقب — مقاوم در برابر دورزدن (۲۰۲۶-۰۹-۲۸).

کاربرها با «تنظیم نام کص ننت تاسینو» اسمی می‌گذاشتند که ربات همه‌جا (منشن، برد،
لیگ، دعوت پیوی) تکرارش می‌کرد. فیلتر قبلی فقط کلمه‌ی «دقیقاً» یکسان را می‌گرفت و
با نقطه، نیم‌فاصله، «ك» عربی یا تکرار حرف دور زده می‌شد.

پیش از مقایسه متن یکدست می‌شود:
- حذف نیم‌فاصله/کاراکترهای نامرئی، کشیده (ـ)، اعراب، عدد، علامت و ایموجی
  «درون» کلمه‌ها (فاصله جداکننده‌ی کلمه می‌ماند)
- حروف عربی → فارسی (ك ي ى ة ؤ أ إ آ ۀ)
- هم‌صداها یکی: ص/ث → س، ذ/ض/ظ → ز، ط → ت، ح → ه، غ → ق
- حرف‌های تک‌تک پشت‌سرهم به هم وصل: «ک ص ن ن ت» → «کسننت»
هر کلمه‌ی فهرست الگو می‌شود: هر حرف می‌تواند تکرار شود («کصصص»)، ولی حداقل
تعدادش همان است که در خود کلمه هست («ننت» ≠ «نت»). برای ا/و/ی یکی کافی است.

دو لایه تا اسم عادی گرفته نشود:
- ریشه‌های کوتاه/مبهم فقط به‌عنوان «کلمه‌ی کامل» (پس «کسری»، «کسب»، «کسی»،
  «مکس»، «تلاش»، «خریدم»، «رنجنده»، «تخمین» سالم می‌مانند)
- عبارت‌های بلند و بی‌ابهام «هر جای» متنِ به‌هم‌چسبیده
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

# ─── یکدست‌سازی ─────────────────────────────────────────────────────────────
_CHAR_MAP = str.maketrans({
    "ك": "ک", "ي": "ی", "ى": "ی", "ئ": "ی", "ة": "ه", "ۀ": "ه", "ؤ": "و",
    "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا",
    # هم‌صداها
    "ص": "س", "ث": "س",
    "ذ": "ز", "ض": "ز", "ظ": "ز",
    "ط": "ت",
    "ح": "ه",
    "غ": "ق",
    # «کءیر» — همزه‌ی وسط کلمه برای دور زدن (۲۰۲۶-۱۰-۲۸)
    "ء": "",
})

# حروف روسی/یونانی هم‌شکل لاتین («кir»، «kіr») — فقط هم‌شکل‌های واقعی، تا «Кирилл» سالم بماند
_HOMOGLYPHS = str.maketrans({
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "к": "k",
    "і": "i", "ј": "j", "ѕ": "s", "ԁ": "d", "һ": "h", "ӏ": "l", "ԛ": "q", "ԝ": "w",
    "α": "a", "ε": "e", "ι": "i", "κ": "k", "ν": "v", "ο": "o", "ρ": "p", "τ": "t", "υ": "u",
})
# عدد/علامت به‌جای حرف در کلمه‌ی لاتین («k1r»، «k0s»، «j3nde»، «f@ck»)؛ کلمه‌ی فارسی دست نمی‌خورد
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t",
                       "@": "a", "$": "s", "!": "i", "|": "i"})
_HAS_LATIN = re.compile(r"[a-z]")


def _prep(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "").lower().translate(_HOMOGLYPHS)
    return re.sub(r"\S+", lambda m: m.group(0).translate(_LEET) if _HAS_LATIN.search(m.group(0)) else m.group(0), t)
_PERSIAN_LETTERS = "ابپتثجچحخدذرزژسشصضطظعغفقکگلمنوهیء"
_DROP = re.compile(r"[^\sa-z@" + _PERSIAN_LETTERS + "]")
_KNOWN = set("abcdefghijklmnopqrstuvwxyz" + _PERSIAN_LETTERS)
_VOWELS = set("اویaeiou")


_UNKNOWN_LETTER = "@"   # در هیچ الگویی نیست


def _clean(text: str) -> str:
    t = _prep(text).translate(_CHAR_MAP)
    # کشیده «ـ» در یونیکد «حرف» (Lm) است؛ باید حذف شود نه «ناشناخته»
    t = t.replace("ـ", "")
    # حرفِ ناشناخته (مثلاً «ꪖ» در اسم تزئینی «𝕜ⅈꪖ𝕣ꪖડꫝ») «حذف» نشود: نگه‌داشتنش
    # به‌صورت یک حرف خنثی جلوی ساخته شدن «kir» از «kiarash» را می‌گیرد. فقط
    # غیرحرف‌ها (نیم‌فاصله، نقطه، عدد، ایموجی، کشیده، علامت) حذف می‌شوند.
    t = "".join(
        _UNKNOWN_LETTER if (ch not in _KNOWN and unicodedata.category(ch).startswith("L")) else ch
        for ch in t
    )
    return _DROP.sub("", t)


def _tokens(text: str) -> list[str]:
    return [t for t in _clean(text).split() if t]


def _with_joined_letters(tokens: list[str]) -> list[str]:
    """حرف‌های تک‌تک پشت‌سرهم («ک ص ن ن ت») را هم به‌صورت یک کلمه اضافه می‌کند."""
    out = list(tokens)
    run: list[str] = []
    for tok in tokens + [""]:
        if len(tok) == 1:
            run.append(tok)
            continue
        if len(run) >= 2:
            out.append("".join(run))
        run = []
    return out


def _pattern(word: str) -> str:
    """«ننت» → «ن{2,}ت+» : تکرار مجاز، ولی نه کمتر از خود کلمه (برای ا/و/ی یکی بس است)."""
    parts = []
    for m in re.finditer(r"(.)\1*", _clean(word).replace(" ", "")):
        ch, n = m.group(1), len(m.group(0))
        if n == 1 or ch in _VOWELS:
            parts.append(re.escape(ch) + "+")
        else:
            parts.append(re.escape(ch) + "{%d,}" % n)
    return "".join(parts)


# ─── فهرست‌ها — فقط فحش جنسی و ناموسی ────────────────────────────────────────
# تصمیم مالک (۲۰۲۶-۰۹-۲۸): توهین معمولی مثل خر، گاو، کثافت، بی‌شعور، گوز، رید
# مجاز است («خر شانس» اصطلاح رایج است). فقط جنسی و ناموسی گرفته می‌شود.

# فقط کلمه‌ی کامل — کوتاه، یا داخل کلمه‌های عادی هم پیدا می‌شوند
_WORDS = (
    "کص", "کصم", "کصت", "کصش", "کصو", "کصه", "کصا",
    "کیر", "کیرم", "کیرت", "کیرش", "کیری", "کیرو", "کیرا",
    "کون", "کونم", "کونت", "کونش", "کونی",
    "ننت", "ننتو", "ننتم", "ننه‌ت",
    "جنده", "جندع", "جندس",
    "لاشی", "لاش",
    "تخمی", "تخمم", "خایه", "خایمال",
    "جق", "جقی", "جلق", "جلقی",
    "دیوث", "قرمساق",
    # «مادر» هم (درخواست مالک ۲۰۲۶-۰۹-۲۸) — در اسم‌ها تقریباً همیشه برای فحش است
    "مادر", "مادرت", "مادرتو", "مادرش", "مادرشو", "مادرم", "مادرتم",
    "بیناموس", "بی‌ناموس", "حرامزاده", "حرومزاده",
    "کسکش", "کونکش", "کسخل", "کصشر", "کصشعر", "کصمغز",
    "گاییدم", "گاییدی", "میگام", "بگام", "بگا",
    # فینگلیش
    "kos", "kir", "kiram", "kiri", "koon", "kooni", "kon", "koni",
    "jende", "nanat", "nanato", "koskesh",
    "gayidam", "haromzade", "haramzade", "lashi", "jagh", "kharkos",
    "madar", "madaret", "madareto", "madarsho",
    # مستهجن فارسی/فینگلیش (درخواست مالک ۲۰۲۶-۱۰-۲۸)
    "کوس", "کسده", "کصده", "سکس", "سکسی", "پورن", "پورنو", "ممه", "حشری", "شهوتی",
    "جاکش", "پفیوز", "ابنه", "ابنه‌ای", "شومبول", "دودول", "سیکتیر", "پستون",
    "kyr", "sik", "siktir", "jakesh", "kosde", "sexi",
    # انگلیسی
    "fuck", "fucker", "fucking", "fuk", "fck", "fuq", "fucked", "fucks",
    "pussy", "dick", "dicks", "cock", "cocks", "cunt", "bitch", "bitches", "whore", "slut",
    "porn", "porno", "sex", "sexy", "xxx", "nude", "nudes", "boobs", "boob", "tits", "titty",
    "penis", "vagina", "dildo", "blowjob", "horny", "asshole", "pornhub",
)

# حرف‌های یک کلمه که با یک فاصله دو تکه شده («کی ر»، «ک یر»، «کو ن»، «جن ده»).
# فقط وقتی یکی از دو تکه حداکثر ۲ حرف است و «کل» به‌هم‌چسبیده دقیقاً یکی از این‌هاست؛
# «مادر»/«کس» عمداً نیستند تا «ما در» و «هیچ کس» گرفته نشوند
_SPLIT_WORDS = (
    "کیر", "کیرم", "کیرت", "کیری", "کون", "کونی", "کونت", "جنده", "ننت", "کسکش",
    "سکس", "پورن", "جاکش", "جقی",
    "kir", "kiri", "koon", "koni", "jende", "nanat", "koskesh",
    "fuck", "porn", "sex", "sexy", "pussy", "dick", "cock", "bitch", "whore",
)

# هر جای متنِ به‌هم‌چسبیده — بلند و بی‌ابهام
_PHRASES = (
    "کصننت", "کصننه", "کصننس", "کصمادر", "کصخوار", "کصخار", "خارکص", "خوارکص",
    "کصزنت", "کصعمه", "کصعمت", "کصخواهر", "کصبابا", "کصخاله", "کصآبجی",
    "کسکش", "کصلیس", "کصخل", "کصمغز", "کصشر", "کصشعر", "کصکلک",
    "کیرم", "کیرتو", "کیرخر", "کیرکلفت", "ساک‌کیر", "کیرمو",
    "مادرجنده", "پدرجنده", "ننه‌جنده", "خوارجنده", "جنده‌خانه", "جنده‌بازی",
    "کونکش", "کونده", "کونگشاد", "کونی‌مادر",
    "حرومزاده", "حرامزاده", "ولدزنا", "زنازاده", "بیناموس", "تخم‌حرام",
    "گاییدم", "گاییدی", "میگامت", "میگامش", "بگامت",
    "ننتوگاییدم", "ننتوکردم", "خوارتوگاییدم", "مادرتوگاییدم",
    "مادرتو", "مادرت",
    # فینگلیش
    "kosnanat", "kosnane", "koskesh", "madarjende", "haromzade", "haramzade",
    "gayidam", "kirkhar", "kiram", "kosmadar",
    "kharkos", "fuck", "motherfuck", "pussy", "blowjob", "dildo", "pornhub", "porno",
)

_WORD_RE = re.compile("(?:" + "|".join(sorted({_pattern(w) for w in _WORDS}, key=len, reverse=True)) + ")")
_SPLIT_RE = re.compile("(?:" + "|".join(sorted({_pattern(w) for w in _SPLIT_WORDS}, key=len, reverse=True)) + ")")
_PHRASE_RE = re.compile("|".join(sorted({_pattern(p) for p in _PHRASES}, key=len, reverse=True)))


# «کس» با «س» کلمه‌ی عادی است (هر کس، هیچ کس، بی‌کس = تنها). چون یکدست‌سازی ص/ث
# را «س» می‌کند، «کص»/«کث» و «کس» یکی می‌شوند؛ پس «کس» تنها فقط وقتی فحش است که
# در متن اصلی با ص/ث نوشته شده باشد. «کس ننت» و مانند آن را عبارت‌ها می‌گیرند.
_KAS = "کس"


def _raw_tokens(text: str) -> list[str]:
    """مثل _tokens ولی ص/ث به «س» تبدیل نمی‌شوند (برای تشخیص «کس» عادی)."""
    keep = {ord("ص"): "ص", ord("ث"): "ث"}
    t = _prep(text).translate(keep)
    t = t.translate({k: v for k, v in _CHAR_MAP.items() if k not in keep})
    t = t.replace("ـ", "")
    t = "".join(
        _UNKNOWN_LETTER if (ch not in _KNOWN and ch not in "صث" and unicodedata.category(ch).startswith("L")) else ch
        for ch in t
    )
    return [x for x in re.sub(r"[^\sa-z@صث" + _PERSIAN_LETTERS + "]", "", t).split() if x]


def _is_plain_kas(tok: str, raw: str) -> bool:
    """«کس» / «کسسس» که با «س» نوشته شده (نه ص/ث)."""
    return re.fullmatch(r"ک+س+", tok or "") is not None and not re.search("[صث]", raw or "")


# «کس» با «س» فقط در این همسایگی‌ها معنی «شخص» دارد: بی کس، هیچ کس، هر کس،
# تنها کسی، یه کس… / کس دیگه، کس نیست… در بقیه‌ی جاها («کس عمران»، «کس مامانت»،
# «بکن کس فلانی»، «کس سفید») فحش است. (ربات‌ها ۲۰۲۶-۰۹-۲۸)
_KAS_OK_BEFORE = frozenset({"بی", "هیچ", "هر", "تنها", "یه", "یک", "چه", "همه", "فلان", "اون", "این", "هیچکس", "هیچ‌کس", "واسه", "برای"})
_KAS_OK_AFTER = frozenset({"دیگه", "دیگر", "نیست", "نبود", "ندارم", "نداره", "ندارد", "نمیدونه", "نمی‌دونه", "که", "و", "کار", "وکار"})


def _plain_kas_is_normal(tokens: list[str], i: int) -> bool:
    before = tokens[i - 1] if i > 0 else ""
    after = tokens[i + 1] if i + 1 < len(tokens) else ""
    ok_before = {_clean(w).replace(" ", "") for w in _KAS_OK_BEFORE}
    ok_after = {_clean(w).replace(" ", "") for w in _KAS_OK_AFTER}
    return before in ok_before or after in ok_after


def is_offensive(text: str) -> bool:
    """آیا متن (نام/لقب) فحش جنسی/ناموسی دارد؟"""
    if not text or not text.strip():
        return False
    # نام/لقب هیچ‌وقت این‌قدر بلند نیست؛ سقف جلوی کند شدن regex با ورودی عمدیِ
    # بسیار بلند را می‌گیرد (۶۰۰۰ حرف تک‌تک بدون سقف ~۵۰۰ms بود)
    text = str(text)[:MAX_CHECK_LEN]
    tokens = _tokens(text)
    if not tokens:
        return False
    raws = _raw_tokens(text)
    aligned = len(raws) == len(tokens)
    joined = _with_joined_letters(tokens)
    joined_raw = _with_joined_letters(raws) if aligned else [""] * len(joined)
    for i, (tok, raw) in enumerate(zip(joined, joined_raw)):
        if not _WORD_RE.fullmatch(tok):
            continue
        # «کس» با س فقط وقتی عادی است که کلمه‌ی خودِ متن باشد (نه حرف‌های
        # سرهم‌شده‌ی «ک س») و همسایه‌اش معنی «شخص» بدهد
        if aligned and i < len(tokens) and _is_plain_kas(tok, raw) and _plain_kas_is_normal(tokens, i):
            continue
        return True
    for a, b in zip(tokens, tokens[1:]):
        if min(len(a), len(b)) <= 2 and _SPLIT_RE.fullmatch(a + b):
            return True
    return bool(_PHRASE_RE.search("".join(tokens)))


MAX_CHECK_LEN = 200
PLACEHOLDER_NAME = "کاربر"
REJECT_TEXT = "❌ از به‌کار بردن کلمات توهین‌آمیز و نامناسب خودداری کنید."


def clean_name(name):
    """اسم توهین‌آمیز → «کاربر»؛ وگرنه همان اسم."""
    return PLACEHOLDER_NAME if name and is_offensive(str(name)) else name


@lru_cache(maxsize=20_000)
def _offensive_cached(name: str) -> bool:
    return is_offensive(name)


def clean_display_name(name):
    """مثلِ clean_name ولی با کشِ رم — برای منشن‌ها که روی هر پیام صدا زده می‌شوند."""
    if not name:
        return name
    s = str(name)
    return PLACEHOLDER_NAME if _offensive_cached(s[:MAX_CHECK_LEN]) else name
