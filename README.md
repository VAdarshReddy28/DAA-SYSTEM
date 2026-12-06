# MedOptima — Intelligent Healthcare Appointment Scheduling System

An end-to-end hospital appointment scheduling web application powered by **Python 3.12**, **Flask**, **SQLAlchemy**, **Chart.js**, a **Deterministic Greedy Scheduling Algorithm**, and a **Multi-Generation Genetic Algorithm Optimization Engine**.

Built with three role-based clinical portals (**Patient**, **Doctor**, **Administrator**), real database persistence (**SQLite** for local development, **PostgreSQL** for production on Render), emergency triage prioritization, conflict prevention, and live algorithm benchmarking.

---

## Key Features

### Three Role-Based Portals (Backend-Enforced Authorization)
- **Patient Portal** (`/patient/*`)
  - Self-registration and secure login with `werkzeug.security` password hashing
  - Appointment booking by medical department, optional preferred doctor, date/time, consultation reason, priority tier, and emergency flagging
  - Real-time appointment status tracking, audit history, reschedule requests, and cancellation
  - Profile management and notification center
- **Doctor Portal** (`/doctor/*`)
  - Daily and weekly clinical schedule views with patient details and consultation reasons
  - Weekly shift/availability management (`DoctorAvailability`)
  - Consultation status updates (`completed` / `cancelled`) with clinical notes
  - Active department emergency alerts and daily workload utilization meter
- **Admin Portal** (`/admin/*`)
  - Live hospital KPIs (total patients, doctors, appointments, today's load, confirmed, pending, emergency, unscheduled)
  - Patient, Doctor, Department, and Appointment management with manual double-booking prevention
  - Greedy Scheduling dashboard, Genetic Algorithm hyperparameter optimizer with Chart.js fitness convergence curve, side-by-side Algorithm Comparison analytics, unscheduled diagnostics & rescue queue, reports, and CSV export

### Scheduling & Optimization Algorithms
- **Greedy Scheduling Algorithm (`app/algorithms/greedy.py`)**:
  - Deterministically prioritizes emergency cases first, then sorts by priority score and preferred timestamp
  - Validates department compatibility, doctor shift availability, consultation duration, daily appointment caps, and zero slot overlaps
  - Records diagnostic reasons for any unscheduled requests
- **Genetic Algorithm (`app/algorithms/genetic.py` & `app/algorithms/fitness.py`)**:
  - Slot-based chromosome representation seeded with Greedy + randomized feasible individuals
  - Tournament selection, uniform crossover, slot-window mutation, elitism, and a `repair_chromosome` operator enforcing all hard constraints (zero overlapping appointments, strict availability bounds, department compatibility, no emergency displacement)
  - Multi-objective fitness function optimizing scheduling completion, emergency wait time, priority-weighted wait time, doctor preference match, and doctor workload balance (standard deviation)
- **Algorithm Comparison (`app/algorithms/comparison.py`)**:
  - Evaluates Greedy and Genetic Algorithm on the exact same database snapshot and persists comparable `SchedulingResult` metrics

---

## Technology Stack

- **Backend**: Python 3.12, Flask 3.1, Flask-SQLAlchemy 3.1, SQLAlchemy 2.0, Gunicorn 23.0
- **Database**: SQLite (`database/healthcare.db` locally) / PostgreSQL (`psycopg` driver via `DATABASE_URL` in production)
- **Frontend**: HTML5, responsive CSS3, Vanilla JavaScript, Chart.js 4.4
- **Testing**: `pytest` 8.3

---

## Synthetic Demo Accounts

All seeded records (`app/services/seed_service.py`) are 100% synthetic demonstration data. No real patient information is included.

| Role | Login URL | Username | Default Demo Password |
| :--- | :--- | :--- | :--- |
| **Admin** | `/auth/admin/login` | `admin` | `AdminPassword123!` |
| **Doctor (Cardiology)** | `/auth/doctor/login` | `dr.sharma` | `DoctorPassword123!` |
| **Doctor (Emergency)** | `/auth/doctor/login` | `dr.verma` | `DoctorPassword123!` |
| **Patient** | `/auth/patient/login` | `rahul.sen` | `PatientPassword123!` |

> **Production Security Note**: Never deploy with default demo passwords or an unset `SECRET_KEY`. Override `DEMO_ADMIN_PASSWORD`, `DEMO_DOCTOR_PASSWORD`, `DEMO_PATIENT_PASSWORD`, and `SECRET_KEY` via environment variables (see `.env.example`).

---

## Local Installation & Setup

1. **Create and activate a virtual environment**:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

2. **Install dependencies**:
   ```powershell
   python -m pip install -r requirements.txt
   ```

3. **Configure local environment variables (optional)**:
   ```powershell
   Copy-Item .env.example .env
   ```
   Leave `DATABASE_URL` unset locally to use SQLite (`database/healthcare.db`).

4. **Run the automated test suite**:
   ```powershell
   pytest -v
   ```

5. **Start the development server**:
   ```powershell
   python run.py
   ```
   Visit `http://127.0.0.1:5000`.

---

## Deployment on Render (GitHub + Blueprint)

This repository includes [render.yaml](render.yaml), [Procfile](Procfile), and [wsgi.py](wsgi.py) pre-configured for **Render** with a managed **PostgreSQL** database so patient, doctor, and appointment data persist across redeployments:

1. Push this repository to GitHub (`.gitignore` automatically excludes `.venv/`, `.env`, `database/*.db`, `__pycache__/`, and local exports).
2. In the [Render Dashboard](https://dashboard.render.com), click **New + → Blueprint** and connect your GitHub repository.
3. Render reads `render.yaml` to:
   - Provision the `medoptima-db` PostgreSQL database and inject `DATABASE_URL`
   - Install dependencies (`pip install -r requirements.txt`)
   - Generate a secure `SECRET_KEY`
   - Start Gunicorn with `gunicorn wsgi:app --bind 0.0.0.0:$PORT --preload --workers 2 --threads 4 --timeout 120`
   - Monitor `/health`
4. Set custom `DEMO_ADMIN_PASSWORD`, `DEMO_DOCTOR_PASSWORD`, and `DEMO_PATIENT_PASSWORD` in Render's **Environment** tab before initial boot if deploying publicly.

---

## Project Structure

```text
Intelligent-Healthcare-Scheduling-System/
├── app/
│   ├── __init__.py          # Application factory, ProxyFix, SQLite pragmas, seeding
│   ├── config.py            # Dev, Testing, and Production configurations
│   ├── extensions.py        # SQLAlchemy instance
│   ├── models/              # User, Patient, Doctor, Department, Appointment, Availability, History, SchedulingResult, Notification
│   ├── auth/                # Role-based decorators & login/registration routes
│   ├── main/                # Public homepage, /health, department-doctors API
│   ├── patient/             # Patient portal routes
│   ├── doctor/              # Doctor portal routes
│   ├── admin/               # Admin portal & algorithm execution routes
│   ├── algorithms/          # Greedy, Genetic Algorithm, Fitness, Comparison
│   ├── services/            # Appointment validation, notifications, idempotent seeding
│   ├── static/              # Responsive CSS & JavaScript
│   └── templates/           # Jinja2 templates for all portals
├── tests/                   # Automated pytest suite
├── .env.example             # Environment variable template
├── .gitignore               # Excludes secrets, .env, .venv, and local DB files
├── Procfile                 # Gunicorn startup definition
├── render.yaml              # Render Blueprint (Web Service + PostgreSQL)
├── requirements.txt         # Python dependencies
├── run.py                   # Local development runner
└── wsgi.py                  # Production WSGI entrypoint
```
