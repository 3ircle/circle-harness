from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("chat_module", "0003_chatsession_base_ref_chatsession_is_worktree_enabled_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="chatsession",
            name="provider",
            field=models.CharField(blank=True, default="deepseek", max_length=50, verbose_name="Provider"),
        ),
    ]
