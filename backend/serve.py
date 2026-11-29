"""Start Gunicorn plus the deadline worker in one Render web service."""
import os
import signal
import subprocess
import sys
import time


def main():
    from app import create_app
    from app.models import db
    app=create_app()
    with app.app_context():
        # Fail startup if MongoDB is unreachable or required unique indexes cannot be built.
        db.init_indexes()
        app.extensions['mongo_client'].close()
    children=[]
    stopping=False
    def stop(signum=None,frame=None):
        nonlocal stopping
        stopping=True
        for process in children:
            if process.poll() is None:
                process.terminate()
    signal.signal(signal.SIGTERM,stop)
    signal.signal(signal.SIGINT,stop)
    try:
        children.append(subprocess.Popen([sys.executable,'worker.py']))
        children.append(subprocess.Popen([sys.executable,'-m','gunicorn','--bind','0.0.0.0:'+os.getenv('PORT','10000'),'--workers','1','--threads','4','--timeout','120','--access-logfile','-','--error-logfile','-','run:app']))
        while not stopping:
            if any(process.poll() is not None for process in children):
                stop()
                return 1
            time.sleep(0.5)
        return 0
    finally:
        stop()
        for process in children:
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__=='__main__':
    raise SystemExit(main())
