"""«قفل وسط بازی» (پورت از روبیکا، ۲۰۲۶-۱۲).

فقط وقتی یک مسابقه‌ی گروهیِ همین گروه در جریان است (ثبت‌نام کامل شده) اثر دارد؛
با «قفل بازی» قدیمی فرق دارد که همیشه روشن است.

  حالت ۱ «قفل وسط بازی»:   فقط ادمین/مالک و بازیکنانِ همان مسابقه چت می‌کنند.
  حالت ۲ «قفل وسط بازی +»: مثلِ ۱، و پیامِ نامربوطِ بازیکنان هم پاک می‌شود («اوه» پاک، «تاس» / «لغو» نه).
  حالت ۳ «قفل وسط بازی -»: وسطِ مسابقه مثلِ ۲؛ و وقتی مسابقه‌ای نیست هم پیامِ نامربوطِ همه
                           (جز ادمین) پاک می‌شود و فقط پیامِ بازی می‌ماند.

در همه‌ی حالت‌ها دعوتِ پیوی («شروع … پیوی») از هر کسی پاک نمی‌شود.
مسیرِ داغ بدونِ کوئری: حالتِ گروه‌ها در رم (چند ردیف) و هر دقیقه تازه می‌شود.
"""
from __future__ import annotations

import re

from asgiref.sync import sync_to_async

from bot import rewards_common as rc

MODE_OFF, MODE_PLAYERS, MODE_STRICT, MODE_ALWAYS = 0, 1, 2, 3
MODE_NAMES = {MODE_OFF: "خاموش", MODE_PLAYERS: "قفل وسط بازی", MODE_STRICT: "قفل وسط بازی +",
              MODE_ALWAYS: "قفل وسط بازی -"}

CMD_ON = {"قفل وسط بازی", "قفل وسط بازی روشن", "قفل وسط بازی فعال"}
CMD_STRICT = {"قفل وسط بازی +", "قفل وسط بازی+", "قفل وسط بازی پلاس", "قفل وسط بازی پلاس روشن"}
CMD_ALWAYS = {"قفل وسط بازی -", "قفل وسط بازی-", "قفل وسط بازی منفی", "قفل وسط بازی دائم", "قفل وسط بازی همیشه"}
CMD_OFF = {"قفل وسط بازی خاموش", "قفل وسط بازی غیرفعال", "خاموش قفل وسط بازی", "قفل وسط بازی پلاس خاموش"}
CMD_STATUS = {"قفل وسط بازی وضعیت", "وضعیت قفل وسط بازی"}

LIVE_GAME_LOCK: dict[int, int] = {}


def mode(chat_id) -> int:
    if not LIVE_GAME_LOCK:
        return 0
    try:
        return int(LIVE_GAME_LOCK.get(int(chat_id), 0) or 0)
    except (TypeError, ValueError):
        return 0


def _set_cache(chat_id, value: int) -> None:
    if value:
        LIVE_GAME_LOCK[int(chat_id)] = int(value)
    else:
        LIVE_GAME_LOCK.pop(int(chat_id), None)


def _load_sync() -> dict[int, int]:
    from account.models import TelegramGroup
    return dict(TelegramGroup.objects.filter(live_game_lock__gt=0, is_active=True)
                .values_list("telegram_chat_id", "live_game_lock"))


async def load(bot=None) -> None:
    rows = await sync_to_async(_load_sync)()
    LIVE_GAME_LOCK.clear()
    LIVE_GAME_LOCK.update({int(k): int(v) for k, v in rows.items()})


def _norm(text) -> str:
    from bot.utils import normalize_numbers
    return " ".join(normalize_numbers(text or "").replace("\u200c", " ").split())


def parse_command(text) -> int | str | None:
    t = _norm(text)
    if t in CMD_OFF:
        return MODE_OFF
    if t in CMD_STRICT:
        return MODE_STRICT
    if t in CMD_ALWAYS:
        return MODE_ALWAYS
    if t in CMD_ON:
        return MODE_PLAYERS
    if t in CMD_STATUS:
        return "status"
    return None


def is_command(text) -> bool:
    return bool(text) and "وسط" in text and parse_command(text) is not None


def live_players(chat_id) -> set | None:
    """بازیکنانِ مسابقه‌ی گروهیِ در جریان؛ None یعنی الان مسابقه‌ای در جریان نیست.

    در جریان = ثبت‌نام کامل شده. وقتی ثبت‌نام هنوز باز است بقیه باید بتوانند وارد شوند."""
    from bot.dice_game import WAITING_ROUNDS, get_game
    game = get_game(chat_id)
    if not game or game.get("status") in ("finished", "cancelled"):
        return None
    if game.get("status") == "waiting" and game.get("awaiting_rounds") and chat_id not in WAITING_ROUNDS:
        return None
    total = int(game.get("total_players") or 0)
    players = [int(p) for p in (game.get("players") or [])][: total or None]
    if not players or (total and len(players) < total):
        return None
    return set(players)


_PV_INVITE = re.compile(r"^(?:شروع\s+.*\s+پیوی|شروع\s+پیوی.*|لغو\s*پیوی)$")


def is_pv_invite(text) -> bool:
    t = _norm(text)
    if not t:
        return False
    if _PV_INVITE.match(t):
        return True
    try:   # «پنالتی 100 پیوی» / «دارت 2 50 پیوی» هم دعوتِ پیوی است
        from bot import game_kinds as _gk
        p = _gk.parse_command(t)
        return bool(p and p.get("action") == "start_pv")
    except Exception:
        return False


def is_game_message(text, *, has_dice: bool = False) -> bool:
    from bot.helpers import is_allowed_under_game_chat_lock
    if is_allowed_under_game_chat_lock(text, has_dice=has_dice):
        return True
    t = _norm(text)
    return t.startswith("لیگ") or t.startswith("رتبه") or t.startswith("تاس ضریبی")


def should_delete(chat_id, user_id, text, *, is_manager: bool, has_dice: bool = False) -> bool:
    m = mode(chat_id)
    if not m or is_manager:
        return False
    if text and is_pv_invite(text):
        return False
    players = live_players(chat_id)
    if not players:
        return m == MODE_ALWAYS and not is_game_message(text, has_dice=has_dice)
    if int(user_id) not in players:
        return True
    if m in (MODE_STRICT, MODE_ALWAYS):
        return not is_game_message(text, has_dice=has_dice)
    return False


def check_message(message) -> bool:
    """از message_filter: این پیام به‌خاطرِ قفلِ وسطِ بازی پاک شود؟ (فقط رم)"""
    chat_id = message.chat.id
    if not mode(chat_id):
        return False
    uid = message.from_user.id
    from bot.cache_manager import is_admin, is_owner
    manager = is_admin(chat_id, uid) or is_owner(chat_id, uid) or rc.is_creator(uid)
    return should_delete(chat_id, uid, message.text or message.caption, is_manager=manager,
                         has_dice=bool(message.dice))


def status_text(m: int) -> str:
    if m == MODE_PLAYERS:
        return ("🔒 <b>قفل وسط بازی روشن شد</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
                "وقتی مسابقه‌ی گروه در جریان است، فقط ادمین‌ها و بازیکنانِ همان مسابقه می‌توانند چت کنند؛ "
                "پیامِ بقیه پاک می‌شود. بعد از تمام شدنِ بازی، گروه مثلِ قبل آزاد است.\n\n"
                "📨 دعوت پیوی (<code>شروع 2 200 پیوی</code>) وسط بازی هم آزاد است.\n"
                "➕ سخت‌گیرانه‌تر: <code>قفل وسط بازی +</code>\n"
                "خاموش کردن: <code>قفل وسط بازی خاموش</code>")
    if m == MODE_STRICT:
        return ("🔒 <b>قفل وسط بازی + روشن شد</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
                "وقتی مسابقه‌ی گروه در جریان است فقط ادمین‌ها و بازیکنان پیام می‌دهند، و از بازیکنان هم "
                "فقط پیام‌های بازی (تاس، عدد، لغو، …) می‌ماند؛ بقیه پاک می‌شود.\n\n"
                "📨 دعوت پیوی (<code>شروع 2 200 پیوی</code>) وسط بازی هم آزاد است.\n"
                "خاموش کردن: <code>قفل وسط بازی خاموش</code>")
    if m == MODE_ALWAYS:
        return ("🔒 <b>قفل وسط بازی - روشن شد</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
                "همیشه فقط پیام‌های بازی (تاس، عدد شرط، شروع، لغو، لیگ، …) می‌ماند؛ "
                "حتی وقتی مسابقه‌ای در جریان نیست، پیامِ نامربوط پاک می‌شود. "
                "وسطِ مسابقه هم فقط ادمین‌ها و بازیکنان پیام می‌دهند.\n\n"
                "📨 دعوت پیوی (<code>شروع 2 200 پیوی</code>) همیشه آزاد است.\n"
                "خاموش کردن: <code>قفل وسط بازی خاموش</code>")
    return "🔓 قفل وسط بازی خاموش شد."


async def handle(message) -> bool:
    new_mode = parse_command(message.text)
    if new_mode is None:
        return False
    cid, uid = int(message.chat.id), int(message.from_user.id)
    if not await rc.is_admin_or_owner(cid, uid):
        return True
    cur = mode(cid)
    if new_mode == "status":
        await rc.reply(message, f"🔒 قفل وسط بازی: <b>{MODE_NAMES.get(cur, 'خاموش')}</b>\n\n"
                                "حالت‌ها: <code>قفل وسط بازی</code> · <code>قفل وسط بازی +</code> · "
                                "<code>قفل وسط بازی -</code> · <code>قفل وسط بازی خاموش</code>")
        return True
    if cur == new_mode:
        await rc.reply(message, f"ℹ️ «{MODE_NAMES[new_mode]}» از قبل همین حالت است.")
        return True
    n = await sync_to_async(rc.group_update_sync)(cid, live_game_lock=int(new_mode))
    if not n:
        await rc.reply(message, "⚠️ این گروه هنوز ثبت نشده؛ یک بار «همگام‌سازی» بزنید.")
        return True
    _set_cache(cid, int(new_mode))
    await rc.reply(message, status_text(int(new_mode)))
    return True
