from datetime import date, datetime
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from app.auth.decorators import role_required
from app.extensions import db
from app.models import Appointment, Department, Doctor, Notification
from app.services.appointment_service import (
    create_appointment,
    transition_appointment_status,
)
from app.services.notification_service import mark_all_as_read, mark_as_read

patient_bp = Blueprint("patient", __name__, url_prefix="/patient")


def _current_patient():
    patient = g.current_user.patient_profile
    if not patient:
        abort(403)
    return patient


@patient_bp.route("/dashboard")
@role_required("patient")
def dashboard():
    patient = _current_patient()
    appointments = (
        Appointment.query.filter_by(patient_id=patient.id)
        .order_by(Appointment.created_at.desc())
        .all()
    )
    upcoming = (
        Appointment.query.filter(
            Appointment.patient_id == patient.id,
            Appointment.status == "confirmed",
            Appointment.scheduled_date >= date.today(),
        )
        .order_by(Appointment.scheduled_date.asc(), Appointment.scheduled_start_time.asc())
        .all()
    )
    notifications = (
        Notification.query.filter_by(user_id=g.current_user.id)
        .order_by(Notification.created_at.desc())
        .limit(6)
        .all()
    )

    counts = {
        "total": len(appointments),
        "confirmed": sum(1 for a in appointments if a.status == "confirmed"),
        "pending": sum(1 for a in appointments if a.status in ("pending", "reschedule_requested")),
        "completed": sum(1 for a in appointments if a.status == "completed"),
        "unscheduled": sum(1 for a in appointments if a.status == "unscheduled"),
    }
    return render_template(
        "patient/dashboard.html",
        patient=patient,
        counts=counts,
        upcoming=upcoming,
        recent_appointments=appointments[:6],
        notifications=notifications,
    )


@patient_bp.route("/book", methods=["GET", "POST"])
@role_required("patient")
def book_appointment():
    patient = _current_patient()
    departments = Department.query.filter_by(is_active=True).order_by(Department.name.asc()).all()
    doctors = Doctor.query.filter_by(is_available=True).order_by(Doctor.id.asc()).all()

    if request.method == "POST":
        dept_id = request.form.get("department_id", type=int)
        doctor_id = request.form.get("doctor_id", type=int) or None
        pref_date_str = (request.form.get("preferred_date") or "").strip()
        pref_time_str = (request.form.get("preferred_time") or "").strip()
        priority = (request.form.get("priority") or "normal").strip().lower()
        is_emergency = request.form.get("is_emergency") == "on" or priority == "emergency"
        reason = (request.form.get("consultation_reason") or "").strip()
        notes = (request.form.get("notes") or "").strip()

        try:
            if not dept_id:
                raise ValueError("Please choose a medical department.")
            pref_date = datetime.strptime(pref_date_str, "%Y-%m-%d").date()
            pref_time = datetime.strptime(pref_time_str, "%H:%M").time()

            appt = create_appointment(
                patient_id=patient.id,
                department_id=dept_id,
                doctor_id=doctor_id,
                preferred_date=pref_date,
                preferred_time=pref_time,
                consultation_reason=reason,
                priority=priority,
                is_emergency=is_emergency,
                notes=notes or None,
                created_by_user_id=g.current_user.id,
            )
            flash(
                f"Appointment request {appt.reference_code} submitted! "
                f"Status: Pending optimization.",
                "success",
            )
            return redirect(url_for("patient.appointments", highlight=appt.reference_code))
        except ValueError as exc:
            flash(str(exc), "danger")

    return render_template(
        "patient/book.html",
        patient=patient,
        departments=departments,
        doctors=doctors,
        default_date=date.today().isoformat(),
    )


@patient_bp.route("/appointments")
@role_required("patient")
def appointments():
    patient = _current_patient()
    status_filter = (request.args.get("status") or "all").strip().lower()
    highlight = (request.args.get("highlight") or "").strip()

    query = Appointment.query.filter_by(patient_id=patient.id)
    if status_filter != "all":
        query = query.filter_by(status=status_filter)

    items = query.order_by(Appointment.created_at.desc()).all()
    return render_template(
        "patient/appointments.html",
        patient=patient,
        appointments=items,
        status_filter=status_filter,
        highlight=highlight,
    )


@patient_bp.route("/appointments/<int:appointment_id>/cancel", methods=["POST"])
@role_required("patient")
def cancel_appointment(appointment_id: int):
    patient = _current_patient()
    appt = db.session.get(Appointment, appointment_id)
    if not appt:
        abort(404)
    if appt.patient_id != patient.id:
        abort(403)

    remarks = (request.form.get("remarks") or "Cancelled by patient via portal.").strip()
    try:
        transition_appointment_status(
            appointment=appt,
            new_status="cancelled",
            actor_user_id=g.current_user.id,
            action="PATIENT_CANCELLED",
            remarks=remarks,
        )
        flash(f"Appointment {appt.reference_code} has been cancelled.", "info")
    except ValueError as exc:
        flash(str(exc), "danger")

    return redirect(url_for("patient.appointments"))


@patient_bp.route("/appointments/<int:appointment_id>/reschedule", methods=["POST"])
@role_required("patient")
def reschedule_appointment(appointment_id: int):
    patient = _current_patient()
    appt = db.session.get(Appointment, appointment_id)
    if not appt:
        abort(404)
    if appt.patient_id != patient.id:
        abort(403)

    new_date_str = (request.form.get("preferred_date") or "").strip()
    new_time_str = (request.form.get("preferred_time") or "").strip()
    remarks = (request.form.get("remarks") or "Reschedule requested by patient.").strip()

    try:
        new_date = datetime.strptime(new_date_str, "%Y-%m-%d").date()
        new_time = datetime.strptime(new_time_str, "%H:%M").time()

        appt.preferred_date = new_date
        appt.preferred_time = new_time
        appt.scheduled_date = None
        appt.scheduled_start_time = None
        appt.scheduled_end_time = None
        appt.waiting_time_minutes = None

        transition_appointment_status(
            appointment=appt,
            new_status="reschedule_requested",
            actor_user_id=g.current_user.id,
            action="PATIENT_RESCHEDULE_REQUEST",
            remarks=f"{remarks} New preferred slot: {new_date.isoformat()} {new_time.strftime('%H:%M')}.",
        )
        flash(
            f"Reschedule request submitted for {appt.reference_code}. "
            f"It is queued for re-optimization.",
            "success",
        )
    except ValueError as exc:
        db.session.rollback()
        flash(f"Could not submit reschedule request: {exc}", "danger")

    return redirect(url_for("patient.appointments"))


@patient_bp.route("/profile", methods=["GET", "POST"])
@role_required("patient")
def profile():
    patient = _current_patient()
    user = g.current_user

    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        phone = (request.form.get("phone") or "").strip()
        dob_str = (request.form.get("date_of_birth") or "").strip()
        gender = (request.form.get("gender") or "").strip()
        blood_group = (request.form.get("blood_group") or "").strip()
        address = (request.form.get("address") or "").strip()
        emergency_contact = (request.form.get("emergency_contact") or "").strip()

        try:
            if len(full_name) < 2:
                raise ValueError("Full name must be at least 2 characters.")
            user.full_name = full_name
            user.phone = phone or None
            if dob_str:
                patient.date_of_birth = datetime.strptime(dob_str, "%Y-%m-%d").date()
            patient.gender = gender or None
            patient.blood_group = blood_group or None
            patient.address = address or None
            patient.emergency_contact = emergency_contact or None
            db.session.commit()
            flash("Patient profile updated successfully.", "success")
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")

    return render_template("patient/profile.html", patient=patient, user=user)


@patient_bp.route("/notifications", methods=["GET", "POST"])
@role_required("patient")
def notifications():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "mark_all":
            mark_all_as_read(g.current_user.id)
            flash("All notifications marked as read.", "success")
        elif action == "mark_one":
            notif_id = request.form.get("notification_id", type=int)
            if notif_id:
                mark_as_read(notif_id, g.current_user.id)
        return redirect(url_for("patient.notifications"))

    items = (
        Notification.query.filter_by(user_id=g.current_user.id)
        .order_by(Notification.created_at.desc())
        .all()
    )
    return render_template("patient/notifications.html", notifications=items)
