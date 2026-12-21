"""همخوان‌کردنِ state با مدل: prize_stat_game → prize_stat_games.

0041 ستونِ «prize_stat_game» را ساخت ولی مدل از اول «prize_stat_games» بود. روی DBِ
زنده هر دو ستون هست (دومی جداگانه ساخته شده)، پس اینجا هیچ ستونی حذف/تغییرنام
نمی‌شود: فقط state درست می‌شود و اگر DB ستونِ جدید را نداشت (نصبِ تازه) ساخته می‌شود.
ستونِ قدیمی «prize_stat_game» دست نمی‌خورد (بی‌استفاده ولی بی‌خطر).
"""
from django.db import migrations, models

from account import migration_utils as idem

TG = "account_telegramgroup"


def forwards(apps, schema_editor):
    idem.add_column_sql(schema_editor, TG, "prize_stat_games", "integer DEFAULT 0 NOT NULL")


class Migration(migrations.Migration):

    dependencies = [
        ("account", "0044_merge_game_chat_lock_branches"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunPython(forwards, migrations.RunPython.noop),
            ],
            state_operations=[
                migrations.RemoveField(model_name="telegramgroup", name="prize_stat_game"),
                migrations.AddField(
                    model_name="telegramgroup",
                    name="prize_stat_games",
                    field=models.PositiveIntegerField(
                        default=0,
                        help_text="جایزه نفر اول پربازی‌ترین در آمار روزانه (۰ = بدون جایزه).",
                        verbose_name="جایزه آمار تعداد",
                    ),
                ),
            ],
        ),
    ]
