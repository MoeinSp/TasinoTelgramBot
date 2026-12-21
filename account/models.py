from django.db import models
from django.utils import timezone


def default_locks():
    return {
        "link": True,
        "forward": True,
        "username": True,
        "gif": False,
        "photo": False,
        "media": False,
        "bad_words": True,
        "edit_message": False,
        "fun_text": False,
        "sticker": False,
        "voice": False,
        "video": False,
        "video_note": False,
        "audio": False,
        "document": False,
        "contact": False,
        "location": False,
        "poll": False,
        "via_bot": False,
        "game": False,
    }


def default_commands():
    return [
        "جوک",
        "فال",
        "دانستنی",
        "فکت",
        "سخن",
        "معما",
        "دو راهی",
        "چالش",
        "شخصیت",

        "تاس",
        "بسکتبال",
        "پنالتی",
        "بولینگ",
        "سنگ کاغذ قیچی",
        "دارت",
        "شانس",
        "سکه",
        "اسلات",
        "بازی",
    ]


class TelegramGroup(models.Model):

    telegram_chat_id = models.BigIntegerField(
        unique=True,
        verbose_name="شناسه گروه تلگرام"
    )

    theme = models.IntegerField(
        default=1,
        verbose_name="تم"
    )

    max_warnings = models.IntegerField(
        default=3,
        verbose_name="حداکثر اخطار"
    )

    name = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        verbose_name="نام گروه"
    )

    off = models.BooleanField(
        default=False,
        verbose_name="خاموش بودن ربات"
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="تاریخ ایجاد"
    )

    group_lock = models.BooleanField(
        default=False,
        verbose_name="قفل کلی گروه"
    )

    dice_option = models.BooleanField(
        default=True,
        verbose_name="تاس متوالی"
    )

    dice_turn_limit = models.PositiveIntegerField(
        default=0,
        verbose_name="محدودیت تعداد نوبت تاس",
        help_text="۰ = بدون محدودیت. مثلاً ۲ یعنی همه تاس‌ها باید در دقیقاً ۲ نوبت ریخته شوند.",
    )

    warning_enabled = models.BooleanField(
        default=True,
        verbose_name="اخطار خودکار"
    )
    quiet_extra = models.BooleanField(
        default=False,
        verbose_name="کم پیام",
        help_text="با روشن بودن، پیام‌های تکراری مثل «توی این بازی نیستی» و «قابلیت غیرفعال» ارسال نمی‌شوند.",
    )

    game_chat_lock = models.BooleanField(
        default=False,
        verbose_name="قفل بازی",
        help_text="فقط پیام‌های بازی و پیشنهاد شرط (عدد / شروع …) مجاز؛ بقیه پاک می‌شود. ادمین و ویژه معاف‌اند.",
    )

    transfer_enabled = models.BooleanField(
        default=True,
        verbose_name="انتقال موجودی",
        help_text="اگر خاموش باشد، دستور انتقال موجودی در گروه کار نمی‌کند.",
    )

    # ═══ پورت از باتِ روبیکا (۲۰۲۶-۱۲) ═══════════════════════════════════════
    # سیستم جوایز گروه — bot/activity_rewards.py · bot/daily_rewards.py · bot/battle_pets.py
    activity_coins_enabled = models.BooleanField(
        default=False, verbose_name="سکه فعالیت",
        help_text="هر چند پیامِ شمرده‌شده یک جایزه‌ی سکه به کیف‌پول همان گروه.",
    )
    activity_coin_amount = models.PositiveIntegerField(default=1, verbose_name="مقدار سکه فعالیت")
    activity_every = models.PositiveIntegerField(default=20, verbose_name="سکه فعالیت: هر چند پیام")
    activity_daily_cap = models.PositiveIntegerField(default=10, verbose_name="سقف روزانه سکه فعالیت")
    quiz_enabled = models.BooleanField(
        default=False, verbose_name="کوئیز رندوم",
        help_text="کوئیزِ تصادفی در گروه؛ اولین جوابِ درست جایزه می‌گیرد.",
    )
    quiz_prize = models.PositiveIntegerField(default=5, verbose_name="جایزه کوئیز")
    quiz_per_day = models.PositiveSmallIntegerField(default=4, verbose_name="تعداد کوئیز در ساعت")
    pets_enabled = models.BooleanField(default=False, verbose_name="پت جنگی و دوئل")
    pet_price_percent = models.PositiveSmallIntegerField(default=100, verbose_name="درصد قیمت فروشگاه پت")
    daily_reward_enabled = models.BooleanField(
        default=False, verbose_name="جایزه روزانه",
        help_text="هر ۲۴ ساعت یک بار سکه از کیف‌پول؛ زنجیره‌ی ۷ روزه.",
    )
    daily_reward_amount = models.PositiveIntegerField(default=10, verbose_name="مقدار پایه جایزه روزانه")
    quests_enabled = models.BooleanField(default=False, verbose_name="ماموریت روزانه")
    quest_prize = models.PositiveIntegerField(default=3, verbose_name="جایزه هر ماموریت")

    # گردونه — bot/roulette.py
    roulette_enabled = models.BooleanField(default=False, verbose_name="گردونه روزانه")
    roulette_wheels = models.JSONField(
        default=dict, blank=True, verbose_name="تنظیم گردونه‌ها",
        help_text='مثل {"1": {"min_wager": 15000, "prize_min": 100, "prize_max": 400}}؛ گردونه‌ای که نیست = پیش‌فرض.',
    )

    # تاس ضریبی پیوی — bot/multiplier_dice.py
    pv_multiplier_dice_enabled = models.BooleanField(default=False, verbose_name="تاس ضریبی پیوی")
    pv_multiplier_min_bet = models.BigIntegerField(default=10, verbose_name="حداقل مبلغ تاس ضریبی")
    pv_multiplier_max_bet = models.BigIntegerField(default=10000, verbose_name="حداکثر مبلغ تاس ضریبی")
    pv_multiplier_fee_percent = models.PositiveIntegerField(default=10, verbose_name="کارمزد تاس ضریبی (٪)")
    pv_multiplier_max_rounds = models.PositiveIntegerField(default=5, verbose_name="حداکثر راند تاس ضریبی")

    # لیگ فصلی — bot/league.py
    league_board_count = models.PositiveSmallIntegerField(
        default=10, verbose_name="تعداد نمایش جدول لیگ", help_text="۱ تا ۱۰",
    )
    league_season_days = models.PositiveSmallIntegerField(
        default=0, verbose_name="مدت فصل لیگ (روز)",
        help_text="۰ = هفتگی (شنبه تا جمعه). ۱ تا ۹۰ = فصل دلخواه که از «شروع فصل فعلی» حساب و تکرار می‌شود.",
    )
    league_season_anchor = models.DateTimeField(
        null=True, blank=True, verbose_name="شروع فصل فعلی لیگ",
        help_text="فقط برای فصل دلخواه؛ ربات بعد از پایان هر فصل خودش جلو می‌برد.",
    )
    league_tier_prizes = models.JSONField(
        default=dict, blank=True, verbose_name="جایزه‌ی دلخواه پله‌های لیگ",
        help_text='مثل {"1": 100, "5": 2000}؛ پله‌ای که نیست = جایزه‌ی پیش‌فرض. ۰ = بدون جایزه.',
    )

    # بقیه
    min_group_bet = models.PositiveIntegerField(
        default=0, verbose_name="حداقل مبلغ بازی گروهی",
        help_text="۰ = فقط حداقل سراسری. بازی گروهی زیر این مبلغ یا رایگان شروع نمی‌شود.",
    )
    owner_hidden = models.BooleanField(
        default=False, verbose_name="مخفی بودن مالک در گروه",
        help_text="با «مالک خاموش»: ربات در گروه نشان نمی‌دهد مالک کیست.",
    )
    live_game_lock = models.PositiveSmallIntegerField(
        default=0,
        choices=((0, "خاموش"), (1, "قفل وسط بازی"), (2, "قفل وسط بازی +"), (3, "قفل وسط بازی -")),
        verbose_name="قفل وسط بازی",
        help_text="فقط وقتی مسابقه‌ی گروه در جریان است: ۱ = فقط ادمین و بازیکنان چت کنند؛ "
                  "۲ = از بازیکنان هم فقط پیام بازی بماند؛ ۳ = مثل ۲ و بیرون از مسابقه هم پیام نامربوط پاک.",
    )
    admin_blocked = models.BooleanField(
        default=False, db_index=True, verbose_name="مسدود توسط مدیریت",
        help_text="ربات در این گروه و در پیوی با شناسه‌ی این گروه کار نمی‌کند؛ داده‌ها حفظ می‌شود (bot/group_block.py).",
    )
    admin_block_note = models.CharField(max_length=300, blank=True, default="", verbose_name="دلیل مسدودی")

    league_enabled = models.BooleanField(
        default=False,
        verbose_name="لیگ شرط",
        help_text="اگر روشن باشد، حجم شرط کاربران در لیگ ثبت و جوایز پله‌ای پرداخت می‌شود.",
    )

    pv_start_enabled = models.BooleanField(
        default=False,
        verbose_name="شروع پیوی",
        help_text="اجازه شروع مسابقه تاس دونفره در پیوی ربات.",
    )
    pv_start_off_reason = models.CharField(
        max_length=300,
        blank=True,
        default="",
        verbose_name="دلیل خاموش بودن شروع پیوی",
    )
    pv_soft_timeout = models.BooleanField(
        default=False,
        verbose_name="باخت پیوی خاموش",
        help_text="اگر روشن باشد، تاخیر در تاس‌تعیین/انتخاب راند/قبل از اولین تاس بازی اصلی باعث باخت نمی‌شود (بازی لغو می‌شود).",
    )
    pv_chat_enabled = models.BooleanField(
        default=True,
        verbose_name="چت پیوی",
        help_text="اگر خاموش باشد، چت/واکنش داخل بازی پیوی برای اعضای گروه غیرفعال است.",
    )
    prize_stat_games = models.PositiveIntegerField(
        default=0,
        verbose_name="جایزه آمار تعداد",
        help_text="جایزه نفر اول پربازی‌ترین در آمار روزانه (۰ = بدون جایزه).",
    )
    prize_stat_max_bet = models.PositiveIntegerField(
        default=0,
        verbose_name="جایزه آمار بیشترین شرط",
        help_text="جایزه بیشترین شرط یک‌بازی در آمار روزانه (۰ = بدون جایزه).",
    )
    prize_week_1 = models.PositiveIntegerField(
        default=0,
        verbose_name="جایزه لیگ رتبه ۱",
    )
    prize_week_2 = models.PositiveIntegerField(
        default=0,
        verbose_name="جایزه لیگ رتبه ۲",
    )
    prize_week_3 = models.PositiveIntegerField(
        default=0,
        verbose_name="جایزه لیگ رتبه ۳",
    )
    league_board_theme = models.PositiveSmallIntegerField(
        default=1,
        verbose_name="تم جدول لیگ",
        help_text="شماره تم نمایش جدول لیگ (۱ تا ۱۰).",
    )

    is_speaker_enabled = models.BooleanField(
        default=False,
        verbose_name="اسپیکر فعال"
    )

    locks = models.JSONField(
        default=default_locks,
        verbose_name="قفل‌های گروه"
    )

    enabled_commands = models.JSONField(
        default=default_commands,
        verbose_name="دستورات فعال گروه"
    )

    is_active = models.BooleanField(
        default=True,
        verbose_name="فعال بودن گروه"
    )

    subscription_until = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="تاریخ انقضا"
    )

    ad_enabled = models.BooleanField(
        default=True,
        verbose_name="دریافت تبلیغات"
    )

    ad_disabled_until = models.DateTimeField(
        null=True,
        blank=True
    )

    fee_percent = models.IntegerField(
        default=10,
        verbose_name="درصد کارمزد"
    )

    fee_hidden = models.BooleanField(
        default=False,
        verbose_name="مخفی بودن حق واسطه برای مدیران"
    )

    bet_mode = models.CharField(
        max_length=10,
        default="fixed",
        choices=(
            ("fixed", "فیکس"),
            ("extra", "اضافه"),
        ),
        verbose_name="حالت بازی (پیش‌فرض)",
        help_text="برای «شروع ۲ ۵۰» بدون ذکر حالت. پیش‌فرض: فیکس",
    )

    increase_hidden = models.BooleanField(
        default=False,
        verbose_name="افزایش موجودی مخفی",
        help_text="اگر روشن باشد، ادمین فقط «افزایش موجودی» می‌زند و مبلغ را در پیوی وارد می‌کند.",
    )

    pv_admin_finance_enabled = models.BooleanField(
        default=False,
        verbose_name="دسترسی ادمین به پنل مالی پیوی",
        help_text="اگر روشن باشد، ادمین‌ها در پیوی همان گزارش‌های مالی مالک را می‌بینند.",
    )

    min_withdrawal_amount = models.PositiveIntegerField(
        default=0,
        verbose_name="حداقل مبلغ تسویه کاربر",
        help_text="۰ = غیرفعال. مثلاً ۵۰ یعنی کاربر با موجودی قابل تسویه زیر ۵۰ نمی‌تواند درخواست تسویه بدهد.",
    )

    min_pv_bet = models.PositiveIntegerField(
        default=0,
        verbose_name="حداقل مبلغ شرط پیوی",
        help_text="۰ = فقط حداقل سراسری. مثلاً ۳۰ یعنی شروع پیوی با شرط کمتر از ۳۰ قبول نمی‌شود.",
    )

    pv_results_chat_id = models.BigIntegerField(
        null=True,
        blank=True,
        verbose_name="گپ اعلام نتایج پیوی",
        help_text="اگر تنظیم شود، نتیجهٔ بازی‌های پیوی این گروه + شناسهٔ بازیکنان در آن گپ هم اعلام می‌شود.",
    )

    game_seq = models.PositiveIntegerField(
        default=0,
        verbose_name="شمارنده آیدی بازی",
        help_text="آخرین شمارهٔ اختصاص‌داده‌شده به مسابقات این گروه (آیدی بازی).",
    )

    welcome_enabled = models.BooleanField(
        default=True,
        verbose_name="خوشامدگویی فعال"
    )

    welcome_text = models.TextField(
        blank=True,
        null=True,
        verbose_name="متن خوشامدگویی"
    )

    welcome_gif_file_id = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        verbose_name="گیف خوشامدگویی"
    )

    anti_flood_enabled = models.BooleanField(
        default=False,
        verbose_name="آنتی فلود فعال"
    )

    anti_flood_limit = models.IntegerField(
        default=5,
        verbose_name="حد فلود (تعداد پیام)"
    )

    anti_flood_window = models.IntegerField(
        default=10,
        verbose_name="بازه فلود (ثانیه)"
    )

    captcha_enabled = models.BooleanField(
        default=False,
        verbose_name="کپچا فعال"
    )

    captcha_timeout = models.IntegerField(
        default=180,
        verbose_name="مهلت کپچا (ثانیه)"
    )

    antiraid_enabled = models.BooleanField(
        default=False,
        verbose_name="حالت ضد رید فعال"
    )

    log_channel_id = models.BigIntegerField(
        null=True,
        blank=True,
        verbose_name="شناسه کانال لاگ"
    )

    rules_text = models.TextField(
        blank=True,
        null=True,
        verbose_name="قوانین گروه"
    )

    night_mode_enabled = models.BooleanField(
        default=False,
        verbose_name="حالت شب فعال"
    )

    night_start_hour = models.IntegerField(
        default=0,
        verbose_name="ساعت شروع حالت شب"
    )

    night_end_hour = models.IntegerField(
        default=8,
        verbose_name="ساعت پایان حالت شب"
    )

    telegram_emoji_enabled = models.BooleanField(
        default=False,
        verbose_name="استیکر/ایموجی متحرک تلگرام برای بازی‌ها"
    )

    def check_subscription(self):
        if (
            self.subscription_until and
            self.subscription_until > timezone.now()
        ):
            return True

        self.is_active = False
        return False

    def __str__(self):
        return self.name or str(self.telegram_chat_id)

    class Meta:
        verbose_name = "گروه"
        verbose_name_plural = "گروه‌ها"
        ordering = ["-created_at"]

class License(models.Model):

    code = models.CharField(
        max_length=50,
        unique=True
    )

    duration_days = models.IntegerField()

    created_by = models.BigIntegerField(
        verbose_name="سازنده"
    )

    used_by_group = models.ForeignKey(
        TelegramGroup,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    used_by_owner = models.BigIntegerField(
        null=True,
        blank=True
    )

    is_used = models.BooleanField(
        default=False
    )

    used_at = models.DateTimeField(
        null=True,
        blank=True
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return f"{self.code} - {self.duration_days} days"

class TelegramGroupMember(models.Model):

    telegram_chat_id = models.BigIntegerField(
        verbose_name="شناسه گروه"
    )

    group = models.ForeignKey(
        TelegramGroup,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        verbose_name="گروه"
    )

    telegram_user_id = models.BigIntegerField(
        verbose_name="شناسه کاربر"
    )

    card_number = models.CharField(
        max_length=16,
        null=True,
        blank=True
    )

    card_number2 = models.CharField(
        max_length=16,
        null=True,
        blank=True
    )

    card_number3 = models.CharField(
        max_length=16,
        null=True,
        blank=True
    )

    card_name = models.CharField(
        max_length=100,
        null=True,
        blank=True
    )

    added_at = models.DateTimeField(
        auto_now_add=True
    )

    alias = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    point = models.IntegerField(
        default=0,
        null=True,
        blank=True
    )

    balance_hidden = models.BooleanField(
        default=False,
        verbose_name="موجودی مخفی",
    )

    accounts_hidden = models.BooleanField(
        default=False,
        verbose_name="لیست حساب‌ها مخفی (پیوی)",
    )

    message_count = models.IntegerField(
        default=0
    )

    warnings = models.IntegerField(
        default=0
    )

    xp_total = models.IntegerField(
        default=0
    )

    level = models.IntegerField(
        default=1
    )

    role = models.CharField(
        max_length=20,
        default="member"
    )

    is_owner = models.BooleanField(
        default=False
    )

    is_admin = models.BooleanField(
        default=False
    )

    is_vip = models.BooleanField(
        default=False
    )

    def __str__(self):
        return self.alias or str(self.telegram_user_id)

    def add_xp(self, amount=2):
        self.xp_total += amount

        needed_xp = self.level * 100

        if self.xp_total >= needed_xp:
            self.xp_total -= needed_xp
            self.level += 1
            return True

        return False

    class Meta:
        verbose_name = "عضو گروه"
        verbose_name_plural = "اعضای گروه"

        indexes = [
            models.Index(
                fields=[
                    "telegram_chat_id",
                    "telegram_user_id"
                ]
            )
        ]

        ordering = [
            "-xp_total",
            "-level"
        ]


class TelegramUser(models.Model):

    telegram_user_id = models.BigIntegerField(
        null=True,
        blank=True
    )

    telegram_chat_id = models.BigIntegerField(
        unique=True,
        db_index=True
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    class Meta:
        indexes = [
            models.Index(
                fields=["telegram_chat_id"]
            )
        ]


class LearnedResponse(models.Model):

    group = models.ForeignKey(
        TelegramGroup,
        on_delete=models.CASCADE,
        related_name="learned_responses"
    )

    trigger = models.CharField(
        max_length=255
    )

    response = models.TextField()

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    created_by = models.BigIntegerField(
        null=True,
        blank=True
    )

    def __str__(self):
        return f"{self.trigger} → {self.response}"

    class Meta:
        indexes = [
            models.Index(
                fields=[
                    "group",
                    "trigger"
                ]
            )
        ]


class DiceRollStat(models.Model):
    telegram_chat_id = models.BigIntegerField()
    telegram_user_id = models.BigIntegerField()
    value = models.SmallIntegerField()
    rolled_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["telegram_chat_id", "telegram_user_id", "rolled_at"]),
        ]

    def __str__(self):
        return f"{self.telegram_user_id} rolled {self.value} @ {self.rolled_at}"


class DiceGameHistory(models.Model):
    """تاریخچه مسابقات تاس (برای آمار بازی، نه هر تاس تکی)."""
    telegram_chat_id = models.BigIntegerField(db_index=True)
    telegram_user_id = models.BigIntegerField()
    total = models.IntegerField()
    average = models.FloatField()
    count = models.IntegerField()
    winner = models.BooleanField(default=False)
    amount_won = models.IntegerField(default=0)
    bet_amount = models.IntegerField(default=0)
    game_session = models.CharField(max_length=64, blank=True, default="", db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["telegram_chat_id", "created_at"]),
            models.Index(fields=["telegram_chat_id", "game_session"]),
        ]

    def __str__(self):
        return f"{self.telegram_chat_id} | {self.telegram_user_id} | {self.total}"


class Note(models.Model):
    group = models.ForeignKey(
        TelegramGroup,
        on_delete=models.CASCADE,
        related_name="notes"
    )

    name = models.CharField(max_length=100)
    content = models.TextField()

    created_by = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("group", "name")]
        indexes = [
            models.Index(fields=["group", "name"]),
        ]

    def __str__(self):
        return f"#{self.name}"


class WalletTransaction(models.Model):
    TYPES = (
        ("admin_increase", "افزایش ادمین"),
        ("admin_decrease", "کاهش ادمین"),
        ("admin_clear", "تسویه"),
        ("bet", "شرط"),
        ("win", "برد"),
        ("fee", "حق واسطه"),
        ("bonus", "جایزه"),
        ("pet_shop", "خرید فروشگاه پت"),
        ("game_note", "یادداشت مسابقه بی‌نتیجه"),
    )

    telegram_chat_id = models.BigIntegerField(db_index=True)
    telegram_user_id = models.BigIntegerField(db_index=True)
    admin_id = models.BigIntegerField(null=True, blank=True)
    type = models.CharField(max_length=32, choices=TYPES)
    amount = models.BigIntegerField()
    balance_after = models.BigIntegerField()
    description = models.CharField(max_length=256, blank=True, default="")
    receipt_file_id = models.TextField(blank=True, default="")
    receipt_note = models.CharField(max_length=256, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["telegram_chat_id", "telegram_user_id", "-created_at"]),
            models.Index(fields=["type"]),
        ]
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.telegram_user_id} | {self.type} | {self.amount}"


class LeagueStanding(models.Model):
    """پیشرفت لیگ شرط در هر گروه — بر اساس مجموع مبلغ شرط (هفتگی)."""
    telegram_chat_id = models.BigIntegerField(db_index=True)
    telegram_user_id = models.BigIntegerField(db_index=True)
    season_id = models.CharField(
        max_length=16,
        blank=True,
        default="",
        db_index=True,
        verbose_name="شناسه هفته",
        help_text="تاریخ شنبهٔ شروع هفته به صورت YYYY-MM-DD",
    )
    wager_total = models.BigIntegerField(default=0, verbose_name="مجموع شرط")
    claimed_level = models.PositiveSmallIntegerField(
        default=0,
        verbose_name="آخرین پلهٔ جایزه‌گرفته",
        help_text="۰ = هنوز جایزه‌ای نگرفته؛ ۱..۵ = آخرین پله پرداخت‌شده",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["telegram_chat_id", "telegram_user_id"],
                name="uniq_tg_league_standing",
            ),
        ]
        indexes = [
            models.Index(fields=["telegram_chat_id", "-wager_total"]),
            models.Index(fields=["telegram_chat_id", "season_id", "-wager_total"]),
        ]
        verbose_name = "رتبه لیگ"
        verbose_name_plural = "رتبه‌های لیگ"

    def __str__(self):
        return f"{self.telegram_user_id}@{self.telegram_chat_id}: {self.wager_total}"


class AdminAccounting(models.Model):
    telegram_chat_id = models.BigIntegerField(db_index=True)
    admin_id = models.BigIntegerField(db_index=True)
    share_percent = models.PositiveSmallIntegerField(default=50)
    is_active_cashier = models.BooleanField(default=False)
    activity_started_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("telegram_chat_id", "admin_id"), name="uniq_telegram_admin_accounting")]


class AdminActivitySession(models.Model):
    telegram_chat_id = models.BigIntegerField(db_index=True)
    admin_id = models.BigIntegerField(db_index=True)
    started_at = models.DateTimeField(db_index=True)
    ended_at = models.DateTimeField(null=True, blank=True, db_index=True)
    start_group_balance = models.BigIntegerField(null=True, blank=True, verbose_name="تراز کل گروه در شروع")
    end_group_balance = models.BigIntegerField(null=True, blank=True, verbose_name="تراز کل گروه در پایان")

    class Meta:
        indexes = [
            models.Index(fields=["telegram_chat_id", "-started_at"]),
            models.Index(fields=["telegram_chat_id", "admin_id", "-started_at"]),
        ]
        ordering = ["-started_at"]


class WithdrawalRequest(models.Model):
    STATUS = (("pending", "Pending"), ("receipt", "Waiting Receipt"), ("done", "Done"), ("cancelled", "Cancelled"))
    telegram_chat_id = models.BigIntegerField(db_index=True)
    telegram_user_id = models.BigIntegerField(db_index=True)
    amount = models.BigIntegerField(default=0)
    card_number = models.CharField(max_length=16)
    card_name = models.CharField(max_length=100)
    settle_kind = models.CharField(
        max_length=16,
        blank=True,
        default="custom",
        help_text="full=تسویه کامل، custom=مبلغ دلخواه",
    )
    status = models.CharField(max_length=16, choices=STATUS, default="pending", db_index=True)
    approved_by = models.BigIntegerField(null=True, blank=True)
    receipt_file_id = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)


class BalanceIncreaseRequest(models.Model):
    STATUS = (("waiting_receipt", "Waiting receipt"), ("pending", "Pending"), ("approved", "Approved"), ("cancelled", "Cancelled"))
    telegram_chat_id = models.BigIntegerField(db_index=True)
    telegram_user_id = models.BigIntegerField(db_index=True)
    amount = models.BigIntegerField()
    status = models.CharField(max_length=20, choices=STATUS, default="waiting_receipt", db_index=True)
    receipt_file_id = models.TextField(blank=True, default="")
    receipt_note = models.CharField(max_length=32, blank=True, default="")
    approved_by = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    approved_at = models.DateTimeField(null=True, blank=True)


class FinanceRequestBan(models.Model):
    """مسدودسازی فقط برای درخواست افزایش/تسویه — بدون بن از گروه."""
    telegram_chat_id = models.BigIntegerField(db_index=True)
    telegram_user_id = models.BigIntegerField(db_index=True)
    banned_by = models.BigIntegerField(null=True, blank=True)
    reason = models.CharField(max_length=500, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["telegram_chat_id", "telegram_user_id"],
                name="uniq_tg_finance_request_ban",
            ),
        ]
        indexes = [
            models.Index(fields=["telegram_chat_id", "telegram_user_id"]),
        ]


class GroupChallenge(models.Model):
    TYPES = (
        ("dice", "چالش تاس"),
        ("dart", "چالش دارت"),
        ("luck", "چالش شانس"),
        ("football", "چالش فوتبال"),
        ("basketball", "چالش بسکتبال"),
        ("max_bet", "بیشترین مبلغ شرط"),
        ("max_count", "بیشترین تعداد"),
        ("max_increase", "بیشترین افزایش موجودی"),
        ("sum_increase", "مجموع افزایش موجودی"),
    )
    STATUS = (
        ("active", "فعال"),
        ("ended", "پایان‌یافته"),
        ("cancelled", "لغو شده"),
    )

    telegram_chat_id = models.BigIntegerField(db_index=True)
    created_by = models.BigIntegerField(db_index=True)
    challenge_type = models.CharField(max_length=32, choices=TYPES, db_index=True)
    prize_amount = models.BigIntegerField(default=0)                       # نفر اول
    prize_second = models.BigIntegerField(default=0, verbose_name="جایزه نفر دوم")
    prize_third = models.BigIntegerField(default=0, verbose_name="جایزه نفر سوم")
    min_games_today = models.PositiveIntegerField(default=0)
    min_wallet = models.BigIntegerField(default=0)
    min_bet = models.BigIntegerField(
        default=0, verbose_name="حداقل مبلغ شرط",
        help_text="شرط‌های کمتر از این در چالش بیشترین شرط/تعداد حساب نمی‌شوند (۰ = همه)",
    )
    start_at = models.DateTimeField(db_index=True)
    end_at = models.DateTimeField(db_index=True)
    status = models.CharField(max_length=16, choices=STATUS, default="active", db_index=True)
    winner_id = models.BigIntegerField(null=True, blank=True)
    winner_score = models.BigIntegerField(default=0)
    settled = models.BooleanField(default=False)
    announce_message_id = models.BigIntegerField(null=True, blank=True)
    end_warning_sent_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["telegram_chat_id", "status", "end_at"]),
            models.Index(fields=["telegram_chat_id", "challenge_type", "status"]),
        ]
        ordering = ["-created_at"]


class ChallengeEntry(models.Model):
    challenge = models.ForeignKey(GroupChallenge, related_name="entries", on_delete=models.CASCADE)
    telegram_user_id = models.BigIntegerField(db_index=True)
    best_score = models.BigIntegerField(default=0)
    total_score = models.BigIntegerField(default=0)
    plays = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["challenge", "telegram_user_id"], name="uniq_tg_challenge_entry_user"),
        ]
        indexes = [
            models.Index(fields=["challenge", "-total_score"]),
            models.Index(fields=["challenge", "-best_score"]),
        ]


class GamePlayLog(models.Model):
    telegram_chat_id = models.BigIntegerField(db_index=True)
    telegram_user_id = models.BigIntegerField(db_index=True)
    game_type = models.CharField(max_length=32, db_index=True)
    score = models.BigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        indexes = [
            models.Index(fields=["telegram_chat_id", "telegram_user_id", "game_type", "created_at"]),
        ]


# ═══ پورت از باتِ روبیکا (۲۰۲۶-۱۲) ═══════════════════════════════════════════

class ActivityProfile(models.Model):
    """سکه‌ی فعالیت/کوئیز و لولِ هر کاربر در هر گروه (bot/activity_rewards.py)."""
    telegram_chat_id = models.BigIntegerField()
    telegram_user_id = models.BigIntegerField()
    earned_total = models.BigIntegerField(default=0, verbose_name="کل سکه‌ی جایزه")
    level = models.PositiveSmallIntegerField(default=1)
    day_key = models.CharField(max_length=10, default="", help_text="YYYY-MM-DD تهران")
    day_activity = models.PositiveIntegerField(default=0, verbose_name="سکه فعالیت امروز")
    quiz_wins = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "پروفایل فعالیت"
        verbose_name_plural = "پروفایل‌های فعالیت"
        unique_together = (("telegram_chat_id", "telegram_user_id"),)
        indexes = [models.Index(fields=["telegram_chat_id", "-earned_total"], name="acc_act_chat_earn_idx")]

    def __str__(self):
        return f"{self.telegram_chat_id}:{self.telegram_user_id} L{self.level}"


class QuizRound(models.Model):
    """یک کوئیزِ ارسال‌شده در گروه؛ یکتا برای (گروه، روز، نوبت) تا دوبار نرود."""
    STATUS = (("open", "باز"), ("won", "برنده دارد"), ("expired", "بی‌جواب"))
    telegram_chat_id = models.BigIntegerField()
    day_key = models.CharField(max_length=10)
    slot = models.PositiveSmallIntegerField(default=0)
    question = models.CharField(max_length=400)
    answers = models.CharField(max_length=400, help_text="جواب‌های قابل قبول، جدا با |")
    prize = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=10, choices=STATUS, default="open")
    winner_id = models.BigIntegerField(null=True, blank=True)
    message_id = models.CharField(max_length=64, blank=True, default="",
                                  help_text="پیامِ کوئیز؛ بعد از پایانِ وقت پاک و این فیلد خالی می‌شود")
    asked_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()

    class Meta:
        verbose_name = "کوئیز"
        verbose_name_plural = "کوئیزها"
        unique_together = (("telegram_chat_id", "day_key", "slot"),)
        indexes = [models.Index(fields=["status", "expires_at"], name="acc_quiz_status_exp_idx")]

    def __str__(self):
        return f"{self.telegram_chat_id} {self.day_key}#{self.slot} {self.status}"


class BattlePet(models.Model):
    """پت جنگیِ هر کاربر در هر گروه (bot/battle_pets.py)."""
    SPECIES = (("wolf", "گرگ"), ("dragon", "اژدها"), ("robot", "ربات"), ("eagle", "عقاب"), ("lion", "شیر"))
    telegram_chat_id = models.BigIntegerField()
    telegram_user_id = models.BigIntegerField()
    species = models.CharField(max_length=10, choices=SPECIES)
    name = models.CharField(max_length=32, default="")
    level = models.PositiveSmallIntegerField(default=1)
    xp = models.PositiveIntegerField(default=0)
    weapon = models.PositiveSmallIntegerField(default=0, verbose_name="رده سلاح")
    armor = models.PositiveSmallIntegerField(default=0, verbose_name="رده زره")
    charm = models.PositiveSmallIntegerField(default=0, verbose_name="رده طلسم")
    rating = models.PositiveIntegerField(default=1000, verbose_name="امتیاز رتبه")
    wins = models.PositiveIntegerField(default=0)
    losses = models.PositiveIntegerField(default=0)
    streak = models.PositiveIntegerField(default=0)
    best_streak = models.PositiveIntegerField(default=0)
    day_key = models.CharField(max_length=10, default="", help_text="YYYY-MM-DD تهران")
    day_duels = models.PositiveSmallIntegerField(default=0)
    day_trainings = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "پت جنگی"
        verbose_name_plural = "پت‌های جنگی"
        unique_together = (("telegram_chat_id", "telegram_user_id"),)
        indexes = [models.Index(fields=["telegram_chat_id", "-rating"], name="acc_pet_chat_rating_idx")]

    def __str__(self):
        return f"{self.telegram_chat_id}:{self.telegram_user_id} {self.species} L{self.level}"


class DailyBonus(models.Model):
    """جایزه‌ی روزانه‌ی هر کاربر در هر گروه: آخرین دریافت و زنجیره (bot/daily_rewards.py)."""
    telegram_chat_id = models.BigIntegerField()
    telegram_user_id = models.BigIntegerField()
    last_claim_at = models.DateTimeField(null=True, blank=True)
    streak = models.PositiveIntegerField(default=0, verbose_name="روزهای پیاپی")
    best_streak = models.PositiveIntegerField(default=0)
    total_claims = models.PositiveIntegerField(default=0)
    total_paid = models.BigIntegerField(default=0)

    class Meta:
        verbose_name = "جایزه روزانه"
        verbose_name_plural = "جایزه‌های روزانه"
        unique_together = (("telegram_chat_id", "telegram_user_id"),)

    def __str__(self):
        return f"{self.telegram_chat_id}:{self.telegram_user_id} streak {self.streak}"


class DailyQuest(models.Model):
    """ماموریت‌های امروزِ یک کاربر؛ quests = [{"k", "need", "have", "done"}]."""
    telegram_chat_id = models.BigIntegerField()
    telegram_user_id = models.BigIntegerField()
    day_key = models.CharField(max_length=10, help_text="YYYY-MM-DD تهران")
    quests = models.JSONField(default=list)
    bonus_paid = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "ماموریت روزانه"
        verbose_name_plural = "ماموریت‌های روزانه"
        unique_together = (("telegram_chat_id", "telegram_user_id", "day_key"),)
        indexes = [models.Index(fields=["day_key"], name="acc_quest_day_idx")]

    def __str__(self):
        return f"{self.telegram_chat_id}:{self.telegram_user_id} {self.day_key}"


class RouletteDailySpin(models.Model):
    """یک چرخشِ گردونه در روز برای هر کاربر در هر گروه (bot/roulette.py)."""
    telegram_chat_id = models.BigIntegerField(db_index=True)
    telegram_user_id = models.BigIntegerField(db_index=True)
    day_key = models.CharField(max_length=10, db_index=True, help_text="YYYY-MM-DD تهران")
    wheel = models.PositiveSmallIntegerField(default=1)
    prize_amount = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "چرخش گردونه روزانه"
        verbose_name_plural = "چرخش‌های گردونه روزانه"
        unique_together = (("telegram_chat_id", "telegram_user_id", "day_key"),)
        indexes = [models.Index(fields=["telegram_chat_id", "day_key"], name="acc_rou_chat_day_idx")]

    def __str__(self):
        return f"{self.telegram_chat_id}:{self.telegram_user_id}:{self.day_key}"


class MultiplierDiceGame(models.Model):
    """تاریخچه و نتیجه‌ی بازیِ تاس ضریبی در پیوی (bot/multiplier_dice.py)."""
    telegram_chat_id = models.BigIntegerField()
    telegram_user_id = models.BigIntegerField()
    # شناسه‌ی ردیفِ «ورودی تاس ضریبی» — یکتا؛ ثبتِ نتیجه را idempotent می‌کند
    bet_tx_id = models.BigIntegerField(null=True, blank=True)
    bet_amount = models.BigIntegerField(default=0)
    rounds = models.PositiveSmallIntegerField(default=1)
    dice_values = models.JSONField(default=list)
    total_score = models.IntegerField(default=0)
    average_score = models.FloatField(default=0.0)
    result = models.CharField(max_length=16)  # win / lose / tie / timeout / refund
    payout = models.BigIntegerField(default=0)
    fee_amount = models.BigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "تاس ضریبی"
        verbose_name_plural = "تاس‌های ضریبی"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["telegram_chat_id", "telegram_user_id", "created_at"], name="acc_mult_chat_user_idx"),
            models.Index(fields=["telegram_chat_id", "created_at"], name="acc_mult_chat_time_idx"),
        ]
        constraints = [models.UniqueConstraint(fields=["bet_tx_id"], name="acc_mult_bet_tx_uniq")]

    def __str__(self):
        return f"{self.telegram_chat_id}:{self.telegram_user_id} {self.result} {self.bet_amount}"


class GlobalBan(models.Model):
    """بن سراسری — کاربر از همه‌ی گروه‌های ربات بیرون انداخته می‌شود (bot/global_ban.py)."""
    STATUS_BAN_PENDING = "ban_pending"
    STATUS_BANNED = "banned"
    STATUS_UNBAN_PENDING = "unban_pending"
    STATUS = (
        (STATUS_BAN_PENDING, "در صف بن"),
        (STATUS_BANNED, "بن شده"),
        (STATUS_UNBAN_PENDING, "در صف برداشتن"),
    )
    telegram_user_id = models.BigIntegerField(unique=True, verbose_name="شناسه کاربر")
    status = models.CharField(max_length=16, choices=STATUS, default=STATUS_BAN_PENDING, db_index=True)
    reason = models.CharField(max_length=300, blank=True, default="", verbose_name="دلیل")
    banned_by = models.BigIntegerField(null=True, blank=True, verbose_name="توسط")
    chats = models.JSONField(default=list, blank=True, verbose_name="گروه‌هایی که بن شده")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "بن سراسری"
        verbose_name_plural = "بن‌های سراسری"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.telegram_user_id} ({self.status})"


class WarningLog(models.Model):
    """
    هر اخطار (دستی یا خودکارِ قفل) یک ردیف (bot/warn_log.py). «حذف اخطار» ردیف را پاک نمی‌کند،
    فقط removed_at می‌خورد — تا «اخطار ها» سابقه‌ی حذف‌شده‌ها را هم نشان دهد.
    """
    SOURCE_MANUAL = "manual"
    SOURCE_LOCK = "lock"
    telegram_chat_id = models.BigIntegerField()
    telegram_user_id = models.BigIntegerField()
    admin_id = models.BigIntegerField(null=True, blank=True)
    reason = models.CharField(max_length=200, blank=True, default="")
    source = models.CharField(max_length=16, default=SOURCE_MANUAL)
    count_after = models.PositiveSmallIntegerField(null=True, blank=True)
    max_at_time = models.PositiveSmallIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    removed_at = models.DateTimeField(null=True, blank=True)
    removed_by = models.BigIntegerField(null=True, blank=True)

    class Meta:
        verbose_name = "سابقه اخطار"
        verbose_name_plural = "سابقه اخطارها"
        indexes = [models.Index(fields=["telegram_chat_id", "telegram_user_id", "-created_at"],
                                name="acc_warnlog_member_idx")]

    def __str__(self):
        return f"{self.telegram_chat_id}:{self.telegram_user_id}:{self.reason or self.source}"


class AdminGameCancel(models.Model):
    """هر بار که ادمین/مالک بازی‌ها را لغو می‌کند — برای گزارش (bot/cancel_all_games.py)."""
    telegram_chat_id = models.BigIntegerField(db_index=True)
    admin_id = models.BigIntegerField(db_index=True)
    source = models.CharField(max_length=32, blank=True, default="", verbose_name="دستور")
    game_no = models.BigIntegerField(null=True, blank=True)
    players = models.JSONField(default=list, blank=True)
    entry = models.BigIntegerField(default=0, verbose_name="ورودی هر نفر")
    paid = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "لغو بازی توسط ادمین"
        verbose_name_plural = "لغو بازی‌ها توسط ادمین"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.telegram_chat_id} | {self.admin_id} | {self.game_no}"
