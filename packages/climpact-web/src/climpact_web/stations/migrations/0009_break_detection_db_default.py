"""#452: a default in the database for the column 0008 added, so that 0.2.0, which a failed
deploy of 0.3.0 rolls back to, can add workspaces."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("stations", "0008_workspace_break_detection"),
    ]

    operations = [
        migrations.AlterField(
            model_name="workspace",
            name="break_detection",
            field=models.JSONField(blank=True, db_default={}, default=dict),
        ),
    ]
