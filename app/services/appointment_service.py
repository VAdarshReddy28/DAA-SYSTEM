import uuid
from datetime import date, datetime, time, timedelta
from app.extensions import db
from app.models import (
    Appointment,
    AppointmentHistory,
    Department,
    Doctor,
    DoctorAvailability,
    Patient,
)
from app.services.notification_service import (
    create_notification,
    notify_admins,
    notify_appointment_event,
)


def generate_reference_code(prefix: str = "APT") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


def time_to_minutes(t: time) -> int:
    return t.hour * 60 + t.minute


def minutes_to_time(total_minutes: int) -> time:
    total_minutes = max(0, min(total_minutes, 23 * 60 + 59))
    return time(hour=total_minutes // 60, minute=total_minutes % 60)


def compute_end_time(start_t: time, duration_minutes: int) -> time:
    dt = datetime.combine(date.today(), start_t) + timedelta(minutes=duration_minutes)
    return dt.time()


def compute_waiting_minutes(
    preferred_date: date,
    preferred_time: time,
    scheduled_date: date,
    scheduled_start_time: time,
) -> int:
    pref_dt = datetime.combine(preferred_date, preferred_time)
    sched_dt = datetime.combine(scheduled_date, scheduled_start_time)
    diff = int((sched_dt - pref_dt).total_seconds() // 60)
    return max(0, diff)


def has_doctor_conflict(
    doctor_id: int,
    target_date: date,
    start_time: time,
    end_time: time,
    exclude_appointment_id: int | None = None,
) -> bool:
    """Return True if the doctor already has a confirmed overlapping appointment."""
    query = Appointment.query.filter(
        Appointment.doctor_id == doctor_id,
        Appointment.scheduled_date == target_date,
        Appointment.status == "confirmed",
    )
    if exclude_appointment_id is not None:
        query = query.filter(Appointment.id != exclude_appointment_id)

    for existing in query.all():
        if not existing.scheduled_start_time or not existing.scheduled_end_time:
            continue
        if start_time < existing.scheduled_end_time and end_time > existing.scheduled_start_time:
            return True
    return False


def is_within_doctor_availability(
    doctor_id: int,
    target_date: date,
    start_time: time,
    end_time: time,
) -> bool:
    """Verify target slot falls inside an active DoctorAvailability block."""
    dow = target_date.weekday()
    blocks = DoctorAvailability.query.filter_by(
        doctor_id=doctor_id, day_of_week=dow, is_active=True
    ).all()
    for block in blocks:
        if start_time >= block.start_time and end_time <= block.end_time:
            return True
    return False


def create_appointment(
    patient_id: int,
    department_id: int,
    preferred_date: date,
    preferred_time: time,
    consultation_reason: str,
    doctor_id: int | None = None,
    priority: str = "normal",
    is_emergency: bool = False,
    duration_minutes: int | None = None,
    notes: str | None = None,
    created_by_user_id: int | None = None,
) -> Appointment:
    patient = db.session.get(Patient, patient_id)
    if not patient:
        raise ValueError("Selected patient record was not found.")

    department = db.session.get(Department, department_id)
    if not department or not department.is_active:
        raise ValueError("Selected department is unavailable.")

    doctor = None
    if doctor_id:
        doctor = db.session.get(Doctor, doctor_id)
        if not doctor:
            raise ValueError("Selected doctor was not found.")
        if doctor.department_id != department.id:
            raise ValueError("Selected doctor does not belong to the chosen department.")

    if not consultation_reason or len(consultation_reason.strip()) < 3:
        raise ValueError("Consultation reason must be at least 3 characters long.")

    norm_priority, priority_score, emergency_flag = Appointment.compute_priority_score(
        priority, is_emergency
    )
    duration = duration_minutes or (
        doctor.consultation_duration_minutes if doctor else 30
    )

    try:
        appt = Appointment(
            reference_code=generate_reference_code(),
            patient_id=patient.id,
            doctor_id=doctor.id if doctor else None,
            department_id=department.id,
            preferred_date=preferred_date,
            preferred_time=preferred_time,
            duration_minutes=duration,
            priority=norm_priority,
            priority_score=priority_score,
            is_emergency=emergency_flag,
            status="pending",
            consultation_reason=consultation_reason.strip(),
            notes=notes.strip() if notes else None,
        )
        db.session.add(appt)
        db.session.flush()

        history = AppointmentHistory(
            appointment_id=appt.id,
            changed_by_user_id=created_by_user_id or patient.user_id,
            previous_status=None,
            new_status="pending",
            action="BOOKED",
            remarks=(
                f"Appointment requested for {preferred_date.isoformat()} "
                f"at {preferred_time.strftime('%H:%M')} (priority: {norm_priority})."
            ),
        )
        db.session.add(history)

        notify_appointment_event(
            appt,
            title=f"{'EMERGENCY ' if emergency_flag else ''}Appointment Request Submitted ({appt.reference_code})",
            message=(
                f"Consultation in {department.name} requested for {preferred_date.isoformat()} "
                f"at {preferred_time.strftime('%H:%M')}."
            ),
            category="emergency" if emergency_flag else "appointment",
            notify_patient=True,
            notify_doctor=bool(doctor),
            notify_admin=True,
            commit=False,
        )

        if emergency_flag and not doctor:
            dept_doctors = Doctor.query.filter_by(department_id=department.id, is_available=True).all()
            for d in dept_doctors:
                create_notification(
                    user_id=d.user_id,
                    title=f"Emergency Alert: {department.name} ({appt.reference_code})",
                    message=(
                        f"Emergency appointment submitted by {patient.full_name}. "
                        f"Reason: {appt.consultation_reason[:120]}"
                    ),
                    category="emergency",
                    appointment_id=appt.id,
                    commit=False,
                )

        db.session.commit()
        return appt
    except Exception:
        db.session.rollback()
        raise


def transition_appointment_status(
    appointment: Appointment,
    new_status: str,
    actor_user_id: int | None,
    action: str | None = None,
    remarks: str | None = None,
    scheduled_date: date | None = None,
    scheduled_start_time: time | None = None,
    scheduled_end_time: time | None = None,
    doctor_id: int | None = None,
    algorithm_used: str | None = None,
) -> Appointment:
    if not appointment.can_transition_to(new_status):
        raise ValueError(
            f"Cannot transition appointment {appointment.reference_code} "
            f"from '{appointment.status}' to '{new_status}'."
        )

    prev_status = appointment.status
    target_doctor_id = doctor_id if doctor_id is not None else appointment.doctor_id

    try:
        if new_status == "confirmed":
            if not target_doctor_id or not scheduled_date or not scheduled_start_time:
                raise ValueError("Confirmed appointments require a doctor, scheduled date, and start time.")
            doctor = db.session.get(Doctor, target_doctor_id)
            if not doctor:
                raise ValueError("Assigned doctor does not exist.")
            if doctor.department_id != appointment.department_id:
                raise ValueError("Assigned doctor does not belong to the appointment department.")

            end_t = scheduled_end_time or compute_end_time(
                scheduled_start_time, appointment.duration_minutes
            )
            if has_doctor_conflict(
                doctor.id,
                scheduled_date,
                scheduled_start_time,
                end_t,
                exclude_appointment_id=appointment.id,
            ):
                raise ValueError(
                    f"Double booking prevented: Dr. {doctor.full_name} already has a confirmed "
                    f"appointment overlapping {scheduled_start_time.strftime('%H:%M')} on {scheduled_date}."
                )

            appointment.doctor_id = doctor.id
            appointment.scheduled_date = scheduled_date
            appointment.scheduled_start_time = scheduled_start_time
            appointment.scheduled_end_time = end_t
            appointment.waiting_time_minutes = compute_waiting_minutes(
                appointment.preferred_date,
                appointment.preferred_time,
                scheduled_date,
                scheduled_start_time,
            )
            appointment.unscheduled_reason = None
            if algorithm_used:
                appointment.scheduling_algorithm_used = algorithm_used

        elif new_status in ("cancelled", "pending", "reschedule_requested"):
            if new_status == "cancelled":
                appointment.scheduled_date = None
                appointment.scheduled_start_time = None
                appointment.scheduled_end_time = None

        appointment.status = new_status

        history = AppointmentHistory(
            appointment_id=appointment.id,
            changed_by_user_id=actor_user_id,
            previous_status=prev_status,
            new_status=new_status,
            action=action or f"STATUS_{new_status.upper()}",
            remarks=remarks or f"Status updated from {prev_status} to {new_status}.",
        )
        db.session.add(history)

        notif_msg = (
            f"Appointment {appointment.reference_code} is now {new_status.replace('_', ' ').title()}."
        )
        if new_status == "confirmed" and appointment.scheduled_date and appointment.scheduled_start_time:
            doc_name = appointment.doctor.full_name if appointment.doctor else "Assigned Doctor"
            notif_msg = (
                f"Appointment {appointment.reference_code} confirmed with Dr. {doc_name} on "
                f"{appointment.scheduled_date.isoformat()} at {appointment.scheduled_start_time.strftime('%H:%M')}."
            )

        notify_appointment_event(
            appointment,
            title=f"Appointment {new_status.replace('_', ' ').title()} ({appointment.reference_code})",
            message=notif_msg,
            category="emergency" if appointment.is_emergency else "appointment",
            notify_patient=True,
            notify_doctor=bool(appointment.doctor_id),
            notify_admin=(new_status in ("reschedule_requested", "cancelled")),
            commit=False,
        )

        db.session.commit()
        return appointment
    except Exception:
        db.session.rollback()
        raise
