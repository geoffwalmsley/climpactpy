"""#379: the hosted site's weekly totals, and the marks on a workspace that it was counted. The
marks have a default in the database, so that the version before, which a failed deploy rolls
back to, can add workspaces (#452)."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("stations", "0010_workspace_imports"),
    ]

    operations = [
        migrations.CreateModel(
            name="UsageCount",
            fields=[
                (
                    "pk",
                    models.CompositePrimaryKey(
                        "week",
                        "measure",
                        "problem",
                        blank=True,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("week", models.DateField()),
                ("measure", models.CharField(max_length=20)),
                ("problem", models.CharField(blank=True, max_length=20)),
                ("count", models.PositiveIntegerField(default=0)),
            ],
        ),
        migrations.AddField(
            model_name="workspace",
            name="usage_first_day",
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="workspace",
            name="usage_returned",
            field=models.BooleanField(db_default=False, default=False),
        ),
        migrations.AddField(
            model_name="workspace",
            name="usage_calculated",
            field=models.BooleanField(db_default=False, default=False),
        ),
        migrations.AddField(
            model_name="workspace",
            name="usage_downloaded",
            field=models.BooleanField(db_default=False, default=False),
        ),
    ]
