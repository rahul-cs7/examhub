"""MongoDB document models and repository helpers (no SQL dependencies)."""
from datetime import datetime, timezone
from types import SimpleNamespace
from flask import current_app, abort
from pymongo import MongoClient, ReturnDocument, ASCENDING


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class MongoDatabase:
    def init_app(self, app):
        client = app.config.get('MONGO_CLIENT')
        if client is None:
            client = MongoClient(app.config['MONGO_URI'], serverSelectionTimeoutMS=5000)
        app.extensions['mongo_client'] = client
        app.extensions['mongo_db'] = client[app.config['MONGO_DB_NAME']]

    def collection(self, name):
        return current_app.extensions['mongo_db'][name]

    def init_indexes(self):
        self.collection('users').create_index('email', unique=True)
        self.collection('attempts').create_index([('user_id', ASCENDING), ('exam_id', ASCENDING)], unique=True)
        self.collection('attempts').create_index([('submitted_at', ASCENDING), ('deadline', ASCENDING)])
        self.collection('exams').create_index('published')

    def next_id(self, name):
        counter = self.collection('counters').find_one_and_update(
            {'_id': name}, {'$inc': {'value': 1}}, upsert=True,
            return_document=ReturnDocument.AFTER)
        return counter['value']


db = MongoDatabase()


class Document:
    collection_name = None

    def __init__(self, document):
        self._document = document

    def __getattr__(self, key):
        if key == 'id':
            return self._document['_id']
        try:
            return self._document[key]
        except KeyError as error:
            raise AttributeError(key) from error

    @classmethod
    def collection(cls):
        return db.collection(cls.collection_name)

    @classmethod
    def get(cls, identifier):
        doc = cls.collection().find_one({'_id': identifier})
        return cls(doc) if doc else None

    @classmethod
    def get_or_404(cls, identifier):
        doc = cls.get(identifier)
        if doc is None:
            abort(404)
        return doc

    @classmethod
    def first(cls, query=None):
        doc = cls.collection().find_one(query or {})
        return cls(doc) if doc else None

    @classmethod
    def find(cls, query=None, descending=False):
        return [cls(doc) for doc in cls.collection().find(query or {}).sort('_id', -1 if descending else 1)]

    @classmethod
    def create(cls, **values):
        values['_id'] = db.next_id(cls.collection_name)
        cls.collection().insert_one(values)
        return cls(values)


class User(Document):
    collection_name = 'users'

    @classmethod
    def create(cls, **values):
        values.setdefault('role', 'student')
        values.setdefault('active', True)
        return super().create(**values)

    def public(self):
        return dict(id=self.id, name=self.name, email=self.email, role=self.role, active=self.active)


class Question(SimpleNamespace):
    def public(self, reveal=False):
        kind = getattr(self, 'type', 'mcq')
        data = dict(id=self.id, text=self.text, type=kind, marks=self.marks)
        if kind == 'mcq':
            data['options'] = self.options
            if reveal: data['correct'] = self.correct
        elif reveal:
            data['model_answer'] = getattr(self, 'model_answer', '')
        return data


class Exam(Document):
    collection_name = 'exams'

    @property
    def questions(self):
        return [Question(**q) for q in self._document['questions']]

    def public(self, admin=False):
        data = dict(id=self.id, title=self.title, subject=self.subject,
                    description=self.description, duration=self.duration,
                    published=self.published, proctored=self.proctored,
                    question_count=len(self.questions),
                    total_marks=sum(q.marks for q in self.questions))
        data['pass_percentage'] = self._document.get('pass_percentage', 50)
        data['assignment_required'] = self._document.get('assignment_required', False)
        types = {getattr(q, 'type', 'mcq') for q in self.questions}
        data['exam_type'] = 'mcq' if types == {'mcq'} else 'descriptive' if 'mcq' not in types else 'mixed'
        if admin:
            data['assignments'] = {uid:dict(starts_at=slot['starts_at'].isoformat()+'Z', ends_at=slot['ends_at'].isoformat()+'Z') for uid,slot in self._document.get('assignments', {}).items()}
            data['questions'] = [q.public(True) for q in self.questions]
        return data


class Attempt(Document):
    collection_name = 'attempts'

    @property
    def exam(self):
        # Immutable snapshot keeps marks/questions stable without multi-document transactions.
        return Exam(self.exam_snapshot)

    @property
    def user(self):
        return User.get(self.user_id)

    @classmethod
    def create(cls, **values):
        for key, value in dict(started_at=now(), submitted_at=None, answers={}, review=[],
                               score=None, consent_at=None, camera_status='pending',
                               heartbeat_at=None, warnings=[], warning_last={}, revision=0).items():
            values.setdefault(key, value)
        return super().create(**values)

    def reload(self):
        self._document = self.collection().find_one({'_id': self.id})
        return self
