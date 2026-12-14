from django.db import migrations

SQL = """
CREATE FUNCTION cashwater_notification_guard() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Notification source evidence cannot be deleted' USING ERRCODE = '23514';
    END IF;
    IF ROW(NEW.id, NEW.recipient_id, NEW.installation_id, NEW.kind, NEW.event_key,
           NEW.title, NEW.message, NEW.data, NEW.target, NEW.occurred_at, NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.recipient_id, OLD.installation_id, OLD.kind, OLD.event_key,
           OLD.title, OLD.message, OLD.data, OLD.target, OLD.occurred_at, OLD.created_at)
       OR (OLD.read_at IS NOT NULL AND NEW.read_at IS DISTINCT FROM OLD.read_at) THEN
        RAISE EXCEPTION 'Immutable notification content or read receipt' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER notifications_content_guard BEFORE UPDATE OR DELETE ON notifications_notification
FOR EACH ROW EXECUTE FUNCTION cashwater_notification_guard();
"""


class Migration(migrations.Migration):
    dependencies = [("notifications", "0001_initial")]
    operations = [
        migrations.RunSQL(
            SQL,
            """
        DROP TRIGGER notifications_content_guard ON notifications_notification;
        DROP FUNCTION cashwater_notification_guard();
    """,
        )
    ]
