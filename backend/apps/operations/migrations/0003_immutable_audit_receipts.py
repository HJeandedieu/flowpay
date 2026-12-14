from django.db import migrations

SQL = """
CREATE TRIGGER operations_ack_immutable BEFORE UPDATE OR DELETE ON operations_acknowledgement
FOR EACH ROW EXECUTE FUNCTION cashwater_billing_immutable_row();
CREATE TRIGGER operations_action_immutable BEFORE UPDATE OR DELETE ON operations_reconciliationaction
FOR EACH ROW EXECUTE FUNCTION cashwater_billing_immutable_row();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("operations", "0002_acknowledgement_ack_valid_result_and_more"),
        ("billing", "0004_creditgrant_grant_attempt_positive_and_more"),
        ("telemetry", "0004_upgrade_reading_hashes"),
    ]
    operations = [
        migrations.RunSQL(
            SQL,
            """
        DROP TRIGGER operations_ack_immutable ON operations_acknowledgement;
        DROP TRIGGER operations_action_immutable ON operations_reconciliationaction;
    """,
        )
    ]
