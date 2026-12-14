import hashlib
import json

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.devices.models import Device, Installation
from apps.notifications.services import incident_update
from apps.portal.audit import audit_actor

from .models import (
    ACTIVE,
    TERMINAL,
    WORK,
    Attachment,
    Evidence,
    FaultTracker,
    Incident,
    IncidentEvent,
    Observation,
    ReopenRequest,
    Report,
)


class IncidentConflict(APIException):
    status_code = 409
    default_code = "incident_conflict"
    default_detail = "Incident state conflicts with this request."


def normalized(value):
    return json.loads(json.dumps(value, cls=DjangoJSONEncoder, sort_keys=True))


def digest(value):
    return hashlib.sha256(
        json.dumps(normalized(value), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def scoped(user):
    result = Incident.objects.select_related("installation", "assigned_to")
    if user.role in {"administrator", "operator"}:
        from apps.portal.scope import branch_scope

        return branch_scope(result, user, "device__branch_id")
    if user.role == "customer":
        return result.filter(installation__customer=user)
    if user.role == "technician":
        return result.filter(
            assigned_to=user, status__in=WORK, installation__valid_to__isnull=True
        ).exclude(device__activation="retired")
    return result.none()


def actor_for(user):
    actor = User.objects.select_for_update().get(pk=user.pk)
    if not actor.is_active or not actor.is_phone_verified:
        raise PermissionDenied()
    return actor


def device_lock(meter_id):
    device = Device.objects.select_for_update().filter(pk=meter_id).first()
    if device is None:
        raise NotFound()
    return device


def locked_incident(user, incident_id):
    reference = Incident.objects.filter(pk=incident_id).values_list("device_id", flat=True).first()
    if reference is None:
        raise NotFound()
    device = device_lock(reference)
    actor = actor_for(user)
    incident = scoped(actor).select_for_update(of=("self",)).filter(pk=incident_id).first()
    if incident is None:
        raise NotFound()
    return device, actor, incident


def location_for(installation):
    names = [
        "address",
        "district",
        "sector",
        "cell",
        "village",
        "latitude",
        "longitude",
        "accuracy_m",
        "location_source",
        "location_consent",
        "pin_confirmed",
    ]
    return normalized({name: getattr(installation, name) for name in names})


def new_incident(
    device, installation, key, category, source, description, rule=None, observed_at=None
):
    return Incident.objects.create(
        device=device,
        installation=installation,
        fault_key=key,
        category=category,
        source=source,
        description=description,
        rule=rule,
        location=location_for(installation),
        contact={
            "phone": installation.customer.phone,
            "display_name": installation.customer.display_name,
        },
        first_seen_at=observed_at or timezone.now(),
        last_seen_at=observed_at or timezone.now(),
    )


def event(
    incident,
    actor,
    action,
    reason,
    old_status=None,
    payload=None,
    key=None,
    request_hash="",
    notify=True,
):
    record = IncidentEvent.objects.create(
        incident=incident,
        actor=actor,
        action=action,
        reason=reason,
        from_status=old_status or incident.status,
        to_status=incident.status,
        payload=normalized(payload or {}),
        idempotency_key=key,
        request_hash=request_hash,
    )
    if notify:
        messages = {
            "detected": "A meter issue was recorded for utility review.",
            "reported": "Your service report was recorded for utility review.",
            "condition_recurred": "The meter reported the condition again on an existing incident.",
            "request_reopen": "Your request to reopen the incident was recorded.",
            "reject_reopen": "The utility reviewed and declined the reopening request.",
        }
        incident_update(
            incident.installation,
            incident.pk,
            action,
            messages.get(
                action, f"Your service incident was updated: {incident.status.replace('_', ' ')}."
            ),
            record.pk,
            record.created_at,
        )
    return record


def record_fault(
    device,
    installation,
    key,
    category,
    source,
    source_key,
    evidence,
    observed_at,
    rule=None,
    notify=True,
):
    """Caller holds the device lock. Terminal tickets suppress unchanged persistent conditions."""
    tracker, _ = FaultTracker.objects.get_or_create(installation=installation, fault_key=key)
    incident = Incident.objects.filter(
        installation=installation, fault_key=key, status__in=ACTIVE
    ).first()
    recurring = not tracker.active
    if incident is None:
        if tracker.active and tracker.incident_id:
            incident = tracker.incident
        else:
            incident = new_incident(
                device,
                installation,
                key,
                category,
                source,
                f"Reported {category.replace('_', ' ')} requires utility review.",
                rule,
                observed_at,
            )
            event(
                incident,
                None,
                "detected",
                incident.description,
                payload={"source": source, "rule_version": rule.pk if rule else None},
                notify=notify,
            )
            recurring = False
    elif recurring:
        event(
            incident,
            None,
            "condition_recurred",
            "A new condition episode was observed.",
            notify=notify,
        )
    _, created = Observation.objects.get_or_create(
        incident=incident,
        source_key=source_key,
        defaults={"evidence": normalized(evidence), "observed_at": observed_at},
    )
    incident.last_seen_at = max(incident.last_seen_at, observed_at)
    if created:
        incident.observation_count += 1
    incident.updated_at = timezone.now()
    incident.save(update_fields=["last_seen_at", "observation_count", "updated_at"])
    tracker.active, tracker.incident = True, incident
    tracker.save(update_fields=["active", "incident"])
    return incident


def clear_condition(installation, key):
    FaultTracker.objects.filter(installation=installation, fault_key=key, active=True).update(
        active=False
    )


def store_attachment(incident, actor, photo, **binding):
    if photo is None:
        return
    if Attachment.objects.filter(incident=incident).count() >= 20:
        raise IncidentConflict("Incident attachment limit reached.")
    Attachment.objects.create(incident=incident, uploader=actor, **photo, **binding)


@transaction.atomic
@audit_actor
def submit_report(user, meter_id, category, description, idempotency_key, photo=None):
    from .uploads import validate_photo

    photo = validate_photo(photo)
    device = device_lock(meter_id)
    actor = actor_for(user)
    if actor.role != "customer":
        raise PermissionDenied()
    fingerprint = digest(
        {
            "meter_id": meter_id,
            "category": category,
            "description": description,
            "photo": photo["sha256"] if photo else None,
        }
    )
    prior = Report.objects.filter(reporter=actor, idempotency_key=idempotency_key).first()
    if prior:
        if prior.request_hash != fingerprint:
            raise IncidentConflict("Report key was already used for different content.")
        return prior, False
    installation = Installation.objects.filter(
        device=device, customer=actor, valid_to__isnull=True
    ).first()
    if installation is None or device.activation == "retired":
        raise NotFound()
    key = "customer:" + category
    incident = Incident.objects.filter(
        installation=installation, fault_key=key, status__in=ACTIVE
    ).first()
    if incident is None:
        incident = new_incident(device, installation, key, category, "customer", description)
    report = Report.objects.create(
        incident=incident,
        reporter=actor,
        category=category,
        description=description,
        location=location_for(installation),
        idempotency_key=idempotency_key,
        request_hash=fingerprint,
    )
    store_attachment(incident, actor, photo, report=report)
    Observation.objects.create(
        incident=incident,
        source_key=f"report:{report.pk}",
        evidence={"report_id": str(report.pk), "category": category},
        observed_at=report.created_at,
    )
    incident.last_seen_at = max(incident.last_seen_at, report.created_at)
    incident.observation_count += 1
    incident.updated_at = timezone.now()
    incident.save(update_fields=["last_seen_at", "observation_count", "updated_at"])
    event(incident, actor, "reported", description, payload={"report_id": str(report.pk)})
    return report, True


@transaction.atomic
@audit_actor
def add_evidence(user, incident_id, notes, idempotency_key, photo=None):
    from .uploads import validate_photo

    photo = validate_photo(photo)
    _, actor, incident = locked_incident(user, incident_id)
    if actor.role != "technician" or incident.assigned_to_id != actor.pk:
        raise PermissionDenied()
    fingerprint = digest(
        {"actor": actor.pk, "notes": notes, "photo": photo["sha256"] if photo else None}
    )
    prior = Evidence.objects.filter(incident=incident, idempotency_key=idempotency_key).first()
    if prior:
        if prior.request_hash != fingerprint:
            raise IncidentConflict("Evidence key conflict.")
        return prior, False
    if incident.status not in {"accepted", "in_progress"}:
        raise IncidentConflict("Accept the job before adding work evidence.")
    evidence = Evidence.objects.create(
        incident=incident,
        author=actor,
        notes=notes,
        assignment_generation=incident.assignment_generation,
        cycle=incident.cycle,
        idempotency_key=idempotency_key,
        request_hash=fingerprint,
    )
    store_attachment(incident, actor, photo, evidence=evidence)
    event(
        incident,
        actor,
        "evidence_added",
        notes,
        payload={"evidence_id": str(evidence.pk)},
        notify=False,
    )
    return evidence, True


@transaction.atomic
@audit_actor
def act(
    user,
    incident_id,
    action,
    reason,
    idempotency_key,
    technician_id=None,
    priority=None,
    verification_notes=None,
    reopen_request_id=None,
):
    device, actor, incident = locked_incident(user, incident_id)
    fingerprint = digest(
        {
            "actor": actor.pk,
            "action": action,
            "reason": reason,
            "technician_id": technician_id,
            "priority": priority,
            "verification_notes": verification_notes,
            "reopen_request_id": reopen_request_id,
        }
    )
    prior = IncidentEvent.objects.filter(incident=incident, idempotency_key=idempotency_key).first()
    if prior:
        if prior.request_hash != fingerprint:
            raise IncidentConflict("Action key conflict.")
        return incident, prior, False
    old = incident.status
    payload = {}
    staff = actor.role in {"administrator", "operator"}
    if action in {"accept", "start", "complete"}:
        if actor.role != "technician" or incident.assigned_to_id != actor.pk:
            raise PermissionDenied()
        expected, target = {
            "accept": ("assigned", "accepted"),
            "start": ("accepted", "in_progress"),
            "complete": ("in_progress", "completed"),
        }[action]
        if old != expected:
            raise IncidentConflict()
        if (
            action == "complete"
            and not Evidence.objects.filter(
                incident=incident,
                author=actor,
                assignment_generation=incident.assignment_generation,
                cycle=incident.cycle,
            ).exists()
        ):
            raise IncidentConflict("Add evidence for this assignment before completing the job.")
        incident.status = target
    elif action == "request_reopen":
        if actor.role != "customer":
            raise PermissionDenied()
        if (
            old not in TERMINAL
            or ReopenRequest.objects.filter(incident=incident, status="pending").exists()
        ):
            raise IncidentConflict(
                "Only a terminal incident without a pending request can be requested for reopening."
            )
        request = ReopenRequest.objects.create(
            incident=incident,
            requester=actor,
            reason=reason,
            idempotency_key=idempotency_key,
            request_hash=fingerprint,
        )
        payload["reopen_request_id"] = str(request.pk)
    else:
        if not staff:
            raise PermissionDenied()
        if action == "triage" and old == "new":
            incident.status = "triaged"
            incident.priority = priority or incident.priority
        elif action == "assign" and old in {
            "triaged",
            "assigned",
            "accepted",
            "in_progress",
            "completed",
        }:
            if incident.installation.valid_to is not None or device.activation == "retired":
                raise IncidentConflict(
                    "Ended installations cannot receive new technician assignments."
                )
            technician = (
                User.objects.select_for_update()
                .filter(pk=technician_id, role="technician", is_active=True, is_phone_verified=True)
                .first()
            )
            if technician is None:
                raise ValidationError({"technician_id": "Select an active verified technician."})
            if old == "assigned" and incident.assigned_to_id == technician.pk:
                raise IncidentConflict("Technician is already assigned.")
            if actor.role == "operator" and technician.branch_id != device.branch_id:
                raise PermissionDenied("Technician is outside your branch.")
            payload.update(
                previous_technician_id=str(incident.assigned_to_id)
                if incident.assigned_to_id
                else None,
                technician_id=str(technician.pk),
            )
            incident.assigned_to, incident.status = technician, "assigned"
            incident.assignment_generation += 1
        elif action == "verify" and old in {"completed", "triaged"}:
            if not verification_notes or len(verification_notes.strip()) < 10:
                raise ValidationError(
                    {"verification_notes": "Record verification evidence (at least 10 characters)."}
                )
            incident.status = "verified"
            payload["verification_notes"] = verification_notes
        elif action == "resolve" and old == "verified":
            incident.status = "resolved"
        elif action == "close" and old == "resolved":
            incident.status = "closed"
        elif action == "dismiss" and old in ACTIVE:
            incident.status = "dismissed"
        elif action == "return_for_rework" and old == "completed":
            if (
                not incident.assigned_to
                or not incident.assigned_to.is_active
                or incident.assigned_to.role != "technician"
                or not incident.assigned_to.is_phone_verified
            ):
                raise IncidentConflict("Reassign an eligible technician before requesting rework.")
            incident.status = "assigned"
            incident.assignment_generation += 1
        elif action in {"reopen", "approve_reopen", "reject_reopen"} and old in TERMINAL:
            request = None
            if action != "reopen":
                request = (
                    ReopenRequest.objects.select_for_update()
                    .filter(pk=reopen_request_id, incident=incident, status="pending")
                    .first()
                )
                if request is None:
                    raise NotFound()
                request.status = "rejected" if action == "reject_reopen" else "approved"
                request.decided_at, request.decided_by, request.decision_reason = (
                    timezone.now(),
                    actor,
                    reason,
                )
                request.save()
                payload["reopen_request_id"] = str(request.pk)
            if action != "reject_reopen":
                if (
                    Incident.objects.filter(
                        installation=incident.installation,
                        fault_key=incident.fault_key,
                        status__in=ACTIVE,
                    )
                    .exclude(pk=incident.pk)
                    .exists()
                ):
                    raise IncidentConflict("Another active incident already covers this fault.")
                incident.status, incident.assigned_to = "triaged", None
                incident.cycle += 1
                if action == "reopen":
                    ReopenRequest.objects.filter(incident=incident, status="pending").update(
                        status="approved",
                        decided_by=actor,
                        decided_at=timezone.now(),
                        decision_reason=reason,
                    )
        else:
            raise IncidentConflict("Action is not permitted from the current incident state.")
    incident.updated_at = timezone.now()
    incident.save(
        update_fields=[
            "status",
            "priority",
            "assigned_to",
            "assignment_generation",
            "cycle",
            "updated_at",
        ]
    )
    record = event(incident, actor, action, reason, old, payload, idempotency_key, fingerprint)
    return incident, record, True
