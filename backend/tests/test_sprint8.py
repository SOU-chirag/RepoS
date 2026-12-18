import pytest
from app.repositories.upload import normalize_member_name, UploadError
from app import database

@pytest.mark.parametrize('name', ['src/CON.txt', 'src/a:b', 'src/file. ', 'src/NUL', 'src/a?b', 'src/../x'])
def test_unsafe_portable_zip_names(name):
    with pytest.raises(UploadError):
        normalize_member_name(name)

def test_ready_when_database_available(client, monkeypatch):
    monkeypatch.setattr(database, 'ping', lambda: True)
    assert client.get('/api/ready').status_code == 200

def test_not_ready_when_database_unavailable(client, monkeypatch):
    monkeypatch.setattr(database, 'ping', lambda: False)
    assert client.get('/api/ready').status_code == 503
