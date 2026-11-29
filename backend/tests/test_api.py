from datetime import timedelta
import pytest
import os, uuid
from pymongo import MongoClient
import mongomock
from werkzeug.security import generate_password_hash
from app import create_app
from app.models import db, User, Attempt, now

@pytest.fixture
def client():
    mongo = MongoClient(os.environ['TEST_MONGO_URI'], serverSelectionTimeoutMS=5000) if os.getenv('TEST_MONGO_URI') else mongomock.MongoClient()
    database_name='examease_test_'+uuid.uuid4().hex
    app=create_app({'TESTING':True,'SECRET_KEY':'test-secret','MONGO_CLIENT':mongo,'MONGO_DB_NAME':database_name,'RATELIMIT_ENABLED':False})
    try:
        with app.app_context():
            db.init_indexes()
            User.create(name='Admin',email='admin@test.com',password_hash=generate_password_hash('SecurePass123', method='pbkdf2:sha256:1000000'),role='admin')
        yield app.test_client()
    finally:
        # Only this fixture's randomly named database is ever removed.
        mongo.drop_database(database_name)
        mongo.close()


def request(client,path,method='GET',data=None):
    token=client.get('/api/session').json['csrf']
    return client.open('/api'+path,method=method,json=data,headers={'X-CSRF-Token':token})

def admin(client):
    return request(client,'/login','POST',{'email':'admin@test.com','password':'SecurePass123'})

def student(client,email='student@test.com'):
    return request(client,'/register','POST',{'name':'Test Student','email':email,'password':'SecurePass123'})

def make_exam(client,proctored=False):
    admin(client)
    return request(client,'/admin/exams','POST',{'title':'Python Basics','subject':'Programming','duration':1,'description':'Test exam','published':True,'proctored':proctored,'questions':[{'text':'2 + 2?','options':['1','2','3','4'],'correct':3,'marks':5}]}).json

def test_csrf_and_role_separation(client):
    assert client.post('/api/register',json={}).status_code==403
    assert student(client).status_code==201
    assert request(client,'/admin/students').status_code==403
    assert client.get('/api/session').json['user']['role']=='student'
    assert request(client,'/admin/exams','POST',{}).status_code==403

def test_grading_and_private_answers(client):
    exam=make_exam(client)
    student(client)
    assert 'questions' not in request(client,'/exams').json[0]
    a=request(client,f"/exams/{exam['id']}/start",'POST',{}).json
    assert 'correct' not in a['questions'][0]
    qid=str(a['questions'][0]['id'])
    assert request(client,f"/attempts/{a['id']}/answers",'PUT',{'answers':{qid:8}}).status_code==400
    result=request(client,f"/attempts/{a['id']}/submit",'POST',{'answers':{qid:3},'review':[]}).json
    assert result['score']==5
    assert result['questions'][0]['correct']==3
    assert request(client,f"/attempts/{a['id']}/submit",'POST',{'answers':{qid:0}}).json['score']==5

def test_deadline_ignores_late_answers(client):
    exam=make_exam(client); student(client)
    a=request(client,f"/exams/{exam['id']}/start",'POST',{}).json
    qid=str(a['questions'][0]['id'])
    request(client,f"/attempts/{a['id']}/answers",'PUT',{'answers':{qid:3},'review':[]})
    with client.application.app_context():
        Attempt.collection().update_one({'_id':a['id']},{'$set':{'deadline':now()-timedelta(seconds=1)}})
    r=request(client,f"/attempts/{a['id']}/submit",'POST',{'answers':{qid:0},'review':[]}).json
    assert r['submitted_at'] and r['score']==5

def test_consent_warnings_and_ownership(client):
    exam=make_exam(client,True);student(client)
    assert request(client,f"/exams/{exam['id']}/start",'POST',{}).status_code==400
    a=request(client,f"/exams/{exam['id']}/start",'POST',{'consent':True,'camera_ready':True}).json
    assert a['consent_at']
    for _ in range(2): assert request(client,f"/attempts/{a['id']}/proctor",'POST',{'status':'no_face','kind':'no_face'}).status_code==200
    assert len(request(client,f"/attempts/{a['id']}").json['warnings'])==1
    request(client,'/logout','POST');student(client,'other@test.com')
    assert request(client,f"/attempts/{a['id']}").status_code==404
    assert request(client,f"/attempts/{a['id']}/submit",'POST',{}).status_code==404

def test_admin_validation_lock_and_suspend(client):
    exam=make_exam(client); student(client)
    uid=client.get('/api/session').json['user']['id']
    request(client,f"/exams/{exam['id']}/start",'POST',{})
    admin(client)
    assert request(client,f"/admin/exams/{exam['id']}",'DELETE').status_code==409
    exam['duration']=20
    assert request(client,f"/admin/exams/{exam['id']}",'PUT',exam).status_code==409
    assert request(client,f'/admin/students/{uid}','PATCH',{'active':False}).status_code==200
    assert request(client,'/login','POST',{'email':'student@test.com','password':'SecurePass123'}).status_code==401

def test_exam_crud(client):
    exam=make_exam(client)
    exam['title']='Updated exam'
    assert request(client,f"/admin/exams/{exam['id']}",'PUT',exam).json['title']=='Updated exam'
    assert request(client,f"/admin/exams/{exam['id']}",'DELETE').status_code==200
    assert request(client,'/exams').json==[]


def test_unique_email_and_one_attempt(client):
    exam=make_exam(client)
    assert student(client).status_code==201
    assert student(client).status_code==409
    first=request(client,f"/exams/{exam['id']}/start",'POST',{}).json
    second=request(client,f"/exams/{exam['id']}/start",'POST',{}).json
    assert first['id']==second['id']
    assert len(request(client,'/attempts').json)==1


def test_attempt_snapshot_survives_exam_changes(client):
    from app.models import Exam
    exam=make_exam(client);student(client)
    a=request(client,f"/exams/{exam['id']}/start",'POST',{}).json
    with client.application.app_context():
        Exam.collection().update_one({'_id':exam['id']},{'$set':{'title':'Changed title','questions.0.correct':0}})
    qid=str(a['questions'][0]['id'])
    result=request(client,f"/attempts/{a['id']}/submit",'POST',{'answers':{qid:3},'review':[]}).json
    assert result['score']==5
    assert result['exam']['title']=='Python Basics'
    assert result['questions'][0]['correct']==3


def test_worker_retries_if_saved_answers_change(client,monkeypatch):
    from app.services import exams as service
    exam=make_exam(client);student(client)
    a=request(client,f"/exams/{exam['id']}/start",'POST',{}).json
    qid=str(a['questions'][0]['id'])
    original_grade=service.grade
    changed=False
    def racing_grade(attempt,answers):
        nonlocal changed
        score=original_grade(attempt,answers)
        if not changed:
            changed=True
            Attempt.collection().update_one({'_id':attempt.id},{'$set':{'answers':{qid:3}},'$inc':{'revision':1}})
        return score
    monkeypatch.setattr(service,'grade',racing_grade)
    with client.application.app_context():
        row=Attempt.get(a['id'])
        service.finish(row)
        assert row.submitted_at and row.score==5
        service.finish(row)
        assert row.score==5


def test_late_save_cannot_overwrite_saved_answers(client):
    from app.services.exams import save_answers
    exam=make_exam(client);student(client)
    a=request(client,f"/exams/{exam['id']}/start",'POST',{}).json
    qid=str(a['questions'][0]['id'])
    request(client,f"/attempts/{a['id']}/answers",'PUT',{'answers':{qid:3},'review':[]})
    with client.application.app_context():
        stale=Attempt.get(a['id'])
        Attempt.collection().update_one({'_id':a['id']},{'$set':{'deadline':now()-timedelta(seconds=1)}})
        save_answers(stale,{qid:0},[],submit=True)
        assert stale.submitted_at and stale.score==5 and stale.answers=={qid:3}


def test_cli_indexes_and_seed(client):
    runner=client.application.test_cli_runner()
    assert runner.invoke(args=['init-db']).exit_code==0
    assert runner.invoke(args=['seed-demo']).exit_code==0
    admin(client)
    exams=request(client,'/exams').json
    assert len(exams)==3
    assert all(len(e['questions'])==2 for e in exams)


def assessment(client,questions=None,**overrides):
    admin(client)
    payload=dict(title='Assigned assessment',subject='Science',duration=30,description='Answer every question.',published=True,proctored=False,assignment_required=True,pass_percentage=70,questions=questions or [dict(type='mcq',text='2 + 2?',options=['1','2','3','4'],correct=3,marks=5)])
    payload.update(overrides)
    result=request(client,'/admin/exams','POST',payload)
    assert result.status_code==200, result.json
    return result.json


def assign(client,eid,uid,start_offset=-1,end_offset=10):
    return request(client,f'/admin/exams/{eid}/assignments','POST',dict(user_id=uid,starts_at=(now()+timedelta(minutes=start_offset)).isoformat()+'Z',ends_at=(now()+timedelta(minutes=end_offset)).isoformat()+'Z'))


def login_student(client):
    return request(client,'/login','POST',{'email':'student@test.com','password':'SecurePass123'})


def test_assignment_access_and_future_slot(client):
    e=assessment(client)
    uid=student(client).json['user']['id']
    assert request(client,'/exams').json==[]
    assert request(client,f"/exams/{e['id']}/start",'POST',{}).status_code==403
    assert assign(client,e['id'],uid).status_code==403
    admin(client)
    assert assign(client,e['id'],uid,10,30).status_code==200
    login_student(client)
    available=request(client,'/exams').json[0]
    assert available['availability']=='upcoming' and available['slot']
    assert 'assignments' not in available and 'questions' not in available
    assert request(client,f"/exams/{e['id']}/start",'POST',{}).status_code==403


def test_open_slot_caps_timer_and_locks_assignment(client):
    e=assessment(client);uid=student(client).json['user']['id'];admin(client)
    result=assign(client,e['id'],uid,-1,5)
    assert result.status_code==200
    slot=result.json['assignments'][str(uid)]
    login_student(client)
    a=request(client,f"/exams/{e['id']}/start",'POST',{}).json
    assert a['deadline']==slot['ends_at']
    admin(client)
    assert assign(client,e['id'],uid,-1,20).status_code==409
    assert request(client,f"/admin/exams/{e['id']}/assignments/{uid}",'DELETE').status_code==409
    from app.models import Exam
    with client.application.app_context():
        Attempt.collection().update_one({'_id':a['id']},{'$set':{'deadline':now()-timedelta(seconds=1)}})
    login_student(client)
    expired=request(client,f"/attempts/{a['id']}/answers",'PUT',{'answers':{'1':3},'review':[]}).json
    assert expired['submitted_at'] and expired['score']==0 and expired['qualified'] is False


def test_slot_validation_and_removal(client):
    e=assessment(client);uid=student(client).json['user']['id'];admin(client)
    assert assign(client,e['id'],uid,10,5).status_code==400
    assert assign(client,e['id'],uid,-20,-5).status_code==400
    assert request(client,f"/admin/exams/{e['id']}/assignments",'POST',dict(user_id=uid,starts_at='2027-01-01T10:00',ends_at='2027-01-01T11:00')).status_code==400
    assert assign(client,e['id'],uid).status_code==200
    assert request(client,f"/admin/exams/{e['id']}/assignments/{uid}",'DELETE').status_code==200
    login_student(client)
    assert request(client,'/exams').json==[]


def test_mixed_test_manual_grading_and_qualification(client):
    questions=[dict(type='mcq',text='2 + 2?',options=['1','2','3','4'],correct=3,marks=5),dict(type='short_answer',text='Explain photosynthesis.',marks=5,model_answer='Plants convert light to chemical energy.'),dict(type='essay',text='Discuss climate change.',marks=10,model_answer='Use evidence and explain mechanisms.')]
    e=assessment(client,questions,assignment_required=False)
    student(client)
    a=request(client,f"/exams/{e['id']}/start",'POST',{}).json
    assert a['exam']['exam_type']=='mixed'
    assert all('correct' not in q and 'model_answer' not in q for q in a['questions'])
    answer_payload={'answers':{'1':3,'2':'Plants use light.','3':'Greenhouse gases increase temperatures.'},'review':[2]}
    a=request(client,f"/attempts/{a['id']}/submit",'POST',answer_payload).json
    assert a['score']==5 and a['grading_status']=='pending_review' and a['qualified'] is None
    assert all('correct' not in q and 'model_answer' not in q for q in a['questions'])
    assert request(client,f"/admin/attempts/{a['id']}/grade",'POST',{}).status_code==403
    admin(client)
    a=request(client,'/attempts').json[0]
    assert a['questions'][1]['model_answer']
    endpoint=f"/admin/attempts/{a['id']}/grade"
    assert request(client,endpoint,'POST',dict(marks={'2':6,'3':8},revision=a['revision'])).status_code==400
    assert request(client,endpoint,'POST',dict(marks={'2':4},revision=a['revision'])).status_code==400
    graded=request(client,endpoint,'POST',dict(marks={'2':4,'3':8},feedback='Good use of evidence.',revision=a['revision'])).json
    assert graded['score']==17 and graded['qualified'] is True and graded['grading_status']=='graded'
    assert request(client,endpoint,'POST',dict(marks={'2':0,'3':0},revision=a['revision'])).status_code==409
    login_student(client)
    result=request(client,f"/attempts/{a['id']}").json
    assert result['score']==17 and result['feedback']=='Good use of evidence.' and result['manual_marks']=={'2':4,'3':8}


def test_descriptive_validation_and_auto_submission(client):
    e=assessment(client,[dict(type='short_answer',text='Explain your reasoning.',marks=10,model_answer='Valid reasoning.')],assignment_required=False)
    student(client)
    a=request(client,f"/exams/{e['id']}/start",'POST',{}).json
    assert request(client,f"/attempts/{a['id']}/answers",'PUT',{'answers':{'1':0}}).status_code==400
    assert request(client,f"/attempts/{a['id']}/answers",'PUT',{'answers':{'1':'x'*2001}}).status_code==400
    assert request(client,f"/attempts/{a['id']}/answers",'PUT',{'answers':{'1':'My explanation.'}}).status_code==200
    from app.services.exams import finish
    with client.application.app_context():
        Attempt.collection().update_one({'_id':a['id']},{'$set':{'deadline':now()-timedelta(seconds=1)}})
        finish(Attempt.get(a['id']))
    result=request(client,f"/attempts/{a['id']}").json
    assert result['grading_status']=='pending_review' and result['qualified'] is None
    assert result['answers']=={'1':'My explanation.'}


def test_mcq_cutoff_and_legacy_edit(client):
    e=assessment(client,assignment_required=False,pass_percentage=100)
    student(client)
    a=request(client,f"/exams/{e['id']}/start",'POST',{}).json
    result=request(client,f"/attempts/{a['id']}/submit",'POST',{'answers':{'1':3},'review':[]}).json
    assert result['grading_status']=='graded' and result['qualified'] is True
    admin(client)
    e['pass_percentage']=50
    assert request(client,f"/admin/exams/{e['id']}",'PUT',e).status_code==409
    legacy=make_exam(client)
    student(client,'legacy@test.com')
    request(client,f"/exams/{legacy['id']}/start",'POST',{})
    admin(client)
    legacy['title']='Updated legacy title'
    assert request(client,f"/admin/exams/{legacy['id']}",'PUT',legacy).status_code==200


def test_production_frontend_health_and_api_boundaries(tmp_path,monkeypatch):
    root=tmp_path/'dist'
    (root/'assets').mkdir(parents=True)
    (root/'index.html').write_text('<!doctype html><title>ExamEase</title>')
    (root/'assets'/'app.js').write_text('console.log("ExamEase")')
    monkeypatch.setenv('FRONTEND_DIST',str(root))
    app=create_app({'TESTING':True,'SECRET_KEY':'test-secret','MONGO_CLIENT':mongomock.MongoClient(),'MONGO_DB_NAME':'frontend_test','RATELIMIT_ENABLED':False})
    c=app.test_client()
    assert c.get('/').status_code==200
    assert b'ExamEase' in c.get('/results').data
    assert c.get('/assets/app.js').status_code==200
    assert c.get('/assets/missing.js').status_code==404
    assert c.get('/api/missing').status_code==404
    assert c.get('/api/missing').is_json
    assert c.get('/healthz').json=={'status':'ok'}
    assert c.get('/').headers['X-Content-Type-Options']=='nosniff'
