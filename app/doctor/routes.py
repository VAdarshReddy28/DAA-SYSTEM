from datetime import date, datetime, timedelta
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from app.auth.decorators import role_required
from app.extensions import db
from app.models import (
    DAY_NAMES,
    Appointment,
    DoctorAvailability,
    Notification,
)
from app.services.appointment_service import transition_appointment_status
from app.services.notification_service import mark_all_as_read, mark_as_read

doctor_bp = Blueprint("doctor", __name__, url_prefix="/doctor")


def _current_doctor():
    doctor = g.current_user.doctor_profile
    if not doctor:
        abort(403)
    return doctor


@doctor_bp.route("/dashboard")
@role_required("doctor")
def dashboard():
    doctor = _current_doctor()
    today = date.today()
    week_end = today + timedelta(days=6)

    todays_appointments = (
        Appointment.query.filter(
            Appointment.doctor_id == doctor.id,
            Appointment.scheduled_date == today,
            Appointment.status.in_(["confirmed", "completed"]),
        )
        .order_by(Appointment.scheduled_start_time.asc())
        .all()
    )
    upcoming_week = (
        Appointment.query.filter(
            Appointment.doctor_id == doctor.id,
            Appointment.scheduled_date >= today,
            Appointment.scheduled_date <= week_end,
            Appointment.status == "confirmed",
        )
        .order_by(Appointment.scheduled_date.asc(), Appointment.scheduled_start_time.asc())
        .all()
    )
    emergency_alerts = (
        Appointment.query.filter(
            Appointment.is_emergency.is_(True),
            Appointment.department_id == doctor.department_id,
            Appointment.status.in_(["pending", "confirmed"]),
        )
        .order_by(Appointment.created_at.desc())
        .all()
    )
    notifications = (
        Notification.query.filter_by(user_id=g.current_user.id)
        .order_by(Notification.created_at.desc())
        .limit(6)
        .all()
    )

    total_assigned = Appointment.query.filter_by(doctor_id=doctor.id).count()
    completed_count = Appointment.query.filter_by(doctor_id=doctor.id, status="completed").count()
    confirmed_count = Appointment.query.filter_by(doctor_id=doctor.id, status="confirmed").count()
    today_load = sum(1 for a in todays_appointments if a.status == "confirmed")
    utilization_pct = (
        round((len(todays_appointments) / max(1, doctor.max_daily_appointments)) * 100, 1)
    )

    metrics = {
        "today_total": len(todays_appointments),
        "today_remaining": today_load,
        "week_confirmed": len(upcoming_week),
        "total_assigned": total_assigned,
        "completed": completed_count,
        "confirmed": confirmed_count,
        "utilization_pct": min(100.0, utilization_pct),
        "emergency_count": len(emergency_alerts),
    }

    return render_template(
        "doctor/dashboard.html",
        doctor=doctor,
        metrics=metrics,
        todays_appointments=todays_appointments,
        upcoming_week=upcoming_week[:8],
        emergency_alerts=emergency_alerts,
        notifications=notifications,
    )


@doctor_bp.route("/schedule")
@role_required("doctor")
def schedule():
    doctor = _current_doctor()
    view_mode = (request.args.get("view") or "weekly").strip().lower()
    date_str = (request.args.get("date") or "").strip()

    try:
        anchor_date = datetime.strptime(date_str, "%Y-%m-%d").date() if date_str else date.today()
    except ValueError:
        anchor_date = date.today()

    if view_mode == "daily":
        start_d = anchor_date
        end_d = anchor_date
    else:
        # 7-day rolling window starting from anchor_date (or Monday of that week)
        start_d = anchor_date - timedelta(days=anchor_date.weekday())
        end_d = start_d + timedelta(days=6)

    appointments = (
        Appointment.query.filter(
            Appointment.doctor_id == doctor.id,
            Appointment.scheduled_date >= start_d,
            Appointment.scheduled_date <= end_d,
            Appointment.status.in_(["confirmed", "completed"]),
        )
        .order_by(Appointment.scheduled_date.asc(), Appointment.scheduled_start_time.asc())
        .all()
    )

    pending_for_me = (
        Appointment.query.filter(
            Appointment.doctor_id == doctor.id,
            Appointment.status.in_(["pending", "reschedule_requested"]),
        )
        .order_by(Appointment.is_emergency.desc(), Appointment.preferred_date.asc())
        .all()
    )

    return render_template(
        "doctor/schedule.html",
        doctor=doctor,
        view_mode=view_mode,
        anchor_date=anchor_date,
        start_d=start_d,
        end_d=end_d,
        appointments=appointments,
        pending_for_me=pending_for_me,
    )


@doctor_bp.route("/appointments/<int:appointment_id>/status", methods=["POST"])
@role_required("doctor")
def update_appointment_status(appointment_id: int):
    doctor = _current_doctor()
    appt = db.session.get(Appointment, appointment_id)
    if not appt:
        abort(404)
    if appt.doctor_id != doctor.id:
        abort(403)

    new_status = (request.form.get("status") or "").strip().lower()
    remarks = (request.form.get("remarks") or "").strip()
    clinical_notes = (request.form.get("notes") or "").strip()

    if clinical_notes:
        appt.notes = clinical_notes

    try:
        transition_appointment_status(
            appointment=appt,
            new_status=new_status,
            actor_user_id=g.current_user.id,
            action=f"DOCTOR_MARKED_{new_status.upper()}",
            remarks=remarks or f"Updated by Dr. {doctor.full_name}.",
        )
        flash(f"Appointment {appt.reference_code} marked as {new_status}.", "success")
    except ValueError as exc:
        flash(str(exc), "danger")

    return redirect(request.referrer or url_for("doctor.schedule"))


@doctor_bp.route("/availability", methods=["GET", "POST"])
@role_required("doctor")
def availability():
    doctor = _current_doctor()

    if request.method == "POST":
        action = request.form.get("action")
        try:
            if action == "toggle_overall":
                doctor.is_available = not doctor.is_available
                db.session.commit()
                flash(
                    f"Overall availability set to {'Available' if doctor.is_available else 'Unavailable'}.",
                    "info",
                )
            elif action == "add_slot":
                dow = request.form.get("day_of_week", type=int)
                s_str = (request.form.get("start_time") or "").strip()
                e_str = (request.form.get("end_time") or "").strip()
                slot_dur = request.form.get("slot_duration_minutes", type=int) or doctor.consultation_duration_minutes

                if dow is None or dow < 0 or dow > 6:
                    raise ValueError("Invalid day of week.")
                s_time = datetime.strptime(s_str, "%H:%M").time()
                e_time = datetime.strptime(e_str, "%H:%M").time()
                if e_time <= s_time:
                    raise ValueError("End time must be after start time.")

                exists = DoctorAvailability.query.filter_by(
                    doctor_id=doctor.id, day_of_week=dow, start_time=s_time
                ).first()
                if exists:
                    exists.end_time = e_time
                    exists.slot_duration_minutes = slot_dur
                    exists.is_active = True
                else:
                    db.session.add(
                        DoctorAvailability(
                            doctor_id=doctor.id,
                            day_of_week=dow,
                            start_time=s_time,
                            end_time=e_time,
                            slot_duration_minutes=slot_dur,
                            is_active=True,
                        )
                    )
                db.session.commit()
                flash(f"Availability block saved for {DAY_NAMES[dow]}.", "success")
            elif action == "toggle_slot":
                av_id = request.form.get("availability_id", type=int)
                av = db.session.get(DoctorAvailability, av_id)
                if not av or av.doctor_id != doctor.id:
                    abort(403)
                av.is_active = not av.is_active
                db.session.commit()
                flash("Availability slot updated.", "info")
            elif action == "delete_slot":
                av_id = request.form.get("availability_id", type=int)
                av = db.session.get(DoctorAvailability, av_id)
                if not av or av.doctor_id != doctor.id:
                    abort(403)
                db.session.delete(av)
                db.session.commit()
                flash("Availability slot removed.", "info")
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")

        return redirect(url_for("doctor.availability"))

    slots = (
        DoctorAvailability.query.filter_by(doctor_id=doctor.id)
        .order_by(DoctorAvailability.day_of_week.asc(), DoctorAvailability.start_time.asc())
        .all()
    )
    return render_template(
        "doctor/availability.html",
        doctor=doctor,
        slots=slots,
        day_names=DAY_NAMES,
    )


@doctor_bp.route("/profile", methods=["GET", "POST"])
@role_required("doctor")
def profile():
    doctor = _current_doctor()
    user = g.current_user

    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        phone = (request.form.get("phone") or "").strip()
        qualification = (request.form.get("qualification") or "").strip()
        bio = (request.form.get("bio") or "").strip()
        max_daily = request.form.get("max_daily_appointments", type=int)

        try:
            if len(full_name) < 2:
                raise ValueError("Full name is required.")
            user.full_name = full_name
            user.phone = phone or None
            doctor.qualification = qualification or None
            doctor.bio = bio or None
            if max_daily and 1 <= max_daily <= 40:
                doctor.max_daily_appointments = max_daily
            db.session.commit()
            flash("Doctor profile updated.", "success")
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")

    return render_template("doctor/profile.html", doctor=doctor, user=user)


@doctor_bp.route("/notifications", methods=["GET", "POST"])
@role_required("doctor")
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
        return redirect(url_for("doctor.notifications"))

    items = (
        Notification.query.filter_by(user_id=g.current_user.id)
        .order_by(Notification.created_at.desc())
        .all()
    )
    return render_template("doctor/notifications.html", notifications=items)
