import mongomock
import pytest
from backend.app.contributions import SaveIssue, UpdateIssue, save, update, listing, plan, remove
from fastapi import HTTPException


def test_journey_and_isolation():
    db = mongomock.MongoClient().test
    user = {'_id':'a','skills':['Python']}
    other = {'_id':'b'}
    body = SaveIssue(issue_url='https://github.com/Owner/Repo/issues/1', title='Fix test', skills=['Python','Git'])
    item = save(body,user,db)
    save(body,user,db)
    assert len(listing(user,db)['items']) == 1
    assert listing(other,db)['items'] == []
    assert plan(item['issue_url'],user,db)['missing_skills'] == ['Git']
    with pytest.raises(HTTPException): update(item['issue_url'],UpdateIssue(status='submitted'),user,db)
    with pytest.raises(HTTPException): remove(item['issue_url'],other,db)
    result = update(item['issue_url'],UpdateIssue(status='submitted',pr_url='https://github.com/owner/repo/pull/2'),user,db)
    assert len(result['history']) == 2
    assert remove(item['issue_url'],user,db)['deleted']


def test_invalid_url():
    with pytest.raises(ValueError): SaveIssue(issue_url='https://example.com/a/b/issues/1',title='bad')
