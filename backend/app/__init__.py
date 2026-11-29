import os
from datetime import timedelta
import click
from dotenv import load_dotenv
from flask import Flask, jsonify, session, send_from_directory, abort
from pathlib import Path
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.security import generate_password_hash
from pymongo.errors import PyMongoError
from .models import db, User, Exam

limiter = Limiter(key_func=get_remote_address)
def create_app(test_config=None):
    load_dotenv()
    app = Flask(__name__, static_folder=None)
    app.config.update(SECRET_KEY=os.getenv('SECRET_KEY'), MONGO_URI=os.getenv('MONGO_URI','mongodb://127.0.0.1:27017/'),MONGO_DB_NAME=os.getenv('MONGO_DB_NAME','examease'),SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Lax',SESSION_COOKIE_SECURE=os.getenv('COOKIE_SECURE')=='true',PERMANENT_SESSION_LIFETIME=timedelta(hours=8),MAX_CONTENT_LENGTH=1024*1024,RATELIMIT_STORAGE_URI=os.getenv('RATELIMIT_STORAGE_URI','memory://'))
    if test_config: app.config.update(test_config)
    if not app.config['SECRET_KEY']: raise RuntimeError('Set SECRET_KEY in backend/.env before starting.')
    db.init_app(app)
    limiter.init_app(app)
    from .controllers.api import api
    app.register_blueprint(api, url_prefix='/api')
    @app.get('/healthz')
    def health():
        db.collection('users').database.command('ping')
        return jsonify(status='ok')
    frontend_dist=Path(os.getenv('FRONTEND_DIST', str(Path(__file__).resolve().parents[2] / 'frontend' / 'dist'))).resolve()
    @app.get('/')
    @app.get('/<path:path>')
    def frontend(path=''):
        if path=='api' or path.startswith('api/'):
            abort(404)
        candidate=frontend_dist / path
        if path and candidate.is_file():
            return send_from_directory(frontend_dist,path)
        if path and '.' in Path(path).name:
            abort(404)
        if not (frontend_dist / 'index.html').is_file():
            return jsonify(error='Frontend not built. Run npm run build in frontend/.'),503
        return send_from_directory(frontend_dist,'index.html')
    @app.after_request
    def security_headers(response):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'same-origin'
        return response
    @app.errorhandler(PyMongoError)
    def database_error(error):
        app.logger.error('MongoDB request failed (%s)', type(error).__name__)
        return jsonify(error='Database unavailable. Check MongoDB connectivity and initialization.'),503
    @app.errorhandler(400)
    def bad(e): return jsonify(error='Invalid request.'),400
    @app.errorhandler(404)
    def missing(e): return jsonify(error='Resource not found.'),404
    @app.errorhandler(429)
    def limited(e): return jsonify(error='Too many requests. Please try again later.'),429
    @app.cli.command('init-db')
    def init_db():
        db.init_indexes()
        click.echo('MongoDB indexes initialized.')
    @app.cli.command('create-admin')
    @click.option('--email', prompt=True)
    @click.option('--name', prompt=True)
    @click.password_option()
    def create_admin(email,name,password):
        if len(password)<10: raise click.ClickException('Password must have at least 10 characters.')
        if User.first({'email':email.lower().strip()}): raise click.ClickException('Email already exists.')
        User.create(name=name,email=email.lower().strip(),password_hash=generate_password_hash(password, method='pbkdf2:sha256:1000000'),role='admin')
        click.echo('Admin created.')
    @app.cli.command('seed-demo')
    def seed_demo():
        if Exam.first(): raise click.ClickException('Database already has exams; seed skipped.')
        samples=[('Fundamentals of UI / UX','Design',30),('Python Essentials','Development',45),('Quantitative Aptitude','Aptitude',25)]
        for title,subject,duration in samples:
            prompts = [('What is the main purpose of a wireframe?',['Plan the structure of a screen','Choose final colors','Write backend code','Measure server speed'],0),('Which practice improves accessibility?',['Use color alone','Provide descriptive labels','Remove keyboard focus','Use very small text'],1)] if subject=='Design' else ([('Which Python type stores key-value pairs?',['list','tuple','dict','set'],2),('What is the output of len([1, 2, 3])?',['2','3','4','Error'],1)] if subject=='Development' else [('What is 20% of 150?',['15','20','30','50'],2),('What is the average of 4, 8, and 12?',['6','8','10','12'],1)])
            Exam.create(title=title,subject=subject,duration=duration,description='Test your understanding with carefully selected multiple-choice questions. Choose one answer for each question.',published=True,proctored=True,attempt_count=0,revision=0,questions=[dict(id=i+1,text=text,options=options,correct=correct,marks=5) for i,(text,options,correct) in enumerate(prompts)])
        click.echo('Three demo exams created. Register a student in the app.')
    return app
