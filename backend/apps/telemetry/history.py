from .models import AccountingObservation, Telemetry

USAGE_FIELDS = [
    "id",
    "boot_counter",
    "seq",
    "recorded_at",
    "received_at",
    "total_ml",
    "residual_ml",
]


def usage_rows(**filters):
    return (
        Telemetry.objects.filter(**filters)
        .values_list(*USAGE_FIELDS, named=True)
        .union(AccountingObservation.objects.filter(**filters).values_list(*USAGE_FIELDS))
        .order_by("boot_counter", "seq")
    )


def nearest(device, condition, reverse=False):
    fields = ["-boot_counter", "-seq"] if reverse else ["boot_counter", "seq"]
    candidates = [
        model.objects.filter(device=device).filter(condition).order_by(*fields).first()
        for model in [Telemetry, AccountingObservation]
    ]
    candidates = [row for row in candidates if row is not None]
    return (
        sorted(candidates, key=lambda row: (row.boot_counter, row.seq), reverse=reverse)[0]
        if candidates
        else None
    )
