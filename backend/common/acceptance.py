import math


def number(value, minimum=0):
    return type(value) in {int, float} and math.isfinite(value) and value >= minimum


def assess_hardware(data):
    """Evaluate recorded measurements only. Missing hardware evidence never passes."""
    results = {}
    for name in ["telemetry_display_seconds", "topup_display_seconds"]:
        values = data.get(name, [])
        results[name] = bool(
            len(values) == 20
            and all(number(v) for v in values)
            and sum(v <= 10 for v in values) >= 19
        )
    pours = data.get("calibration_pours", [])
    results["calibration"] = bool(
        len(pours) == 3
        and all(
            isinstance(p, dict)
            and number(p.get("reference_ml"), 500)
            and number(p.get("measured_ml"))
            and abs(p["measured_ml"] - p["reference_ml"]) <= p["reference_ml"] * 0.05
            for p in pours
        )
    )
    cutoffs = data.get("cutoff_trials", [])
    results["cutoff"] = bool(
        len(cutoffs) == 10
        and all(
            isinstance(row, dict)
            and number(row.get("seconds"))
            and row["seconds"] <= 1
            and number(row.get("residual_ml"))
            for row in cutoffs
        )
    )
    for name in [
        "manual_power_off",
        "offline_credit_enforcement",
        "reboot_no_duplicate_credit",
        "payment_does_not_clear_safety",
        "low_voltage_dry_enclosure_supervised",
    ]:
        results[name] = data.get(name) is True
    results["metadata"] = all(
        isinstance(data.get(key), str) and bool(data[key].strip())
        for key in [
            "operator",
            "measured_at",
            "firmware_version",
            "mobile_version",
            "portal_version",
            "network",
            "evidence_reference",
        ]
    )
    return {
        "accepted": all(results.values()),
        "checks": results,
        "scope": "Operator-supplied physical/client evidence; review source recordings.",
    }
