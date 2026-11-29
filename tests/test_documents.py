import secrets
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from azure.core.exceptions import AzureError, ResourceNotFoundError
from fastapi.testclient import TestClient

from main import MAX_FILE_SIZE, app


@pytest.fixture
def client(monkeypatch):
    key = secrets.token_urlsafe(32)
    monkeypatch.setenv("CLOUDDESK_API_KEY", key)
    with TestClient(app, headers={"Authorization": f"Bearer {key}"}) as client:
        yield client


@pytest.fixture
def storage(monkeypatch):
    monkeypatch.setenv(
        "AZURE_STORAGE_ACCOUNT_URL",
        "https://example.blob.core.windows.net",
    )

    # Remplacer l'authentification et le client Azure pour ces tests.
    monkeypatch.setattr("main.DefaultAzureCredential", MagicMock())

    service = MagicMock()
    service_factory = MagicMock()
    service_factory.return_value.__enter__.return_value = service
    monkeypatch.setattr("main.BlobServiceClient", service_factory)

    return service


def test_upload_document(client, storage):
    response = client.post(
        "/documents",
        files={"file": ("rapport.txt", b"Bonjour CloudDesk", "text/plain")},
    )

    assert response.status_code == 201
    result = response.json()
    assert result["filename"] == "rapport.txt"
    assert result["size"] == len(b"Bonjour CloudDesk")
    storage.get_blob_client.assert_called_once_with(
        container="documents",
        blob=f"uploads/{result['id']}",
    )
    storage.get_blob_client.return_value.upload_blob.assert_called_once_with(
        b"Bonjour CloudDesk",
        overwrite=False,
    )


def test_download_document(client, storage):
    document_id = str(uuid4())
    blob = storage.get_blob_client.return_value
    blob.download_blob.return_value.readall.return_value = b"Bonjour CloudDesk"

    response = client.get(f"/documents/{document_id}")

    assert response.status_code == 200
    assert response.content == b"Bonjour CloudDesk"
    assert "attachment" in response.headers["content-disposition"]
    storage.get_blob_client.assert_called_once_with(
        container="documents",
        blob=f"uploads/{document_id}",
    )


@pytest.mark.parametrize("authorization", [None, "Bearer invalid", "Basic invalid"])
def test_unauthorized_upload_cannot_write(client, storage, authorization):
    client.headers.pop("Authorization")
    headers = {} if authorization is None else {"Authorization": authorization}

    response = client.post(
        "/documents",
        files={"file": ("rapport.txt", b"Bonjour", "text/plain")},
        headers=headers,
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    storage.get_blob_client.assert_not_called()


@pytest.mark.parametrize("authorization", [None, "Bearer invalid"])
def test_unauthorized_download_cannot_access_storage(client, storage, authorization):
    client.headers.pop("Authorization")
    headers = {} if authorization is None else {"Authorization": authorization}

    response = client.get(f"/documents/{uuid4()}", headers=headers)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    storage.get_blob_client.assert_not_called()


def test_unconfigured_api_key_fails_closed_on_documents(client, storage, monkeypatch):
    monkeypatch.delenv("CLOUDDESK_API_KEY")

    response = client.get(f"/documents/{uuid4()}")

    assert response.status_code == 503
    storage.get_blob_client.assert_not_called()


@pytest.mark.parametrize(
    ("error_code", "status_code", "message"),
    [
        ("BlobNotFound", 404, "Document introuvable."),
        ("ContainerNotFound", 503, "Impossible de télécharger le document."),
    ],
)
def test_document_download_distinguishes_missing_blob_from_missing_container(
    client, storage, error_code, status_code, message
):
    error = ResourceNotFoundError("Internal storage error with sensitive details")
    error.error_code = error_code
    storage.get_blob_client.return_value.download_blob.side_effect = error

    response = client.get(f"/documents/{uuid4()}")

    assert response.status_code == status_code
    assert response.json() == {"detail": message}


def test_download_rejects_invalid_uuid(client, storage):
    response = client.get("/documents/invalid")

    assert response.status_code == 422
    storage.get_blob_client.assert_not_called()


def test_download_rejects_oversized_blob(client, storage):
    blob = storage.get_blob_client.return_value
    blob.download_blob.return_value.readall.return_value = b"x" * (MAX_FILE_SIZE + 1)

    response = client.get(f"/documents/{uuid4()}")

    assert response.status_code == 413


def test_upload_without_configuration(client, monkeypatch):
    monkeypatch.delenv("AZURE_STORAGE_ACCOUNT_URL", raising=False)

    response = client.post(
        "/documents",
        files={"file": ("rapport.txt", b"Bonjour", "text/plain")},
    )

    assert response.status_code == 503


def test_upload_empty_file_is_rejected(client, storage):
    response = client.post(
        "/documents",
        files={"file": ("empty.txt", b"", "text/plain")},
    )

    assert response.status_code == 400
    storage.get_blob_client.assert_not_called()


def test_upload_too_large(client, storage):
    response = client.post(
        "/documents",
        files={"file": ("large.bin", b"x" * (MAX_FILE_SIZE + 1))},
    )

    assert response.status_code == 413
    storage.get_blob_client.assert_not_called()


def test_upload_storage_error_does_not_leak_sdk_details(client, storage):
    storage.get_blob_client.return_value.upload_blob.side_effect = AzureError(
        "Internal storage error with sensitive details"
    )

    response = client.post(
        "/documents",
        files={"file": ("rapport.txt", b"Bonjour", "text/plain")},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "Impossible d'envoyer le document au stockage."}
