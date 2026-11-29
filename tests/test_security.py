import json
import secrets

import anyio
import pytest
from fastapi.testclient import TestClient

from clouddesk.security import RequestSizeLimitMiddleware
from main import MAX_FILE_SIZE, MAX_JSON_BODY_SIZE, MAX_MULTIPART_OVERHEAD, app


@pytest.fixture
def client(monkeypatch):
    key = secrets.token_urlsafe(32)
    monkeypatch.setenv("CLOUDDESK_API_KEY", key)
    with TestClient(app, headers={"Authorization": f"Bearer {key}"}) as client:
        yield client


def _assert_base_security_headers(response):
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["cache-control"] == "no-store"


def test_security_headers_on_api_routes(client):
    response = client.get("/health")

    assert response.status_code == 200
    _assert_base_security_headers(response)
    assert (
        response.headers["content-security-policy"]
        == "default-src 'none'; frame-ancestors 'none'"
    )


def test_security_headers_on_error_responses(client):
    client.headers.pop("Authorization")
    response = client.get("/documents/invalid")

    assert response.status_code == 401
    _assert_base_security_headers(response)
    assert (
        response.headers["content-security-policy"]
        == "default-src 'none'; frame-ancestors 'none'"
    )


def test_docs_keeps_base_headers_without_blocking_swagger_csp(client):
    response = client.get("/docs")

    assert response.status_code == 200
    _assert_base_security_headers(response)
    assert "content-security-policy" not in response.headers


def test_oversized_json_request_rejected_by_content_length(client):
    body = b"x" * (MAX_JSON_BODY_SIZE + 1)

    response = client.post(
        "/requests",
        content=body,
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 413
    assert response.json() == {
        "detail": "La requête dépasse la taille maximale autorisée."
    }
    _assert_base_security_headers(response)


def test_oversized_document_body_rejected_by_content_length(client):
    body = b"x" * (MAX_FILE_SIZE + MAX_MULTIPART_OVERHEAD + 1)

    response = client.post(
        "/documents",
        content=body,
        headers={"Content-Type": "multipart/form-data; boundary=test"},
    )

    assert response.status_code == 413
    assert response.json() == {
        "detail": "La requête dépasse la taille maximale autorisée."
    }
    _assert_base_security_headers(response)


def test_chunked_oversized_request_rejected_without_content_length(client):
    def huge_stream():
        for _ in range(16):
            yield b"a" * 8192

    response = client.post(
        "/requests",
        content=huge_stream(),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 413
    assert response.json() == {
        "detail": "La requête dépasse la taille maximale autorisée."
    }
    _assert_base_security_headers(response)


def test_chunked_oversized_document_rejected_without_content_length(client):
    chunk = b"a" * (256 * 1024)

    def huge_multipart_stream():
        yield (
            b"--testboundary\r\n"
            b'Content-Disposition: form-data; name="file"; filename="big.bin"\r\n'
            b"Content-Type: application/octet-stream\r\n\r\n"
        )
        for _ in range(25):
            yield chunk
        yield b"\r\n--testboundary--\r\n"

    response = client.post(
        "/documents",
        content=huge_multipart_stream(),
        headers={"Content-Type": "multipart/form-data; boundary=testboundary"},
    )

    assert response.status_code == 413
    assert response.json() == {
        "detail": "La requête dépasse la taille maximale autorisée."
    }
    _assert_base_security_headers(response)


def test_size_limit_middleware_stops_reading_stream_immediately():
    chunks_read = 0
    sent_messages = []

    async def streaming_app(scope, receive, send):
        while True:
            message = await receive()
            if not message.get("more_body", False):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    async def receive():
        nonlocal chunks_read
        chunks_read += 1
        return {
            "type": "http.request",
            "body": b"a" * 1024,
            "more_body": chunks_read < 20,
        }

    async def send(message):
        sent_messages.append(message)

    middleware = RequestSizeLimitMiddleware(streaming_app, default_max_bytes=2048)
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/requests",
        "headers": [],
    }

    anyio.run(middleware, scope, receive, send)

    assert chunks_read == 3
    assert sent_messages[0]["status"] == 413
    assert json.loads(sent_messages[1]["body"]) == {
        "detail": "La requête dépasse la taille maximale autorisée."
    }


@pytest.mark.parametrize(
    "headers",
    [
        [(b"content-length", b"not-a-number")],
        [(b"content-length", b"-1")],
        [(b"content-length", b"10"), (b"content-length", b"10")],
    ],
)
def test_invalid_content_length_headers_return_400(headers):
    called = False

    async def dummy_app(scope, receive, send):
        nonlocal called
        called = True

    middleware = RequestSizeLimitMiddleware(dummy_app, default_max_bytes=1024)
    sent_messages = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent_messages.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/requests",
        "headers": headers,
    }

    anyio.run(middleware, scope, receive, send)

    assert not called
    assert sent_messages[0]["status"] == 400
    assert json.loads(sent_messages[1]["body"]) == {
        "detail": "En-tête Content-Length invalide."
    }
