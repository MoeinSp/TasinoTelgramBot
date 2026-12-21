"""ثبتِ «دلیل» در گزارش برای مسابقه‌های گروهیِ شرطی که بدونِ نتیجه بسته می‌شوند (پورت از روبیکا).

در مسابقه‌ی گروهی ورودی فقط در پایانِ بازی کسر می‌شود. پس وقتی مسابقه‌ی شرطی
  • توسطِ ادمین لغو شود («لغو» / «لغو بازی ها»)، یا
  • آن‌قدر بماند که خودش منقضی شود (ثبت‌نام ۱۰ دقیقه، بازی ۱۵ دقیقه بدونِ پرتاب)
هیچ ردّی در «گزارش» بازیکنان نبود. حالا برای هر بازیکن یک ردیفِ «بدون مبلغ» (type=game_note)
با دلیل نوشته می‌شود. به موجودیِ کسی دست نمی‌زند.

مسابقه‌های شرطیِ زنده در رم نگه داشته می‌شوند و هر دقیقه نگاه می‌شود کدام بدونِ پایانِ عادی
(send_final_results → untrack) ناپدید یا منقضی شده است.
"""
from __future__ import annotations

import logging
import secrets
import time

from asgiref.sync import sync_to_async

logger = logging.getLogger(__name__)

NOTE_TYPE = "game_note"
MISSES_BEFORE_EXPIRED = 2
MAX_TRACKED = 5000

REASON_CANCELLED = "مسابقه گروهی توسط ادمین لغو شد"
REASON_EXPIRED_PLAYING = "مسابقه گروهی تمام نشد و به‌خاطر گذشت زمان بسته شد"
REASON_EXPIRED_LOBBY = "ثبت‌نام مسابقه گروهی کامل نشد و به‌خاطر گذشت زمان بسته شد"

_live: dict[int, dict] = {}


def is_bet_game(game) -> bool:
    return bool(game and game.get("has_bet") and int(game.get("bet_amount") or 0) > 0)


def _snapshot(game: dict, token: str) -> dict:
    return {"token": token, "players": [int(p) for p in (game.get("players") or [])][: int(game.get("total_players") or 0) or None],
            "bet": int(game.get("bet_amount") or 0), "status": game.get("status") or "waiting", "misses": 0}


def track(chat_id, game) -> None:
    try:
        if not is_bet_game(game):
            return
        if len(_live) >= MAX_TRACKED:
            _live.clear()
        token = secrets.token_hex(4)
        game["_note_id"] = token
        _live[int(chat_id)] = _snapshot(game, token)
    except Exception:
        logger.exception("game notes: track failed")


def untrack(chat_id) -> None:
    """پایانِ عادی (اعلامِ نتیجه) یا لغوِ ثبت‌شده."""
    try:
        _live.pop(int(chat_id), None)
    except Exception:
        pass


def note_text(reason: str, bet: int) -> str:
    return f"{reason} — مبلغی کسر نشد · ورودی {int(bet):,} سکه"


def write_notes_sync(chat_id: int, players, reason: str, bet: int) -> int:
    from account.models import TelegramGroupMember, WalletTransaction
    ids = list(dict.fromkeys(int(p) for p in (players or [])))
    if not ids:
        return 0
    balances = dict(TelegramGroupMember.objects.filter(telegram_chat_id=chat_id, telegram_user_id__in=ids)
                    .values_list("telegram_user_id", "point"))
    text = note_text(reason, bet)
    WalletTransaction.objects.bulk_create([
        WalletTransaction(telegram_chat_id=chat_id, telegram_user_id=uid, type=NOTE_TYPE, amount=0,
                          balance_after=int(balances.get(uid) or 0), description=text)
        for uid in ids])
    return len(ids)


async def note_cancelled(chat_id, game, reason: str = REASON_CANCELLED) -> None:
    """قبل از پاک شدنِ بازی صدا زده می‌شود."""
    untrack(chat_id)
    try:
        if not is_bet_game(game):
            return
        snap = _snapshot(game, "")
        await sync_to_async(write_notes_sync)(int(chat_id), snap["players"], reason, snap["bet"])
    except Exception:
        logger.exception("game notes: cancel note failed chat=%s", chat_id)


def _settling(cid: int) -> bool:
    from django.core.cache import cache
    from bot.dice_game import _FINALIZE_GUARD
    return cid in _FINALIZE_GUARD or bool(cache.get(f"dice_finalizing_{cid}")
                                          or cache.get(f"dice_waiting_finalize_{cid}"))


async def sweep(bot=None) -> int:
    from bot.dice_game import ACTIVE_GAMES
    expired = 0
    now = time.time()
    for cid in list(_live):
        rec = _live.get(cid)
        if rec is None:
            continue
        try:
            game = ACTIVE_GAMES.get(cid)
            same = bool(game) and game.get("_note_id") == rec["token"]
            if game and not same:
                _live.pop(cid, None)           # مسابقه‌ی دیگری جایش ساخته شده
                continue
            if same and not (game.get("expires_at") and now > float(game["expires_at"])):
                if is_bet_game(game):
                    _live[cid] = {**_snapshot(game, rec["token"]), "misses": 0}
                else:
                    _live.pop(cid, None)
                continue
            if _settling(cid):
                continue
            rec["misses"] += 1
            if rec["misses"] < MISSES_BEFORE_EXPIRED:
                continue
            _live.pop(cid, None)
            reason = REASON_EXPIRED_PLAYING if rec["status"] == "playing" else REASON_EXPIRED_LOBBY
            if rec["players"]:
                await sync_to_async(write_notes_sync)(cid, rec["players"], reason, rec["bet"])
                expired += 1
        except Exception:
            logger.exception("game notes: sweep failed chat=%s", cid)
    return expired
