from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("telemetry", "0006_accountingobservation")]
    operations = [
        migrations.RunSQL(
            """
        CREATE FUNCTION accounting_observation_immutable() RETURNS trigger AS $$
        BEGIN RAISE EXCEPTION 'Accounting receipt is immutable' USING ERRCODE='23514'; END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER accounting_observation_guard BEFORE UPDATE OR DELETE
        ON telemetry_accountingobservation FOR EACH ROW
        EXECUTE FUNCTION accounting_observation_immutable();
        """,
            "DROP TRIGGER accounting_observation_guard ON telemetry_accountingobservation; "
            "DROP FUNCTION accounting_observation_immutable();",
        )
    ]
