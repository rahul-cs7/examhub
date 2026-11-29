# ExamEase — Online Examination Portal

A React + Flask + MongoDB examination portal with a responsive pink sidebar interface. This repository contains the complete source; the UI uses the API and database for authentication, exams, attempts, answers, results, and warnings.

## Current workspace

The backend now uses MongoDB through PyMongo. Your local `.env` has been updated to point to `mongodb://127.0.0.1:27017/`, database `examease`. Start MongoDB, initialize indexes, and create your admin account using the steps below. Old local trial data is preserved on disk but is not read by this version. No accounts or records are automatically imported.

## Requirements

- Python 3.9+ (3.11+ recommended), Node.js 20.19+ or 22.12+, npm.
- MongoDB Community 7/8, MongoDB Atlas, or Docker Compose for the included MongoDB service.
- A webcam, a current browser, and Internet access for the face detector model/WASM. Webcam access requires localhost or HTTPS.

## 1. Install dependencies

From this project directory:

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cd frontend
npm ci
cd ..
```

Windows: activate with `.venv\Scripts\activate` and use `python` in place of `python3`.

## 2. Start MongoDB

Choose one option:

**Docker Compose (local development):**

```sh
docker compose up -d mongodb
docker compose ps
```

The included service uses MongoDB 8, stores data in a persistent `mongo_data` volume, and exposes port 27017 on your local machine only. Wait until its status is healthy. It is configured without authentication for local development.

**Already installed MongoDB:** start your local MongoDB service and use `mongodb://127.0.0.1:27017/`. If you do not have a service configured, run this from the project root in its own terminal:

```sh
mkdir -p backend/mongo-data
mongod --dbpath ./backend/mongo-data --bind_ip 127.0.0.1 --port 27017
```

Keep that terminal open while using the app. The ignored `backend/mongo-data` directory stores your local database.

**MongoDB Atlas:** create a database user, allow your machine's IP in Network Access, and copy your cluster's Python driver connection string. Set it as `MONGO_URI` in the next step. Use a user with read/write access to the selected database.

## 3. Configure the backend

For a fresh checkout:

```sh
cp backend/.env.example backend/.env
python3 -c 'import secrets; print(secrets.token_hex(32))'
```

Paste the generated value into `SECRET_KEY`. This workspace already has a generated secret in its ignored `.env`; keep it if using the existing configuration.

```dotenv
SECRET_KEY=your_generated_secret
MONGO_URI=mongodb://127.0.0.1:27017/
MONGO_DB_NAME=examease
COOKIE_SECURE=false
RATELIMIT_STORAGE_URI=memory://
```

Atlas example:

```dotenv
MONGO_URI=mongodb+srv://your_user:your_password@your-cluster.mongodb.net/?retryWrites=true&w=majority
MONGO_DB_NAME=examease
```

URL-encode special characters in database passwords, e.g. `@` becomes `%40`. Never commit `.env`. `MONGO_DB_NAME` explicitly selects the database, independent of any database path in the connection URI.

## 4. Initialize indexes and your administrator

```sh
cd backend
../.venv/bin/flask --app run init-db
../.venv/bin/flask --app run create-admin
../.venv/bin/flask --app run seed-demo
```

`init-db` creates indexes, including unique email and student/exam attempt constraints. Run it before serving requests. The admin command prompts for name, email, and a hidden password of at least 10 characters. There is no default admin password and public registration always creates a student. Demo seeding is optional: it creates three published, proctored exams with two questions each. You can create more exams in the admin panel.

## 5. Run the project

Use three terminals, starting in this project directory.

**Terminal 1 — API**

```sh
cd backend
../.venv/bin/python run.py
```

**Terminal 2 — deadline worker**

```sh
cd backend
../.venv/bin/python worker.py
```

Keep one worker running. It finalizes expired attempts every two seconds even when students close their browser. API reads and writes also enforce deadlines. Grades always use answers saved before the deadline; changing the computer clock does not extend an attempt.

**Terminal 3 — React**

```sh
cd frontend
npm run dev
```

Open **http://127.0.0.1:5173**. Vite proxies `/api` to Flask on port 5001. Use this frontend address for sign-in and all other workflows, so secure session cookies and CSRF tokens share one origin.

## Try the complete workflow

1. Sign in with the administrator you created. Open Manage exams, create an exam, add question text and four options, select the correct option, choose marks and duration, then publish.
2. Use another browser profile or a private window and register a student. Explore exams, open instructions, and consent to camera usage for a proctored exam. Allow webcam access and keep one face visible until the check passes.
3. Begin the exam. Select answers, navigate with Previous/Next or the question grid, flag questions, and clear answers. Each change is saved through the API. The page displays saving status and retries failed saves.
4. Submit manually or let the timer expire. MCQs grade automatically; descriptive answers await admin marking before a final result is published. Results are retained in My results. Each student gets one attempt per exam.
5. In the admin window, open Proctoring to inspect camera status, consent timestamps, heartbeats, face warnings, disconnections, and tab changes. It refreshes every ten seconds. Results & analytics shows scores and aggregate statistics.
6. Open Students to suspend or restore a student's access. Registered students and exam attempts are retained for audit.

Exams with attempts cannot be deleted. Their questions, duration, marks, and proctoring settings become immutable. Admins can still update title, subject, instructions, and publication status. Unpublish an exam to prevent new attempts; students with existing attempts can resume them.

## Assign students, schedule slots, and review written tests

1. Register students through **Create an account**. The admin **Students** list refreshes automatically.
2. In **Manage exams → Create exam**, choose **MCQ**, **Descriptive**, or **Mixed question types**. Descriptive tests support short answers (2,000 characters) and essays/long answers (10,000 characters). Set the qualification percentage, duration, and publication status. New tests default to assigned students only.
3. For every MCQ, enter four options and select the radio button beside the correct answer. For written questions, optionally add a model answer or marking guidance. Set marks for each question and save.
4. Open **Assign slots** on the exam card, or **Students → Assign test & slot**. Choose the registered student and a start/end date and time, then save. Repeat for other students. Times are entered in the admin browser’s local timezone, stored as UTC, and displayed in each viewer’s local timezone.
5. Students see assigned tests and their slot. The server blocks starting before the opening time or at/after the closing time. A late starter gets the shorter of the test duration and the remaining slot time. Closing the browser does not pause the timer.
6. Before a student starts, edit or remove their slot from the assignment dialog. Once their attempt starts, that student’s slot is locked. Other students can still be assigned.
7. MCQ-only tests are automatically graded and immediately marked **Qualified** or **Not qualified**. Mixed/descriptive submissions show a provisional MCQ score and **Pending review**, with no qualification decision yet.
8. In **Results & analytics**, open **Review & mark**, award whole marks for every descriptive question (including zero for unanswered questions), add optional feedback, and finalize. Qualification is calculated from the combined MCQ and reviewed marks against the test’s cutoff. Students can view final marks and feedback in **My results**.
9. Filter by **Qualified only**, **Not qualified**, **Pending review**, or a particular exam. Search by student name/email/test and sort by score, student name, or submission time.

Existing exams remain open to all students unless their assigned-only setting was enabled before the first attempt. Assigning a slot to an open exam restricts that assigned student’s time but leaves unassigned students able to take the open exam. Choose **Only assigned students** when creating a test to enforce assignment for everyone. Questions, grading cutoff, access mode, duration, and proctoring settings are locked after the first attempt. Written answers are manually reviewed; no automated essay scoring is used.

Restart the Flask backend and deadline worker after updating this project, then refresh React. No schema migration or database reset is required; existing MCQ records remain compatible.

## Architecture and exact filenames

```text
examhub/
├── README.md
├── docker-compose.yml           MongoDB service and persistent volume
├── .gitignore
├── backend/
│   ├── .env.example              Configuration template
│   ├── requirements.txt
│   ├── run.py                    Flask entry point, port 5001
│   ├── worker.py                 Background deadline finalization
│   ├── app/
│   │   ├── __init__.py           Application factory, security config, CLI
│   │   ├── models/__init__.py    MongoDB document models and repositories
│   │   ├── controllers/api.py    Auth, roles, request validation, API routes
│   │   └── services/
│   │       ├── __init__.py
│   │       └── exams.py         Timing, grading, response serialization
│   └── tests/test_api.py         Security and examination integration tests
└── frontend/
    ├── package.json
    ├── package-lock.json
    ├── index.html
    ├── vite.config.js            Development API proxy
    └── src/
        ├── main.jsx             React views: auth, dashboards, timed exam room
        ├── AssessmentManagement.jsx  Assignment slots, question editor, marking, results filters
        ├── Camera.jsx           Webcam lifecycle and MediaPipe face detection
        ├── api.js               Session-aware fetch and CSRF handling
        └── styles.css           Responsive pink theme
```

This is API-oriented MVC: **Models** define MongoDB document access, **Controllers** validate requests and enforce access, **Services** implement grading/timing, and React provides the **Views**. PyMongo is the database driver. MongoDB creates collections on first write; `init-db` creates the indexes required by the application.

Collections:

- `users`: account details, hashed password, role, and access status; unique email index.
- `exams`: instructions, settings, embedded MCQ/written questions, per-student slots, qualification cutoff, revision, and attempt reservation count.
- `attempts`: student/exam identifiers, immutable exam snapshot, saved answers, review flags, deadline, grade/review status, manual marks, feedback, consent, camera heartbeat, and embedded warnings. A unique compound index on `(user_id, exam_id)` enforces one attempt.
- `counters`: atomic integer ID counters, preserving the React/API numeric ID contract. Question IDs are local to each exam.

Answer saves and final submissions use conditional single-document updates that reject expired or already-submitted attempts. The deadline worker uses revision-based compare-and-set updates so it cannot grade an outdated set of answers. Exam edits and attempt reservations also check a revision to prevent concurrent question changes. These operations work with standalone local MongoDB and Atlas; multi-document transactions are not required. Starting an attempt reserves the exam before inserting its document; an interrupted start can leave the exam locked for audit, and retrying creates or resumes the attempt. Attempt counts are reservation counts rather than reporting statistics; dashboards count actual attempts.

## API guide

All mutations require the CSRF token from `GET /api/session` in `X-CSRF-Token`, plus the session cookie.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/session` | Current user and CSRF token |
| POST | `/api/register`, `/api/login`, `/api/logout` | Student registration and session auth |
| GET | `/api/exams` | Published exams for students; all exams for admins |
| POST | `/api/admin/exams` | Create exam with questions |
| PUT / DELETE | `/api/admin/exams/:id` | Update or delete eligible exam |
| GET | `/api/admin/students` | List students |
| PATCH | `/api/admin/students/:id` | Set `{ "active": false }` or true |
| POST | `/api/admin/exams/:id/assignments` | Assign `{user_id, starts_at, ends_at}` with timezone-aware ISO timestamps |
| DELETE | `/api/admin/exams/:id/assignments/:user_id` | Remove an assignment before an attempt starts |
| POST | `/api/admin/attempts/:id/grade` | Review `{marks, feedback, revision}` for every descriptive question |
| POST | `/api/exams/:id/start` | Check assignment/slot and start or return existing attempt |
| GET | `/api/attempts` | Own attempts; all attempts for admins |
| GET | `/api/attempts/:id` | Resume own attempt |
| PUT | `/api/attempts/:id/answers` | Save `{ "answers": { "questionId": 0 }, "review": [] }` |
| POST | `/api/attempts/:id/submit` | Save valid answers and grade |
| POST | `/api/attempts/:id/proctor` | Record camera heartbeat/status and optional warning |

MCQ option indices are 0–3; descriptive answer values are strings. Answer keys are hidden from students until the result is final. Dates use UTC ISO strings and display in the browser's local timezone. Qualification defaults to 50% and is configurable per exam; no negative marking. Existing exams retain their original 50% cutoff.

## Camera consent and limitations

The browser requests video only, never microphone access. With consent, MediaPipe counts faces locally every 1.5 seconds. No face, multiple faces, disconnection, detector errors, and tab hiding produce timestamped warnings. Identical warning kinds are limited to one per ten seconds by the server. Heartbeats are sent roughly every five seconds; the admin marks an unsubmitted attempt offline/stale after twenty seconds without a heartbeat. Camera tracks stop when the camera view closes.

The first detector load fetches WASM from jsDelivr and the model from Google Storage. These providers receive standard asset requests; they receive no webcam images from this app. Google Fonts supplies the optional interface fonts. Self-host these assets for deployments requiring no third-party requests. Face detection uses the [official MediaPipe FaceDetector API](https://developers.google.com/edge/api/mediapipe/js/tasks-vision.facedetector).

This is browser-based advisory proctoring. It does not verify identity or detect phones, screen sharing, gaze, impersonation, or all misconduct. Students can modify browser-side telemetry. Warnings require human review and must not automatically determine guilt. The admin dashboard monitors status and logs; it does not display remote video streams. A student can withdraw camera access through browser controls; this records a warning and does not erase saved answers. Removing account access requires contacting the administrator; data retention/deletion policy must be set by the institution.

## Validation

```sh
cd backend
../.venv/bin/python -m pytest -q
cd ../frontend
npm run build
```

Automated integration tests use isolated `mongomock` databases through the same PyMongo repository interface. They cover CSRF, roles, hidden answer keys, grading, validation, late submissions, consent, warning deduplication, attempt ownership, exam locks, suspension, CRUD, unique indexes, immutable snapshots, and competing answer/finalization updates. Mock tests do not replace a real MongoDB integration check; verify MongoDB connectivity and webcam/browser interaction in your target environment.

To run the same test suite against a real MongoDB instance, use a local or test MongoDB server (each test creates and deletes its own randomly named database):

```sh
cd backend
TEST_MONGO_URI=mongodb://127.0.0.1:27017/ ../.venv/bin/python -m pytest -q
```

Test database names start with `examease_test_` and a random identifier; the fixture only deletes databases it creates. Your MongoDB test user must be allowed to create and drop these databases. Tests never select `MONGO_DB_NAME`.

## Deployment

For deployment, build React with `npm run build`, serve `frontend/dist` through a reverse proxy, and forward `/api` to a production Flask WSGI server on the same origin. Run `worker.py` as a supervised background process. Use HTTPS, a unique secret, `COOKIE_SECURE=true`, an authenticated MongoDB instance, and shared rate-limit storage such as Redis (install the Redis client separately and set `RATELIMIT_STORAGE_URI`). The supplied development server and in-memory limiter are for local use. Back up MongoDB and write document migrations before changing stored document shapes in an existing installation.
# examhub

## Render deployment

`Dockerfile` builds React and packages it with Flask. `backend/serve.py` initializes MongoDB indexes, starts Gunicorn on Render's `PORT`, and supervises the deadline worker in the same container. `/healthz` checks database connectivity. React and the API share one HTTPS origin, so no cross-origin cookie configuration is needed.

Create a Render web service from this repository using Docker, or use the root `render.yaml` Blueprint. Configure `MONGO_URI` with your hosted MongoDB connection string, `MONGO_DB_NAME=examease`, a random `SECRET_KEY`, and `COOKIE_SECURE=true`. Secrets belong in Render's environment settings; never commit `.env` or API keys. The Docker build excludes local environment files and local database data. MongoDB Atlas network rules must permit the Render service's outbound addresses.

The Blueprint selects the free plan. Free services sleep when idle: the background worker cannot run while the service is asleep. Deadlines remain enforced and expired exams are graded from their last saved answers when the service wakes. For uninterrupted exam hosting and prompt unattended grading, use an always-on paid web service. The supplied supervisor starts both processes and stops the container if either exits, allowing Render to restart it. This configuration intentionally uses one Gunicorn worker so the in-memory rate limiter has one process; use shared limiter storage when scaling to multiple processes or instances.

To test this production startup locally after building React:

```sh
cd backend
PORT=10000 ../.venv/bin/python serve.py
```

Then open http://127.0.0.1:10000. Existing local development commands remain available.
