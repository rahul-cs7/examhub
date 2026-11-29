"""Atomic answer persistence and grading for MongoDB documents."""
from pymongo import ReturnDocument
from ..models import now, Attempt


def iso(value):
    return value.isoformat()+'Z' if value else None


def grade(attempt, answers):
    return sum(q.marks for q in attempt.exam.questions if getattr(q, 'type', 'mcq') == 'mcq' and answers.get(str(q.id)) == q.correct)


def submission_values(attempt, answers):
    pending = any(getattr(q, 'type', 'mcq') != 'mcq' for q in attempt.exam.questions)
    return {'score':grade(attempt, answers), 'grading_status':'pending_review' if pending else 'graded'}


def finish(attempt):
    # Compare-and-set the revision so a worker cannot grade an outdated answer set.
    while True:
        attempt.reload()
        if attempt.submitted_at:
            return
        values = submission_values(attempt, attempt.answers)
        values['submitted_at'] = min(now(), attempt.deadline)
        result = Attempt.collection().find_one_and_update(
            {'_id': attempt.id, 'submitted_at': None, 'revision': attempt.revision},
            {'$set': values, '$inc': {'revision': 1}},
            return_document=ReturnDocument.AFTER)
        if result:
            attempt._document = result
            return


def expire(attempt):
    if not attempt.submitted_at and now() >= attempt.deadline:
        finish(attempt)


def save_answers(attempt, answers, review, submit=False):
    timestamp = now()
    values = {'answers': answers, 'review': sorted(set(review))}
    if submit:
        values.update(submission_values(attempt, answers), submitted_at=timestamp)
    result = Attempt.collection().find_one_and_update(
        {'_id': attempt.id, 'submitted_at': None, 'deadline': {'$gt': timestamp}},
        {'$set': values, '$inc': {'revision': 1}},
        return_document=ReturnDocument.AFTER)
    if result:
        attempt._document = result
    else:
        attempt.reload()
        expire(attempt)


def serialize(a, admin=False):
    expire(a)
    data = dict(revision=a.revision,server_now=iso(now()), id=a.id, exam=a.exam.public(),
                started_at=iso(a.started_at), deadline=iso(a.deadline),
                submitted_at=iso(a.submitted_at), score=a.score, answers=a.answers,
                review=a.review, camera_status=a.camera_status,
                heartbeat_at=iso(a.heartbeat_at), consent_at=iso(a.consent_at),
                warnings=[dict(id=w['id'], kind=w['kind'], created_at=iso(w['created_at'])) for w in a.warnings])
    status = a._document.get('grading_status', 'graded' if a.submitted_at else 'in_progress')
    data.update(grading_status=status, manual_marks=a._document.get('manual_marks', {}), feedback=a._document.get('feedback', ''), graded_at=iso(a._document.get('graded_at')))
    data['qualified'] = (a.score * 100 >= a.exam.public()['pass_percentage'] * a.exam.public()['total_marks']) if a.submitted_at and status == 'graded' else None
    if admin:
        data['student'] = a.user.public()
    data['questions'] = [q.public(bool(a.submitted_at) and (admin or status == 'graded')) for q in a.exam.questions]
    return data
