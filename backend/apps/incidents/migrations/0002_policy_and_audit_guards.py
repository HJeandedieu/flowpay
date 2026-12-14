from django.db import migrations


def seed(apps, schema_editor):
    Rule = apps.get_model("incidents", "DetectionRule")
    if not Rule.objects.exists():
        Rule.objects.create(
            reason="Initial prototype detection policy.",
            calibration_note="Prototype thresholds only; pulse consistency is disabled until hardware calibration is recorded.",
        )


TABLES = ["detectionrule", "incidentevent", "observation", "report", "evidence", "attachment"]
SQL = (
    """
CREATE FUNCTION cashwater_incident_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Immutable incident evidence or policy version' USING ERRCODE = '23514';
END;
$$ LANGUAGE plpgsql;
"""
    + "\n".join(
        f"""
CREATE TRIGGER incidents_{table}_immutable BEFORE UPDATE OR DELETE ON incidents_{table}
FOR EACH ROW EXECUTE FUNCTION cashwater_incident_immutable();
"""
        for table in TABLES
    )
    + """
CREATE FUNCTION cashwater_incident_identity_guard() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Incident history cannot be deleted' USING ERRCODE = '23514';
    END IF;
    IF ROW(NEW.id, NEW.device_id, NEW.installation_id, NEW.fault_key, NEW.category, NEW.source,
           NEW.description, NEW.location, NEW.contact, NEW.rule_id, NEW.first_seen_at, NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.device_id, OLD.installation_id, OLD.fault_key, OLD.category, OLD.source,
           OLD.description, OLD.location, OLD.contact, OLD.rule_id, OLD.first_seen_at, OLD.created_at) THEN
        RAISE EXCEPTION 'Immutable incident identity and installation snapshot' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER incidents_identity_guard BEFORE UPDATE OR DELETE ON incidents_incident
FOR EACH ROW EXECUTE FUNCTION cashwater_incident_identity_guard();
"""
)
REVERSE = (
    "\n".join(f"DROP TRIGGER incidents_{table}_immutable ON incidents_{table};" for table in TABLES)
    + """
DROP FUNCTION cashwater_incident_immutable();
DROP TRIGGER incidents_identity_guard ON incidents_incident;
DROP FUNCTION cashwater_incident_identity_guard();
"""
)


class Migration(migrations.Migration):
    dependencies = [("incidents", "0001_initial")]
    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
        migrations.RunSQL(SQL, REVERSE),
    ]
