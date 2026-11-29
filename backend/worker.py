"""Finalize expired exams even when all browsers are closed. Run one worker."""
import time
from app import create_app
from app.models import Attempt, now
from app.services.exams import finish

app = create_app()
if __name__ == '__main__':
    print('Exam deadline worker running (2 second interval).', flush=True)
    while True:
        with app.app_context():
            try:
                for row in Attempt.find({'submitted_at':None,'deadline':{'$lte':now()}}):
                    finish(row)
            except Exception:
                app.logger.exception('Deadline processing failed; retrying')
        time.sleep(2)
