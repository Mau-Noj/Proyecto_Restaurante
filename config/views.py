from django.core.cache import cache
from django.db import connection
from django.http import JsonResponse


def healthz(request):
    """Liveness: el proceso HTTP responde; no depende de servicios externos."""
    return JsonResponse({"status": "ok"})


def readyz(request):
    """Readiness: comprueba dependencias sin revelar hosts ni credenciales."""
    checks = {}
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            checks["database"] = cursor.fetchone()[0] == 1
    except Exception:
        checks["database"] = False
    try:
        cache.get("restaurante:readiness")
        checks["cache"] = True
    except Exception:
        checks["cache"] = False
    ready = all(checks.values())
    return JsonResponse(
        {"status": "ok" if ready else "unavailable", "checks": checks}, status=200 if ready else 503
    )
