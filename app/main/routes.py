from flask import Blueprint, jsonify, render_template

from app.models import Appointment, Department, Doctor, Patient, SchedulingResult

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    departments = Department.query.filter_by(is_active=True).order_by(Department.name.asc()).all()
    doctors = (
        Doctor.query.filter_by(is_available=True)
        .order_by(Doctor.experience_years.desc())
        .limit(6)
        .all()
    )
    stats = {
        "departments": len(departments),
        "doctors": Doctor.query.count(),
        "patients": Patient.query.count(),
        "appointments": Appointment.query.count(),
        "confirmed": Appointment.query.filter_by(status="confirmed").count(),
    }
    latest_ga = (
        SchedulingResult.query.filter_by(algorithm_name="genetic")
        .order_by(SchedulingResult.created_at.desc())
        .first()
    )
    latest_greedy = (
        SchedulingResult.query.filter_by(algorithm_name="greedy")
        .order_by(SchedulingResult.created_at.desc())
        .first()
    )
    return render_template(
        "public/index.html",
        departments=departments,
        doctors=doctors,
        stats=stats,
        latest_ga=latest_ga,
        latest_greedy=latest_greedy,
    )


@main_bp.route("/api/departments/<int:dept_id>/doctors")
def doctors_by_department(dept_id: int):
    doctors = Doctor.query.filter_by(department_id=dept_id, is_available=True).all()
    return jsonify(
        [
            {
                "id": d.id,
                "name": d.full_name,
                "specialization": d.specialization,
                "duration_minutes": d.consultation_duration_minutes,
            }
            for d in doctors
        ]
    )


@main_bp.route("/health")
def health():
    return jsonify({"status": "ok"})
