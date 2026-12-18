import pytest
from app.repositories.github_import import GitHubImporter
from app.config import settings

url = "/api/repositories/github/check"

def test_auth(client):
    assert client.post(url,json={}).status_code==401

def test_no_server_token(client,logged_in,monkeypatch):
    monkeypatch.setattr(settings,"GITHUB_TOKEN","z"*40)
    assert client.post(url,json={}).status_code==400
    assert client.post(url,json={"token":"bad"}).status_code==422

@pytest.mark.parametrize("status",[200,401,403])
def test_identity(client,logged_in,monkeypatch,status):
    token="x"*40
    class Reply:
        status_code=status
        headers={}
        def json(self):
            return {"login":"octo","private_email":"hidden"}
    def get(self,path):
        assert self.token==token and path=="/user"
        return Reply()
    monkeypatch.setattr(GitHubImporter,"_api_get",get)
    monkeypatch.setattr(GitHubImporter,"list_user_repos",lambda self:[{"full_name":"octo/demo","can_push":True}])
    r=client.post(url,json={"token":token})
    assert r.status_code==status
    assert token not in r.text and "hidden" not in r.text
    if status==200:
        assert r.json()=={"login":"octo","repositories":[{"name":"octo/demo","writable":True}]}
        assert r.headers["cache-control"]=="no-store"
