

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient
from app.main import app
from app.enterprise import get_current_user, get_db

@pytest.fixture
def team():
    a,b = ObjectId(),ObjectId()
    get_db().users.insert_many([dict(_id=a,email="a@example.org"),dict(_id=b,email="b@example.org")])
    actor = {"_id":a}
    app.dependency_overrides[get_current_user] = lambda: actor
    c = TestClient(app,headers={"x-repolens":"workspace"})
    base = "/api/orgs/"+c.post("/api/orgs",json={"value":"Team"}).json()["id"]
    try:
        yield c,base,actor,b
    finally:
        app.dependency_overrides.pop(get_current_user,None)

def test_isolation(team):
    c,url,actor,b = team
    assert c.get(url).json()["role"]=="owner"
    actor["_id"]=b
    assert c.get(url).status_code==404
    assert c.get("/api/orgs").json()==[]
    assert c.post("/api/orgs",headers={"x-repolens":""},json={"value":"x"}).status_code==403

def test_login_required():
    assert TestClient(app).get("/api/orgs").status_code==401





def member(c,url,role):
    return c.post(url+"/employees",json={"value":"b@example.org","option":role})

def test_roles(team):
    c,url,actor,b=team
    a=actor["_id"]
    assert member(c,url,"developer").status_code==200
    actor["_id"]=b
    assert member(c,url,"admin").status_code==403
    actor["_id"]=a
    assert member(c,url,"remove").status_code==200
    actor["_id"]=b
    assert c.get(url).status_code==404



@pytest.fixture
def repo(team):
    c,url,actor,b=team
    rid=ObjectId()
    get_db().repositories.insert_one(dict(_id=rid,user_id=actor["_id"],status="ready",version=1,
        github={"full_name":"acme/test","private":True}))
    r=c.post(url+"/repos",json={"value":str(rid),"option":"share"})
    assert r.json()[0]["private"]
    return str(rid)

def test_revoke(team,repo):
    c,url,actor,b=team
    assert c.post(url+"/repos",json={"value":repo,"option":"revoke"}).json()==[]
    actor["_id"]=b
    assert c.post(url+"/repos",json={"option":"list"}).status_code==404



@pytest.fixture
def code(team,repo,monkeypatch):
    from app import enterprise as ent
    _,_,actor,_=team
    root=ent.get_service().storage.current_dir(actor["_id"],repo)
    root.mkdir(parents=True)
    for path,text in [("main.py","import util\npassword=bad"),("util.py","def run(): pass"),("README.md","Run main.py")]:
        (root/path).write_text(text)
        get_db().repository_files.insert_one(dict(user_id=actor["_id"],repo_id=ObjectId(repo),path=path))
    monkeypatch.setenv("ENTERPRISE_AI","true")
    def model(self,system,prompt,limit):
        assert "password=bad" not in prompt
        return "Check main.py"
    monkeypatch.setattr(ent.LLMHelper,"chat",model)
    return repo

def test_ask(team,code,monkeypatch):
    c,url,actor,b=team
    data={"target":code,"value":"What is main?"}
    assert c.post(url+"/ask",json=data).json()["sources"]
    assert len(c.get(url+"/answers").json())==1
    monkeypatch.delenv("ENTERPRISE_AI")
    assert c.post(url+"/ask",json=data).status_code==503
    actor["_id"]=b
    assert c.get(url+"/answers").status_code==404



def test_onboard(team,code):
    c,url,*_=team
    assert c.post(url+"/onboard",json={"target":code,"value":"Junior Python"}).json()["kind"]=="onboard"
    assert get_db().learning.count_documents({})==1



def test_review(team,code,monkeypatch):
    from app import enterprise as ent
    c,url,*_=team
    monkeypatch.setattr(ent,"user_token",lambda u:"test")
    class Response:
        status_code=200
        def json(self):return [{"filename":"main.py","patch":"+import util"}]
    monkeypatch.setattr(ent.requests,"get",lambda *a,**k:Response())
    assert c.post(url+"/review",json={"target":code,"value":"3"}).json()["sources"]==["main.py"]
    assert c.post(url+"/review",json={"target":code,"value":"bad"}).status_code==422



def test_impact(team,code):
    c,url,*_=team
    assert c.post(url+"/impact",json={"target":code,"value":"util.py"}).json()["affected"]==["main.py"]



def test_task(team):
    c,url,actor,b=team
    member(c,url,"developer")
    row=c.post(url+"/tasks",json={"value":"Test","target":str(b),"option":"create"}).json()[0]
    other="/api/orgs/"+c.post("/api/orgs",json={"value":"Second"}).json()["id"]
    change={"value":row["id"],"option":"done"}
    assert c.post(other+"/tasks",json=change).status_code==404
    actor["_id"]=b
    assert c.post(url+"/tasks",json=change).json()[0]["status"]=="done"



def test_articles(team):
    c,url,actor,b=team
    post={"option":"publish","target":"Ops","value":"Build [api]"}
    assert c.post(url+"/kb",json=post).status_code==200
    assert len(c.post(url+"/kb",json={"option":"search","value":"[api]"}).json())==1
    member(c,url,"viewer")
    actor["_id"]=b
    assert c.post(url+"/kb",json=post).status_code==403
    assert len(c.post(url+"/kb",json={"option":"list"}).json())==1



def test_ops(team,code):
    from app.enterprise import get_service
    c,url,actor,b=team
    body={"target":code,"value":"How to deploy?"}
    assert c.post(url+"/devops",json=body).status_code==422
    (get_service().storage.current_dir(actor["_id"],code)/"Dockerfile").write_text("FROM python:3.12")
    get_db().repository_files.insert_one(dict(user_id=actor["_id"],repo_id=ObjectId(code),path="Dockerfile"))
    assert c.post(url+"/devops",json=body).json()["sources"]==["Dockerfile"]



def test_security(team):
    c,url,actor,b=team
    a=actor["_id"]
    member(c,url,"viewer")
    actor["_id"]=b
    assert c.post(url+"/security",json={}).status_code==403
    actor["_id"]=a
    rows=c.post(url+"/security",json={}).json()
    assert rows[0]["denied"]==1
    assert any(r.get("actor")==str(b) for r in rows)



def test_operations(team):
    from app.database import create_indexes
    create_indexes()
    c,url,actor,b=team
    assert c.post(url+"/operations",json={}).json()["members"]==1
    member(c,url,"developer")
    actor["_id"]=b
    assert c.post(url+"/operations",json={}).status_code==403

def test_version_invalidates_share(team,code):
    c,url,actor,b=team
    get_db().repositories.update_one({"_id":ObjectId(code)},{"$inc":{"version":1}})
    assert c.post(url+"/ask",json={"target":code,"value":"test"}).status_code==404


def test_cookie_boundary(client,logged_in):
    from conftest import register
    headers={"X-RepoLens":"workspace"}
    r=client.post("/api/orgs",headers=headers,json={"value":"Private"})
    assert r.status_code==200
    org="/api/orgs/"+r.json()["id"]
    with TestClient(app) as other:
        register(other,name="Other User",email="second@example.org")
        assert other.get(org).status_code==404
        def grant(role):
            result=client.post(org+"/employees",headers=headers,json={"value":"second@example.org","option":role})
            assert result.status_code==200
        grant("viewer")
        assert other.get(org).json()["role"]=="viewer"
        assert other.post(org+"/security",headers=headers,json={}).status_code==403
        grant("remove")
        assert other.get(org).status_code==404

def test_history_requires_same_version(team,code):
    c,url,actor,b=team
    assert c.post(url+"/ask",json={"value":"main","target":code}).status_code==200
    get_db().repositories.update_one({"_id":ObjectId(code)},{"$inc":{"version":1}})
    assert c.post(url+"/repos",json={"option":"share","value":code}).status_code==200
    assert c.get(url+"/answers").json()==[]

def test_task_viewer_denied(team):
    c,url,actor,b=team
    member(c,url,"viewer")
    actor["_id"]=b
    assert c.post(url+"/tasks",json={"option":"create","value":"x","target":str(b)}).status_code==403
