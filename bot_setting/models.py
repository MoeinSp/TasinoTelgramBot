from django.db import models
from django.core.cache import cache
from django.utils import timezone

class JoinMessage(models.Model):
    title = models.CharField(max_length=200, verbose_name="عنوان")
    text = models.TextField(verbose_name="متن پیام")
    is_active = models.BooleanField(default=True, verbose_name="فعال")
    priority = models.IntegerField(default=0, verbose_name="اولویت")

    is_forever = models.BooleanField(default=False, verbose_name="بدون انقضا")

    # ✅ بازه دقیق
    start_datetime = models.DateTimeField(null=True, blank=True, verbose_name="شروع نمایش")
    end_datetime = models.DateTimeField(null=True, blank=True, verbose_name="پایان نمایش")

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['priority', '-created_at']

    def __str__(self):
        return self.title

    def is_active_now(self, check=None):
        if not self.is_active:
            return False

        if check is None:
            check = timezone.localtime(timezone.now())

        if self.is_forever:
            return True

        if self.start_datetime and self.end_datetime:
            start = self.start_datetime
            end = self.end_datetime
            if timezone.is_naive(start):
                start = timezone.make_aware(start, timezone.get_current_timezone())
            else:
                start = timezone.localtime(start)
            if timezone.is_naive(end):
                end = timezone.make_aware(end, timezone.get_current_timezone())
            else:
                end = timezone.localtime(end)
            if timezone.is_naive(check):
                check = timezone.make_aware(check, timezone.get_current_timezone())
            else:
                check = timezone.localtime(check)
            return start <= check <= end

        return False


    @classmethod
    def get_join_message(cls):
        cache_key = 'join_active_message'
        cached = cache.get(cache_key)
        if cached is not None:  # اجازه میدیم None هم کش بشه
            return cached

        now = timezone.localtime(timezone.now())

        # گرفتن همه پیام‌های فعال
        messages = cls.objects.filter(is_active=True).order_by('priority', '-created_at')

        # جمع‌آوری متن همه پیام‌هایی که الان فعالن
        active_texts = []
        for msg in messages:
            if msg.is_active_now(now):
                active_texts.append(msg.text)

        # ساخت متن نهایی
        header = "❄️ برای استفاده از بات بصورت دائمی و رایگان حتما در کانال ها و گروه های زیر عضو شوید."

        if active_texts:
            body = "\n".join(active_texts)
            final_text = f"{header}\n\n{body}\n\n🟢 بعد از عضو شدن /start را ارسال کنید."
        else:
            final_text = f"{header}\n\n🟢 بعد از عضو شدن /start را ارسال کنید."

        cache.set(cache_key, final_text, 360)  # کش 60 ثانیه
        return final_text

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        try:
            cache.delete('join_active_message')
        except Exception:
            pass


class ForcedJoinConfig(models.Model):
    """تنظیم جوین اجباری کانال اصلی — یک رکورد (pk=1)."""
    enabled = models.BooleanField(default=False, verbose_name="فعال")
    channel_id = models.BigIntegerField(null=True, blank=True, verbose_name="شناسه کانال")
    channel_title = models.CharField(max_length=200, blank=True, default="", verbose_name="نام کانال")
    channel_username = models.CharField(max_length=100, blank=True, default="", verbose_name="یوزرنیم")
    invite_link = models.CharField(max_length=512, blank=True, default="", verbose_name="لینک دعوت")
    active_from = models.DateTimeField(null=True, blank=True, verbose_name="شروع زمان‌بندی")
    active_until = models.DateTimeField(null=True, blank=True, verbose_name="پایان زمان‌بندی")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "جوین اجباری کانال"
        verbose_name_plural = "جوین اجباری کانال"

    def __str__(self):
        return self.channel_title or str(self.channel_id or "—")

    @classmethod
    def get_singleton(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class GroupForcedJoin(models.Model):
    group = models.OneToOneField("account.TelegramGroup", on_delete=models.CASCADE, related_name="forced_join")
    channel_id = models.BigIntegerField()
    title = models.CharField(max_length=200, blank=True, default="")
    invite_link = models.URLField(max_length=512)
    is_active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "جوین اجباری گروه"
        verbose_name_plural = "جوین‌های اجباری گروه‌ها"

    def __str__(self):
        return f"{self.group} → {self.title or self.channel_id}"

class BotSiteConfig(models.Model):
    """تنظیمات سراسری ربات — یک رکورد (pk=1)."""
    bot_enabled = models.BooleanField(
        default=True,
        verbose_name="ربات روشن (سراسری)",
        help_text="اگر خاموش باشد، ربات در همه گروه‌ها و پیوی (به‌جز سازنده) پاسخ نمی‌دهد. قبل از بکاپ/بازیابی خاموش کنید.",
    )
    link_directory_url = models.URLField(
        max_length=512,
        default="https://t.me/TasinoBot",
        verbose_name="لینک لینکدونی",
        help_text="آدرس دکمه «لینکدونی» در پیوی ربات",
    )
    link_directory_title = models.CharField(
        max_length=64,
        default="🔥 بزرگترین لینکدونی",
        verbose_name="متن دکمه لینکدونی",
    )
    support_url = models.URLField(
        max_length=512,
        default="https://t.me/Spayers",
        verbose_name="لینک پشتیبانی",
    )
    support_title = models.CharField(
        max_length=64,
        default="گروه پشتیبانی",
        verbose_name="عنوان پشتیبانی",
    )
    channel_url = models.URLField(
        max_length=512,
        blank=True,
        default="https://t.me/TasinoBot",
        verbose_name="لینک کانال رسمی",
    )
    premium_emoji_ids = models.JSONField(
        default=dict,
        blank=True,
        verbose_name="شناسه ایموجی‌های پرمیوم",
        help_text='مثل {"rose":"5287...","dice":"123..."}',
    )
    dice_themes = models.JSONField(
        default=dict,
        blank=True,
        verbose_name="تم‌های سفارشی تاس",
        help_text='مثل {"1":{"single_header":"..."},"16":{...}} — روی ۱۵ تم پیش‌فرض می‌نشیند',
    )
    enabled_games = models.JSONField(
        default=dict,
        blank=True,
        verbose_name="مسابقه‌های روشن (پنالتی/دارت/…)",
        help_text='مثل {"dart": true}؛ کلیدی که نیست = خاموش. تاس همیشه روشن است. دستور: «شروع دارت روشن» (سازنده).',
    )
    admin_sensitive_hidden = models.BooleanField(
        default=False,
        verbose_name="مخفی حساس از ادمین (سراسری)",
        help_text="اگر روشن باشد، ادمین‌ها در همه گروه‌ها حق واسطه، فعالیت‌ها، حساب ادمین و گزارش مالک را نمی‌بینند.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "تنظیمات سراسری ربات"
        verbose_name_plural = "تنظیمات سراسری ربات"

    def __str__(self):
        return "تنظیمات سراسری تاسینو"

    @classmethod
    def get_singleton(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class ButtonEmojiOverride(models.Model):
    """
    آیکون ایموجی پرمیوم (custom emoji) برای یک دکمه شیشه‌ای.

    نبودِ ردیف برای یک key = «فقط فالبک یونیکد».
    وجودِ ردیف = «آیکون پرمیوم روی دکمه ست شده».
    key ها در bot/button_emoji.py::BUTTON_EMOJI_DEFS تعریف می‌شوند.
    """
    key = models.CharField(
        max_length=64,
        unique=True,
        verbose_name="کلید دکمه",
        help_text="کلید ثبت‌شده در BUTTON_EMOJI_DEFS (مثل btn_start).",
    )
    custom_emoji_id = models.CharField(
        max_length=64,
        verbose_name="شناسه ایموجی پرمیوم",
        help_text="custom_emoji_id گرفته‌شده از پیام ایموجی پرمیوم مالک.",
    )
    placeholder = models.CharField(
        max_length=16,
        blank=True,
        default="",
        verbose_name="ایموجی نمایشی",
        help_text="ایموجی پایه (fallback) که زیر ایموجی پرمیوم قرار می‌گیرد.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "ایموجی دکمه"
        verbose_name_plural = "ایموجی دکمه‌ها"
        ordering = ["key"]

    def __str__(self):
        return f"{self.key} → {self.custom_emoji_id}"


class DatabaseBackupTool(BotSiteConfig):
    """پروکسی منوی ادمین — بکاپ/بازیابی (جدول جدا ندارد)."""

    class Meta:
        proxy = True
        verbose_name = "بکاپ و بازیابی دیتابیس"
        verbose_name_plural = "بکاپ و بازیابی دیتابیس"
