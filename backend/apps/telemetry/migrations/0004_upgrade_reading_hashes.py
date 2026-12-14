import hashlib
import json

from django.core.serializers.json import DjangoJSONEncoder
from django.db import migrations


def upgrade(apps, schema_editor):
    telemetry = apps.get_model("telemetry", "Telemetry")
    fields = [
        field.name
        for field in telemetry._meta.fields
        if field.name not in {"id", "device", "payload_hash", "installation", "received_at"}
    ]
    for row in telemetry.objects.using(schema_editor.connection.alias).iterator():
        data = {name: getattr(row, name) for name in fields}
        data["device_id"] = row.device_id
        digest = hashlib.sha256(
            json.dumps(data, cls=DjangoJSONEncoder, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        telemetry.objects.filter(pk=row.pk).update(payload_hash=digest)


class Migration(migrations.Migration):
    dependencies = [("telemetry", "0003_remove_telemetry_telemetry_valid_counters_and_more")]
    operations = [migrations.RunPython(upgrade, migrations.RunPython.noop)]
