import pytest
from django.urls import reverse


@pytest.mark.django_db
def test_readiness_checks_database_and_cache(client):
    response = client.get(reverse("readyz"))
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": True, "cache": True}}


@pytest.mark.django_db
def test_readiness_returns_503_without_disclosing_errors(client, monkeypatch):
    def fail(*args, **kwargs):
        raise ConnectionError("private-redis-host")

    monkeypatch.setattr("config.views.cache.get", fail)
    response = client.get(reverse("readyz"))
    assert response.status_code == 503
    assert response.json()["checks"]["cache"] is False
    assert "private-redis-host" not in response.content.decode()
