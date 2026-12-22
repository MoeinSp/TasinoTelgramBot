"""تست‌های ارتقای تلگرامیِ جوایز: پنلِ دکمه‌ای، کوئیزِ ادیت‌شونده، کارت/جدولِ لول."""
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from django.test import TestCase, override_settings

from account.models import ActivityProfile, QuizRound, TelegramGroup

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CID = -1009990001


@override_settings(CACHES=LOCMEM)
class RewardsPanelTests(TestCase):
    def setUp(self):
        TelegramGroup.objects.create(telegram_chat_id=CID, name="G")

    def test_step_ladder(self):
        from bot.rewards_panel import step
        lad = (1, 2, 5, 10)
        self.assertEqual(step(2, lad, "+"), 5)
        self.assertEqual(step(2, lad, "-"), 1)
        self.assertEqual(step(3, lad, "+"), 5)      # بیرونِ پله‌ها
        self.assertEqual(step(3, lad, "-"), 2)
        self.assertEqual(step(10, lad, "+"), 10)    # سقف
        self.assertEqual(step(1, lad, "-"), 1)

    def test_keyboard_callback_data_fits(self):
        from bot import rewards_panel as rp
        row = rp._values_sync(CID)
        kb = rp.panel_kb(row)
        for r in kb.inline_keyboard:
            for b in r:
                self.assertLessEqual(len((b.callback_data or "").encode()), 64)
        self.assertIn("جوایز و سرگرمی", rp.panel_text(row))

    async def test_non_owner_cannot_change(self):
        from bot import rewards_panel as rp
        with patch("bot.rewards_common.is_owner", AsyncMock(return_value=False)):
            changed, toast = await rp.apply_action("rwt_quiz", CID, 5)
        self.assertFalse(changed)
        self.assertIn("مالک", toast)

    async def test_owner_toggles_and_steps(self):
        from bot import rewards_panel as rp
        with patch("bot.rewards_common.is_owner", AsyncMock(return_value=True)), \
                patch("bot.rewards_panel._after_change", AsyncMock()):
            ok, _ = await rp.apply_action("rwt_all_on", CID, 5)
            self.assertTrue(ok)
            g = await TelegramGroup.objects.aget(telegram_chat_id=CID)
            self.assertTrue(all([g.activity_coins_enabled, g.quiz_enabled, g.pets_enabled,
                                 g.daily_reward_enabled, g.quests_enabled]))
            self.assertFalse(g.roulette_enabled)   # گردونه جداست
            ok, _ = await rp.apply_action("rwt_quiz", CID, 5)
            g = await TelegramGroup.objects.aget(telegram_chat_id=CID)
            self.assertTrue(ok)
            self.assertFalse(g.quiz_enabled)
            before = g.quiz_per_day
            ok, _ = await rp.apply_action("rwn_qn_+", CID, 5)
            g = await TelegramGroup.objects.aget(telegram_chat_id=CID)
            self.assertEqual(g.quiz_per_day, min(4, before + 1))

    async def test_wheel_needs_bot_creator(self):
        from bot import rewards_panel as rp
        with patch("bot.rewards_common.is_owner", AsyncMock(return_value=True)), \
                patch("bot.roulette.can_manage", return_value=False):
            ok, toast = await rp.apply_action("rwt_wheel", CID, 5)
        self.assertFalse(ok)
        self.assertIn("سازنده", toast)

    def test_values_include_daily_cap(self):
        from bot import rewards_panel as rp
        self.assertIn("activity_daily_cap", rp._values_sync(CID))


@override_settings(CACHES=LOCMEM)
class QuizEditTests(TestCase):
    def setUp(self):
        TelegramGroup.objects.create(telegram_chat_id=CID, name="G")

    def test_hint(self):
        from bot.activity_rewards import quiz_hint
        self.assertIn("2 رقمی", quiz_hint("42"))
        h = quiz_hint("پاریس")
        self.assertIn("«پ»", h)
        self.assertIn("5 حرف", h)

    async def test_hint_then_expire_edits_same_message(self):
        from bot import activity_rewards as ar
        now = time.time()
        expires = now + 10
        r = await QuizRound.objects.acreate(
            telegram_chat_id=CID, day_key="2026-12-22", slot=1, question="پایتخت فرانسه کجاست؟",
            answers="پاریس", prize=5, message_id="77",
            expires_at=datetime.fromtimestamp(expires, timezone.utc))
        ar._ACTIVE_QUIZ.clear()
        ar._ACTIVE_QUIZ[CID] = ar._quiz_entry(r.id, "پاریس", 5, expires, 77, r.question)
        bot = SimpleNamespace(edit_message_text=AsyncMock(), delete_message=AsyncMock(),
                              send_message=AsyncMock())
        with patch.object(ar, "refresh", AsyncMock()):
            await ar.quiz_tick(bot, now=expires - 1)                     # نیمه‌ی وقت گذشته → راهنما
            self.assertEqual(bot.edit_message_text.await_count, 1)
            self.assertIn("راهنما", bot.edit_message_text.await_args.kwargs["text"])
            await ar.quiz_tick(bot, now=expires + 1)                     # پایانِ وقت → جواب روی همان پیام
            self.assertEqual(bot.edit_message_text.await_count, 2)
            self.assertIn("پاریس", bot.edit_message_text.await_args.kwargs["text"])
            bot.delete_message.assert_not_awaited()                     # هنوز در مهلتِ نمایش
            ar._UNDELETED[0] = True
            await ar.quiz_tick(bot, now=expires + ar.QUIZ_REVEAL_SECONDS + 1)
            bot.delete_message.assert_awaited_once()
        await r.arefresh_from_db()
        self.assertEqual(r.status, "expired")
        self.assertNotIn(CID, ar._ACTIVE_QUIZ)
        bot.send_message.assert_not_awaited()                           # پیامِ تازه‌ای نرفت

    def test_escape_in_texts(self):
        from bot.activity_rewards import quiz_expired_text, quiz_solved_text
        self.assertIn("&lt;b&gt;", quiz_expired_text("<b>?", "x"))
        self.assertIn("&lt;x&gt;", quiz_solved_text("q", "<x>", "tag", 3, 5))


@override_settings(CACHES=LOCMEM)
class LevelBoardTests(TestCase):
    def setUp(self):
        TelegramGroup.objects.create(telegram_chat_id=CID, name="G", activity_coins_enabled=True)
        for i in range(1, 24):
            ActivityProfile.objects.create(telegram_chat_id=CID, telegram_user_id=i, earned_total=i * 10)

    def test_rank(self):
        from bot.activity_rewards import _rank_sync
        self.assertEqual(_rank_sync(CID, 23), (1, 23))
        self.assertEqual(_rank_sync(CID, 1), (23, 23))
        self.assertEqual(_rank_sync(CID, 999), (0, 23))

    async def test_top_pages(self):
        from bot import activity_rewards as ar
        fake = AsyncMock(side_effect=lambda bot, cid, ids, **k: {int(u): f"u{u}" for u in ids})
        with patch("bot.rewards_common.mentions", fake):
            text, kb = await ar.level_top_payload(None, CID, 5, 0)
            self.assertIn("🥇 u23", text)
            self.assertIn("رتبه‌ی شما: 19 از 23", text)
            datas = [b.callback_data for r in kb.inline_keyboard for b in r]
            self.assertIn("lv:5:top:1", datas)
            self.assertNotIn("lv:5:top:-1", datas)
            text, kb = await ar.level_top_payload(None, CID, 5, 2)
            self.assertIn("21. u3", text)
            datas = [b.callback_data for r in kb.inline_keyboard for b in r]
            self.assertNotIn("lv:5:top:3", datas)                          # صفحه‌ی آخر
            self.assertIn("lv:5:top:1", datas)

    async def test_callback_only_for_requester(self):
        from bot import activity_rewards as ar
        cb = SimpleNamespace(data="lv:5:top:0", from_user=SimpleNamespace(id=6),
                             message=SimpleNamespace(chat=SimpleNamespace(id=CID), message_id=1),
                             answer=AsyncMock(), bot=None)
        await ar.handle_callback(cb)
        self.assertIn("مالِ شما نیست", cb.answer.await_args.args[0])
