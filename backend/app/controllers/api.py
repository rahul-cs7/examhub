import re, secrets, uuid
from functools import wraps
from datetime import timedelta, datetime, timezone
from flask import Blueprint, request, jsonify, session, g, abort
from werkzeug.security import generate_password_hash, check_password_hash
from pymongo.errors import DuplicateKeyError
from pymongo import ReturnDocument
from .. import limiter
from ..models import User, Exam, Attempt, now
from ..services.exams import serialize, expire, save_answers
api = Blueprint('api',__name__)

def fail(message, code=400):
    return jsonify(error=message),code

def auth(role=None):
    def decorator(fn):
        @wraps(fn)
        def wrapped(*args,**kwargs):
            g.user = User.get(session.get('uid')) if session.get('uid') else None
            if not g.user or not g.user.active: return fail('Please sign in.',401)
            if role and g.user.role != role: return fail('Access denied.',403)
            return fn(*args,**kwargs)
        return wrapped
    return decorator

@api.before_request
def csrf_check():
    if request.method not in ('GET','HEAD','OPTIONS'):
        token = session.get('csrf')
        if not token or not secrets.compare_digest(token,request.headers.get('X-CSRF-Token','')): return fail('Session security token expired. Refresh the page.',403)

def body():
    value=request.get_json(silent=True)
    if not isinstance(value,dict): abort(400)
    return value

@api.get('/session')
def session_info():
    session.setdefault('csrf',secrets.token_urlsafe(32))
    u=User.get(session.get('uid')) if session.get('uid') else None
    return jsonify(user=u.public() if u and u.active else None,csrf=session['csrf'])

@api.post('/register')
@limiter.limit('10 per hour')
def register():
    d=body(); name=d.get('name',''); email=d.get('email',''); password=d.get('password','')
    if not all(isinstance(x,str) for x in [name,email,password]): return fail('Invalid registration fields.')
    email=email.lower().strip()
    if not 2<=len(name.strip())<=100 or len(email)>180 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email) or not 10<=len(password)<=128: return fail('Enter a name, valid email, and a password of 10–128 characters.')
    try:
        u=User.create(name=name.strip(),email=email,password_hash=generate_password_hash(password, method='pbkdf2:sha256:1000000'),role='student')
    except DuplicateKeyError:
        return fail('That email is already registered.',409)
    session.clear(); session.update(uid=u.id,csrf=secrets.token_urlsafe(32)); session.permanent=True
    return jsonify(user=u.public(),csrf=session['csrf']),201

@api.post('/login')
@limiter.limit('10 per minute')
def login():
    d=body()
    if not isinstance(d.get('email'),str) or not isinstance(d.get('password'),str): return fail('Email and password required.')
    u=User.first({'email':d['email'].lower().strip()})
    if not u or not check_password_hash(u.password_hash,d['password']) or not u.active: return fail('Invalid email or password.',401)
    session.clear(); session.update(uid=u.id,csrf=secrets.token_urlsafe(32)); session.permanent=True
    return jsonify(user=u.public(),csrf=session['csrf'])

@api.post('/logout')
def logout():
    session.clear(); return jsonify(ok=True)

@api.get('/exams')
@auth()
def exams():
    items=Exam.find(descending=True) if g.user.role=='admin' else Exam.find({'published':True})
    result=[]
    for e in items:
        if g.user.role=='admin': result.append(e.public(True)); continue
        slot=e._document.get('assignments',{}).get(str(g.user.id))
        if e._document.get('assignment_required',False) and not slot: continue
        data=e.public()
        data['slot']={key:value.isoformat()+'Z' for key,value in slot.items()} if slot else None
        data['availability']='upcoming' if slot and now()<slot['starts_at'] else 'closed' if slot and now()>=slot['ends_at'] else 'open'
        result.append(data)
    return jsonify(result)

def validate_exam(d):
    if not isinstance(d.get('title'),str) or not 3<=len(d['title'].strip())<=160: raise ValueError('Title must be 3–160 characters.')
    if not isinstance(d.get('subject'),str) or not 1<=len(d['subject'].strip())<=80: raise ValueError('Subject is required (max 80 characters).')
    if type(d.get('duration'))!=int or not 1<=d['duration']<=300: raise ValueError('Duration must be 1–300 minutes.')
    if not isinstance(d.get('description',''),str) or len(d.get('description',''))>5000: raise ValueError('Instructions too long.')
    if type(d.get('published'))!=bool or type(d.get('proctored'))!=bool: raise ValueError('Invalid exam settings.')
    qs=d.get('questions')
    if not isinstance(qs,list) or not 1<=len(qs)<=100: raise ValueError('Add between 1 and 100 questions.')
    if type(d.get('pass_percentage',50))!=int or not 1<=d.get('pass_percentage',50)<=100: raise ValueError('Qualification percentage must be 1–100.')
    if type(d.get('assignment_required',False))!=bool: raise ValueError('Invalid assignment setting.')
    for q in qs:
        if not isinstance(q,dict) or not isinstance(q.get('text'),str) or not 1<=len(q['text'].strip())<=3000: raise ValueError('Each question needs text (max 3000 characters).')
        if type(q.get('marks'))!=int or not 1<=q['marks']<=100: raise ValueError('Question marks must be 1–100.')
        kind=q.get('type','mcq')
        if kind not in ('mcq','short_answer','essay'): raise ValueError('Choose MCQ, short answer, or essay.')
        if kind=='mcq':
            if not isinstance(q.get('options'),list) or len(q['options'])!=4 or not all(isinstance(o,str) and 0<len(o.strip())<=1000 for o in q['options']): raise ValueError('Each MCQ needs four non-empty options.')
            if type(q.get('correct'))!=int or q['correct'] not in range(4): raise ValueError('Choose the correct MCQ answer.')
        elif not isinstance(q.get('model_answer',''),str) or len(q.get('model_answer',''))>5000: raise ValueError('Model answer must be text up to 5000 characters.')


def normalized_questions(questions):
    result=[]
    for i,q in enumerate(questions):
        kind=q.get('type','mcq')
        value=dict(id=i+1,text=q['text'].strip(),type=kind,marks=q['marks'])
        if kind=='mcq': value.update(options=[o.strip() for o in q['options']],correct=q['correct'])
        else: value['model_answer']=q.get('model_answer','').strip()
        result.append(value)
    return result

@api.route('/admin/exams',methods=['POST'])
@api.route('/admin/exams/<int:eid>',methods=['PUT','DELETE'])
@auth('admin')
def change_exam(eid=None):
    e=Exam.get_or_404(eid) if eid else None
    if request.method=='DELETE':
        deleted=Exam.collection().delete_one({'_id':eid,'attempt_count':0})
        if not deleted.deleted_count: return fail('Exams with attempts are retained for audit. Unpublish this exam instead.',409)
        return jsonify(ok=True)
    d=body()
    try: validate_exam(d)
    except ValueError as error: return fail(str(error))
    values={key:d.get(key,'') for key in ['title','subject','description','duration','published','proctored']}
    values.update(pass_percentage=d.get('pass_percentage',50),assignment_required=d.get('assignment_required',False))
    questions=normalized_questions(d['questions'])
    if not e:
        e=Exam.create(**values,questions=questions,attempt_count=0,revision=0)
    else:
        if e.attempt_count:
            if d['duration']!=e.duration or d['proctored']!=e.proctored or questions!=normalized_questions(e._document['questions']) or values['pass_percentage']!=e._document.get('pass_percentage',50) or values['assignment_required']!=e._document.get('assignment_required',False):
                return fail('Questions, duration, qualification percentage, access mode, and proctoring are locked after the first attempt.',409)
        else:
            values['questions']=questions
        # Starting an exam also increments its revision: reject stale concurrent edits.
        result=Exam.collection().find_one_and_update(
            {'_id':eid,'revision':e.revision},
            {'$set':values,'$inc':{'revision':1}},return_document=ReturnDocument.AFTER)
        if not result: return fail('Exam changed while you were editing. Reload and try again.',409)
        e=Exam(result)
    return jsonify(e.public(True))

@api.get('/admin/students')
@auth('admin')
def students(): return jsonify([u.public() for u in User.find({'role':'student'},descending=True)])

@api.patch('/admin/students/<int:uid>')
@auth('admin')
def student_update(uid):
    u=User.get_or_404(uid); d=body()
    if u.role!='student' or type(d.get('active'))!=bool: return fail('Invalid student update.')
    User.collection().update_one({'_id':uid},{'$set':{'active':d['active']}})
    return jsonify(User.get(uid).public())

@api.get('/attempts')
@auth()
def attempts():
    query={} if g.user.role=='admin' else {'user_id':g.user.id}
    return jsonify([serialize(a,g.user.role=='admin') for a in Attempt.find(query,descending=True)])

@api.post('/exams/<int:eid>/start')
@auth('student')
def start(eid):
    e=Exam.get_or_404(eid); d=body()
    existing=Attempt.first({'user_id':g.user.id,'exam_id':eid})
    if existing: return jsonify(serialize(existing))
    if not e.published or not e.questions: return fail('This exam is unavailable.',409)
    slot=e._document.get('assignments',{}).get(str(g.user.id))
    if e._document.get('assignment_required',False) and not slot: return fail('This exam has not been assigned to you.',403)
    if slot and not slot['starts_at']<=now()<slot['ends_at']: return fail('You can attempt this exam only during your assigned slot.',403)
    if e.proctored and (d.get('consent') is not True or d.get('camera_ready') is not True): return fail('Camera consent and a working camera are required.')
    # Reserve an immutable exam revision atomically before creating the attempt.
    snapshot=Exam.collection().find_one_and_update(
        {'_id':eid,'published':True,'revision':e.revision},
        {'$inc':{'attempt_count':1,'revision':1}},return_document=ReturnDocument.AFTER)
    if not snapshot: return fail('Exam changed. Reload and try again.',409)
    try:
        a=Attempt.create(user_id=g.user.id,exam_id=eid,exam_snapshot=snapshot,
                         deadline=min(now()+timedelta(minutes=e.duration),slot['ends_at']) if slot else now()+timedelta(minutes=e.duration),
                         consent_at=now() if e.proctored else None)
    except DuplicateKeyError:
        a=Attempt.first({'user_id':g.user.id,'exam_id':eid})
    return jsonify(serialize(a)),201

def own(aid):
    a=Attempt.get_or_404(aid)
    if a.user_id!=g.user.id: abort(404)
    return a

@api.get('/attempts/<int:aid>')
@auth('student')
def attempt_get(aid): return jsonify(serialize(own(aid)))

@api.route('/attempts/<int:aid>/answers',methods=['PUT'])
@api.route('/attempts/<int:aid>/submit',methods=['POST'])
@auth('student')
def answer(aid):
    a=own(aid); expire(a)
    if a.submitted_at: return jsonify(serialize(a))
    d=body(); answers=d.get('answers',{}); review=d.get('review',[]); ids={str(q.id) for q in a.exam.questions}
    if not isinstance(answers,dict) or any(k not in ids for k in answers): return fail('Invalid answers.')
    questions={str(q.id):q for q in a.exam.questions}
    for key,value in answers.items():
        q=questions[key]
        if getattr(q,'type','mcq')=='mcq':
            if type(value)!=int or value not in range(4): return fail('MCQ answers must be option indices 0–3.')
        elif not isinstance(value,str) or len(value)>(2000 if q.type=='short_answer' else 10000): return fail('Descriptive answer exceeds the allowed length.')
    if not isinstance(review,list) or any(type(q)!=int or str(q) not in ids for q in review): return fail('Invalid review flags.')
    save_answers(a,answers,review,submit=request.path.endswith('/submit'))
    return jsonify(serialize(a))

@api.post('/attempts/<int:aid>/proctor')
@auth('student')
@limiter.limit('60 per minute')
def proctor(aid):
    a=own(aid); expire(a)
    if a.submitted_at: return jsonify(ok=True)
    d=body(); status=d.get('status'); kind=d.get('kind')
    if status not in ('active','no_face','multiple_faces','disconnected','detector_error'): return fail('Invalid camera status.')
    if kind and kind not in ('no_face','multiple_faces','disconnected','tab_hidden','detector_error'): return fail('Invalid warning.')
    timestamp=now()
    base={'_id':a.id,'submitted_at':None,'deadline':{'$gt':timestamp}}
    Attempt.collection().update_one(base,{'$set':{'camera_status':status,'heartbeat_at':timestamp}})
    if kind:
        # One atomic update deduplicates simultaneous warning requests as well.
        key='warning_last.'+kind
        query={**base,'$or':[{key:{'$exists':False}},{key:{'$lte':timestamp-timedelta(seconds=10)}}]}
        Attempt.collection().update_one(query,{
            '$set':{key:timestamp},
            '$push':{'warnings':{'id':uuid.uuid4().hex,'kind':kind,'created_at':timestamp}}})
    return jsonify(ok=True)


@api.route('/admin/exams/<int:eid>/assignments',methods=['POST'])
@api.route('/admin/exams/<int:eid>/assignments/<int:uid>',methods=['DELETE'])
@auth('admin')
def assignments(eid,uid=None):
    e=Exam.get_or_404(eid)
    if request.method=='POST':
        d=body(); uid=d.get('user_id')
        if type(uid)!=int: return fail('Select a student.')
        student=User.get(uid)
        if not student or student.role!='student' or not student.active: return fail('Select an active student.')
        try:
            def parse(value):
                if not isinstance(value,str): raise ValueError()
                dt=datetime.fromisoformat(value.replace('Z','+00:00'))
                if dt.tzinfo is None: raise ValueError()
                return dt.astimezone(timezone.utc).replace(tzinfo=None)
            starts=parse(d.get('starts_at')); ends=parse(d.get('ends_at'))
        except (ValueError,TypeError): return fail('Provide valid start/end timestamps including timezone.')
        if ends<=starts or ends<=now(): return fail('Slot end must be after its start and in the future.')
    if Attempt.first({'exam_id':eid,'user_id':uid}): return fail('A started attempt’s slot cannot be changed or removed.',409)
    update={'$inc':{'revision':1}}
    if request.method=='POST': update['$set']={'assignments.'+str(uid):{'starts_at':starts,'ends_at':ends}}
    else: update['$unset']={'assignments.'+str(uid):''}
    result=Exam.collection().find_one_and_update({'_id':eid,'revision':e.revision},update,return_document=ReturnDocument.AFTER)
    if not result: return fail('Exam changed. Refresh and retry.',409)
    return jsonify(Exam(result).public(True))


@api.post('/admin/attempts/<int:aid>/grade')
@auth('admin')
def grade_descriptive(aid):
    from ..services.exams import grade
    a=Attempt.get_or_404(aid); expire(a)
    if not a.submitted_at: return fail('This attempt has not been submitted.',409)
    descriptive={str(q.id):q for q in a.exam.questions if getattr(q,'type','mcq')!='mcq'}
    if not descriptive: return fail('This MCQ exam is graded automatically.')
    d=body(); marks=d.get('marks'); feedback=d.get('feedback','')
    if not isinstance(marks,dict) or set(marks)!=set(descriptive): return fail('Provide marks for every descriptive answer, including unanswered questions.')
    for key,value in marks.items():
        if type(value)!=int or not 0<=value<=descriptive[key].marks: return fail('Award whole marks between zero and each question’s maximum.')
    if not isinstance(feedback,str) or len(feedback)>5000: return fail('Feedback must be at most 5000 characters.')
    if type(d.get('revision'))!=int or d['revision']!=a.revision: return fail('Result changed. Reopen it before marking.',409)
    values=dict(manual_marks=marks,feedback=feedback,score=grade(a,a.answers)+sum(marks.values()),grading_status='graded',graded_at=now(),graded_by=g.user.id)
    result=Attempt.collection().find_one_and_update({'_id':aid,'revision':a.revision,'submitted_at':{'$ne':None}},{'$set':values,'$inc':{'revision':1}},return_document=ReturnDocument.AFTER)
    if not result: return fail('Another update changed this result. Reopen and retry.',409)
    return jsonify(serialize(Attempt(result),True))
