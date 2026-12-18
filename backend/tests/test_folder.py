import io
import zipfile
from fastapi.testclient import TestClient
from app.main import app
from conftest import register


def test_folder_roundtrip(client,logged_in):
    data=io.BytesIO()
    with zipfile.ZipFile(data,"w") as archive:
        archive.writestr("project/src/nested/main.py","print(1)")
    uploaded=client.post("/api/repositories/upload",files={"file":("project.zip",data.getvalue(),"application/zip")},data={"name":"demo"})
    assert uploaded.status_code==202
    url="/api/repositories/"+uploaded.json()["repository"]["id"]+"/download"
    result=client.get(url)
    assert result.status_code==200
    with zipfile.ZipFile(io.BytesIO(result.content)) as z:
        assert z.read("project/src/nested/main.py")==b"print(1)"
    with TestClient(app) as other:
        assert other.get(url).status_code==401
        register(other,name="Other User",email="other@example.org")
        assert other.get(url).status_code==404
