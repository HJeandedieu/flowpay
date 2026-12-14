from django.db import migrations


def seed(apps, schema_editor):
    apps.get_model("portal", "Branch").objects.get_or_create(
        code="prototype", defaults={"name": "Prototype utility branch"}
    )


class Migration(migrations.Migration):
    dependencies = [("portal", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
