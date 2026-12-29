from django.db import migrations, models

EASTERN = "America/New_York"


def move_everyone_to_eastern(apps, schema_editor):
    Profile = apps.get_model("accounts", "Profile")
    Profile.objects.exclude(timezone=EASTERN).update(timezone=EASTERN)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0002_profile_morning_push_time"),
    ]

    operations = [
        migrations.AlterField(
            model_name="profile",
            name="timezone",
            field=models.CharField(default=EASTERN, max_length=64),
        ),
        # One-way: the zones users had before aren't recorded anywhere.
        migrations.RunPython(move_everyone_to_eastern, migrations.RunPython.noop),
    ]
