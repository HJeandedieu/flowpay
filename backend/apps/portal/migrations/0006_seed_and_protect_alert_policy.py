from django.db import migrations


def seed(apps, schema_editor):
    apps.get_model("portal", "AlertPolicy").objects.create(
        low_credit_percent=10, reason="Default school prototype low-credit warning threshold."
    )


class Migration(migrations.Migration):
    dependencies = [("portal", "0005_alertpolicy")]
    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
        migrations.RunSQL(
            "CREATE TRIGGER alert_policy_immutable BEFORE UPDATE OR DELETE ON portal_alertpolicy "
            "FOR EACH ROW EXECUTE FUNCTION flowpay_portal_immutable();",
            "DROP TRIGGER alert_policy_immutable ON portal_alertpolicy;",
        ),
    ]
