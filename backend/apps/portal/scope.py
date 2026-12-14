from rest_framework.exceptions import NotFound


def branch_scope(queryset, actor, path="branch_id"):
    return queryset.filter(**{path: actor.branch_id}) if actor.role == "operator" else queryset


def require_branch(actor, device):
    if actor.role == "operator" and actor.branch_id != device.branch_id:
        raise NotFound()
