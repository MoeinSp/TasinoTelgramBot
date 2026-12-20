from aiogram import Dispatcher

from bot.handlers.private import router as private_router
from bot.handlers.button_emoji_panel import router as button_emoji_router
from bot.group_menu import router as group_menu_router
from bot.group_inline import router as group_inline_router
from bot.slash_commands import router as slash_commands_router
from bot.handlers.panel import router as panel_router
from bot.handlers.vip import router as vip_router
from bot.handlers.games import router as games_router
from bot.handlers.main_group import router as main_group_router
from bot.handlers.admin import router as admin_router
from bot.handlers.group import router as group_router
from bot.handlers.message_filter import router as filter_router
from bot.handlers.group_lifecycle import router as group_lifecycle_router
from bot.middleware import (
    MessageTrackingMiddleware, RequiredJoinMiddleware,
    PrivateUserSyncMiddleware, GlobalBotOffMiddleware,
    GroupRequiredJoinMiddleware, MuteEnforcementMiddleware,
    DjangoConnectionMiddleware,
)


def setup_routers(dp: Dispatcher):
    # بستن اتصال‌های کهنه‌ی دیتابیس دورِ هر آپدیت (رفع «connection already closed»)
    dp.update.outer_middleware(DjangoConnectionMiddleware())

    # outer middleware: دقیقاً یک بار به ازای هر پیام اجرا می‌شه
    # (inner middleware با skip() در روتر فیلتر، دو بار اجرا می‌شد و آمار دوبرابر ثبت می‌شد)
    dp.message.outer_middleware(MuteEnforcementMiddleware())
    dp.message.outer_middleware(MessageTrackingMiddleware())
    dp.message.outer_middleware(GlobalBotOffMiddleware())
    dp.callback_query.outer_middleware(GlobalBotOffMiddleware())
    dp.message.outer_middleware(PrivateUserSyncMiddleware())
    dp.callback_query.outer_middleware(PrivateUserSyncMiddleware())
    join_mw = RequiredJoinMiddleware()
    dp.message.outer_middleware(join_mw)
    dp.callback_query.outer_middleware(join_mw)
    dp.message.outer_middleware(GroupRequiredJoinMiddleware())

    dp.include_router(button_emoji_router)  # پنل ایموجی دکمه‌ها (پیوی مالک) — قبل از private
    dp.include_router(private_router)
    dp.include_router(panel_router)   # callback پنل — گروه و پیوی
    dp.include_router(group_lifecycle_router)  # افزودن به گروه / ارتقا به ادمین
    dp.include_router(group_menu_router)  # منوی کاربریِ گروه (Reply + inline) — قبل از فیلتر/بازی
    dp.include_router(group_inline_router)  # callbackهای دکمه‌های زمینه‌ای (gi:*) — موجودی/بازی
    dp.include_router(slash_commands_router)  # اسلش‌کامندهای BotFather → هندلرهای موجود
    # فیلترها باید قبل از بقیه اجرا بشن؛ پیام سالم با skip() به هندلرهای بعدی می‌رسه
    dp.include_router(filter_router)
    dp.include_router(vip_router)
    dp.include_router(games_router)
    dp.include_router(main_group_router)
    dp.include_router(admin_router)
    dp.include_router(group_router)
