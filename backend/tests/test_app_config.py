"""App-level configuration a frontend and a host depend on: where .env is read from, and CORS."""

import pytest
from fastapi.testclient import TestClient

from app.config import ENV_FILE, CorsSettings
from app.main import create_app


def test_the_env_file_is_backend_dot_env_whatever_the_working_directory():
    assert ENV_FILE.name == ".env" and ENV_FILE.parent.name == "backend" and ENV_FILE.is_absolute()


@pytest.mark.parametrize(("raw", "expected"), [("", []), (" http://localhost:3000/ , https://app.example.org ", ["http://localhost:3000", "https://app.example.org"])])
def test_cors_origins_are_parsed_from_a_comma_separated_list(settings, raw, expected):
    assert settings.model_copy(update={"cors_origins": raw}).cors_origin_list == expected


def test_reading_cors_settings_never_fails_without_other_configuration(monkeypatch):
    monkeypatch.delenv("NCBI_EMAIL", raising=False)
    assert CorsSettings(_env_file=None).cors_origin_list == []


def test_a_configured_origin_may_call_the_api_from_a_browser(settings):
    app = create_app(settings.model_copy(update={"cors_origins": "http://localhost:3000"}))
    with TestClient(app) as client:
        allowed = client.options("/research", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST",
                                                       "Access-Control-Request-Headers": "content-type"})
        other = client.get("/health", headers={"Origin": "https://evil.example"})

    assert allowed.status_code == 200 and allowed.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert "access-control-allow-origin" not in other.headers


def test_without_configured_origins_no_cors_headers_are_sent(settings):
    with TestClient(create_app(settings)) as client:
        response = client.get("/health", headers={"Origin": "http://localhost:3000"})
    assert response.status_code == 200 and "access-control-allow-origin" not in response.headers
