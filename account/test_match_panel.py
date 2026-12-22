"""تست‌های پنلِ «قوانین مسابقه» و باز شدنِ همه‌ی صفحه‌های پنل."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from django.test import TestCase, override_settings

from account.models import TelegramGroup

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CID = -1009990002


def _datas(kb):
    return [b.callback_data for r in kb.inline_keyboard for b in r]


@override_settings(CACHES=LOCMEM)
class MatchPanelTests(TestCase):
    def setUp(self):
        from bot import game_kinds as gk, game_min_bet, live_game_lock, multiplier_dice, owner_privacy
        TelegramGroup.objects.create(telegram_chat_id=CID, name="G")
        # کش‌های رم بینِ تست‌ها مشترک‌اند → قبل و بعد پاک شوند
        for p in (patch.dict(gk._ENABLED_RAM), patch.dict(gk._TIES_RAM)):
            p.start()
            self.addCleanup(p.stop)

        def reset():
            game_min_bet._cache.clear()
            live_game_lock.LIVE_GAME_LOCK.pop(CID, None)
            multiplier_dice._CFG.pop(CID, None)
            owner_privacy._HIDDEN.discard(CID)
        reset()
        self.addCleanup(reset)

    async def _group(self):
        return await TelegramGroup.objects.aget(telegram_chat_id=CID)

    def test_every_static_page_opens(self):
        from bot.group_help import PAGES
        from bot.panel_keyboards import _CAT_TEXTS, _STATIC_KB, get_static_panel, is_live_page
        for code in set(PAGES) | set(_STATIC_KB) | set(_CAT_TEXTS):
            if is_live_page(code):
                continue
            with self.subTest(code=code):
                get_static_panel(code)

    async def test_owner_changes(self):
        from bot import live_game_lock, match_panel as mp, owner_privacy
        with patch("bot.rewards_common.is_owner", AsyncMock(return_value=True)), \
                patch("bot.rewards_common.is_admin_or_owner", AsyncMock(return_value=True)):
            self.assertTrue((await mp.apply_action("mn_g_+", CID, 5))[0])
            self.assertTrue((await mp.apply_action("mn_p_+", CID, 5))[0])
            self.assertTrue((await mp.apply_action("mt_mult", CID, 5))[0])
            self.assertTrue((await mp.apply_action("mt_owner", CID, 5))[0])
            g = await self._group()
            self.assertEqual((g.min_group_bet, g.min_pv_bet), (5, 5))
            self.assertTrue(g.pv_multiplier_dice_enabled and g.owner_hidden)
            self.assertTrue(owner_privacy.is_hidden(CID))
            seen = []
            for _ in range(4):
                await mp.apply_action("mt_lock", CID, 5)
                seen.append(live_game_lock.mode(CID))
            self.assertEqual(len(set(seen)), 4)
            self.assertEqual(seen[-1], 0)
            self.assertTrue((await mp.apply_action("mn_g_-", CID, 5))[0])
            self.assertEqual((await self._group()).min_group_bet, 0)

    async def test_custom_value_above_ladder_never_drops_on_plus(self):
        from bot import match_panel as mp, rewards_panel as rp
        await TelegramGroup.objects.filter(telegram_chat_id=CID).aupdate(min_group_bet=50000, quiz_prize=90000)
        with patch("bot.rewards_common.is_owner", AsyncMock(return_value=True)):
            self.assertFalse((await mp.apply_action("mn_g_+", CID, 5))[0])
            self.assertFalse((await rp.apply_action("rwn_qp_+", CID, 5))[0])
        g = await self._group()
        self.assertEqual((g.min_group_bet, g.quiz_prize), (50000, 90000))

    async def test_admin_can_only_lock(self):
        from bot import match_panel as mp
        with patch("bot.rewards_common.is_owner", AsyncMock(return_value=False)), \
                patch("bot.rewards_common.is_admin_or_owner", AsyncMock(return_value=True)):
            self.assertTrue((await mp.apply_action("mt_lock", CID, 5))[0])
            for a in ("mn_g_+", "mn_p_+", "mt_mult", "mt_owner"):
                self.assertFalse((await mp.apply_action(a, CID, 5))[0], a)

    async def test_global_kinds_creator_only(self):
        from bot import game_kinds as gk, match_panel as mp
        with patch("bot.rewards_common.is_owner", AsyncMock(return_value=True)), \
                patch("bot.rewards_common.is_creator", return_value=False):
            self.assertFalse((await mp.apply_action("mk_dart", CID, 5))[0])
            self.assertFalse((await mp.apply_action("mk_ties", CID, 5))[0])
            _t, kb = await mp.render(CID, 5)
            self.assertNotIn("p:kinds", _datas(kb))
        with patch("bot.rewards_common.is_creator", return_value=True):
            before = gk.is_enabled("dart")
            self.assertTrue((await mp.apply_action("mk_dart", CID, 5))[0])
            self.assertNotEqual(gk.is_enabled("dart"), before)
            self.assertFalse((await mp.apply_action("mk_dice", CID, 5))[0])
            _t, kb = await mp.render(CID, 5)
            self.assertIn("p:kinds", _datas(kb))
        self.assertTrue(all(len(d.encode()) <= 64 for d in _datas(mp.render_kinds()[1])))

    async def test_through_panel_handlers(self):
        """خودِ هندلرهای پنل: p:match باز می‌شود و cmd:mn_g_+ همان پیام را ادیت می‌کند."""
        from bot.constants import CREATOR_USER_ID
        from bot.handlers import panel
        msg = SimpleNamespace(chat=SimpleNamespace(id=CID, type="supergroup"), message_id=1, edit_text=AsyncMock())

        def call(data):
            return SimpleNamespace(data=data, from_user=SimpleNamespace(id=CREATOR_USER_ID),
                                   message=msg, answer=AsyncMock(), bot=None)
        for page in ("p:match", "p:kinds", "p:rewards", "p:game", "p:4.4", "p:7", "p:6.1"):
            msg.edit_text.reset_mock()
            await panel.cb_panel(call(page))
            msg.edit_text.assert_awaited_once()
        msg.edit_text.reset_mock()
        await panel.cb_cmd(call("cmd:mn_g_+"), None)
        self.assertIn("حداقل مسابقه‌ی گروهی: 5", msg.edit_text.await_args.args[0])
