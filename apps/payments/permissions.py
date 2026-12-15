from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import redirect

from apps.employees.models import Employee


def can_manage(user):
    employee = getattr(user, "employee_profile", None)
    return user.is_authenticated and (
        user.is_staff
        or user.is_superuser
        or (employee is not None and employee.position == Employee.Position.GERENTE)
    )


def can_collect(user):
    employee = getattr(user, "employee_profile", None)
    return can_manage(user) or (
        user.is_authenticated
        and employee is not None
        and employee.position in (Employee.Position.CAJERO, Employee.Position.MESERO)
    )


def payment_access(*, management=False):
    def decorator(view):
        @wraps(view)
        @login_required(login_url="accounts:login_empleado")
        def wrapped(request, *args, **kwargs):
            permitted = can_manage(request.user) if management else can_collect(request.user)
            if not permitted:
                raise PermissionDenied
            try:
                return view(request, *args, **kwargs)
            except ValidationError as exc:
                for message in exc.messages:
                    messages.error(request, message)
                if "pk" in kwargs:
                    return redirect("payments:bill_detail", pk=kwargs["pk"])
                if "number" in kwargs:
                    return redirect("tables:detail", number=kwargs["number"])
                return redirect("payments:takeout_cart")

        return wrapped

    return decorator
