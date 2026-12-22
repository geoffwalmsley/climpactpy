"""#396: the layouts of files in other formats that a workspace has read. With a default in
the database, so that the version before, which a failed deploy rolls back to, can add
workspaces (#452)."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("stations", "0009_break_detection_db_default"),
    ]

    operations = [
        migrations.AddField(
            model_name="workspace",
            name="imports",
            field=models.JSONField(blank=True, db_default={}, default=dict),
        ),
    ]
