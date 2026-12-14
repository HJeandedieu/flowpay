import inspect
from contextlib import contextmanager
from functools import wraps

from django.db import connection, transaction


@contextmanager
def actor_context(actor, reason=""):
    with transaction.atomic():
        keys = ["flowpay.actor", "flowpay.actor_role", "flowpay.reason"]
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT current_setting(%s,true), current_setting(%s,true), "
                "current_setting(%s,true)",
                keys,
            )
            old = cursor.fetchone()
            cursor.execute(
                "SELECT set_config(%s,%s,true),set_config(%s,%s,true),set_config(%s,%s,true)",
                [keys[0], str(actor.pk), keys[1], actor.role, keys[2], reason[:2000]],
            )
        try:
            yield
        finally:
            if not connection.needs_rollback:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT set_config(%s,%s,true),set_config(%s,%s,true),"
                        "set_config(%s,%s,true)",
                        [keys[0], old[0] or "", keys[1], old[1] or "", keys[2], old[2] or ""],
                    )


def audit_actor(function):
    signature = inspect.signature(function)

    @wraps(function)
    def wrapped(*args, **kwargs):
        values = signature.bind(*args, **kwargs).arguments
        actor = values.get("actor", values.get("user"))
        with actor_context(actor, values.get("reason", "")):
            return function(*args, **kwargs)

    return wrapped


def consistent_snapshot(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        outer = connection.in_atomic_block
        with transaction.atomic():
            if not outer:
                with connection.cursor() as cursor:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            return function(*args, **kwargs)

    return wrapped
