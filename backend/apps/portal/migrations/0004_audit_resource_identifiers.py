from importlib import import_module

from django.db import migrations

audit_sql = import_module("apps.portal.migrations.0003_business_audit").SQL.split(
    "CREATE FUNCTION flowpay_portal_immutable"
)[0]


class Migration(migrations.Migration):
    dependencies = [("portal", "0003_business_audit")]
    operations = [
        migrations.RunSQL(
            audit_sql.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1),
            migrations.RunSQL.noop,
        )
    ]
