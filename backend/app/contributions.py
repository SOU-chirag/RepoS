"""Sprint 6: private contribution journal and profile-based preparation plans."""
import re
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from typing import Literal
from .auth.security import get_current_user
from .database import get_db
from .store import utcnow

router = APIRouter(prefix='/api/contributions', tags=['contributions'])
Status = Literal['saved', 'preparing', 'in_progress', 'submitted', 'merged', 'closed']

def github_url(value, kind):
    match = re.fullmatch(r'https://github\.com/([\w.-]+)/([\w.-]+)/'+kind+r'/([1-9]\d*)/?', value.strip(), re.ASCII)
    if not match:
        raise ValueError('Enter a public GitHub '+kind+' URL')
    return 'https://github.com/'+ '/'.join([match[1].lower(), match[2].lower(), kind, match[3]])

class SaveIssue(BaseModel):
    issue_url: str = Field(max_length=500)
    title: str = Field(min_length=1, max_length=300)
    skills: list[str] = Field(default_factory=list, max_length=20)
    difficulty: str = Field(default='unknown', max_length=40)
    @field_validator('issue_url')
    @classmethod
    def validate_url(cls, v): return github_url(v, 'issues')
    @field_validator('skills')
    @classmethod
    def validate_skills(cls, v):
        if any(len(s)>80 for s in v): raise ValueError('Skill too long')
        return list(dict.fromkeys(s.strip() for s in v if s.strip()))

class UpdateIssue(BaseModel):
    status: Status
    pr_url: str = Field(default='', max_length=500)
    @field_validator('pr_url')
    @classmethod
    def validate_pr(cls, v): return github_url(v, 'pull') if v.strip() else ''

DOCS = {'python':'https://docs.python.org/3/tutorial/', 'javascript':'https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide', 'typescript':'https://www.typescriptlang.org/docs/', 'django':'https://docs.djangoproject.com/', 'react':'https://react.dev/learn', 'git':'https://git-scm.com/doc', 'fastapi':'https://fastapi.tiangolo.com/tutorial/', 'mongodb':'https://www.mongodb.com/docs/'}

def roadmap(issue, user):
    known = {s.strip().casefold() for s in user.get('skills', [])}
    missing = [s for s in issue.get('skills', []) if s.casefold() not in known]
    level = user.get('experience_level', 'beginner')
    hours = 2 + len(missing)* (4 if level=='beginner' else 2)
    return {'missing_skills': missing, 'estimated_hours': hours, 'difficulty': 'high' if hours>=14 else 'moderate' if hours>=6 else 'low', 'steps': [{'task':'Practice '+s, 'documentation': DOCS.get(s.casefold(), 'https://docs.github.com/en/get-started')} for s in missing] + [{'task':'Read contribution guidelines, reproduce the issue, implement and test a small change', 'documentation':'https://docs.github.com/en/get-started/exploring-projects-on-github/contributing-to-open-source'}], 'note':'Heuristic estimate based on saved issue skills and profile; not a verified assessment.'}

def public(doc):
    return {k:v for k,v in doc.items() if k not in ('_id','user_id')}

@router.get('')
def listing(user=Depends(get_current_user), db=Depends(get_db)):
    return {'items':[public(d) for d in db.contributions.find({'user_id':str(user['_id'])}).sort('updated_at',-1).limit(500)]}

@router.post('')
def save(body: SaveIssue, user=Depends(get_current_user), db=Depends(get_db)):
    key={'user_id':str(user['_id']), 'issue_url':body.issue_url}
    now=utcnow()
    db.contributions.update_one(key, {'$setOnInsert':{**body.model_dump(), 'status':'saved','pr_url':'','created_at':now,'updated_at':now,'history':[{'status':'saved','at':now}]}}, upsert=True)
    return public(db.contributions.find_one(key))

@router.patch('/item')
def update(issue_url: str, body: UpdateIssue, user=Depends(get_current_user), db=Depends(get_db)):
    key={'user_id':str(user['_id']), 'issue_url':issue_url}
    if body.status in ('submitted','merged') and not body.pr_url: raise HTTPException(422,'A PR URL is required')
    if body.pr_url and body.pr_url.split('/pull/')[0]!=issue_url.split('/issues/')[0]: raise HTTPException(422,'PR must belong to the same repository')
    now=utcnow()
    result=db.contributions.update_one(key, {'$set':{**body.model_dump(),'updated_at':now},'$push':{'history':{'$each':[{'status':body.status,'pr_url':body.pr_url,'at':now}], '$slice':-100}}})
    if not result.matched_count: raise HTTPException(404,'Issue not found')
    return public(db.contributions.find_one(key))

@router.delete('/item')
def remove(issue_url: str, user=Depends(get_current_user), db=Depends(get_db)):
    if not db.contributions.delete_one({'user_id':str(user['_id']),'issue_url':issue_url}).deleted_count: raise HTTPException(404,'Issue not found')
    return {'deleted':True}

@router.get('/roadmap')
def plan(issue_url: str, user=Depends(get_current_user), db=Depends(get_db)):
    issue=db.contributions.find_one({'user_id':str(user['_id']),'issue_url':issue_url})
    if not issue: raise HTTPException(404,'Issue not found')
    return roadmap(issue,user)

def apply_feedback(db, user_id, recs):
    from .store import to_oid
    ratings={}
    for row in db.feedback.find({'user_id':to_oid(user_id)}).sort('created_at',-1).limit(500):
        if isinstance(row.get('helpful'),bool): ratings.setdefault(row.get('issue_url'),row['helpful'])
    for rec in recs:
        rating=ratings.get(rec['issue_url'])
        rec['feedback_adjustment']= 5 if rating is True else -5 if rating is False else 0
    return sorted(recs,key=lambda r:-(r['match_score']+r['feedback_adjustment']))
