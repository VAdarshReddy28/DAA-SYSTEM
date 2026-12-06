from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
import json
import uuid

from app.extensions import db
from app.models import (
    Appointment,
    AppointmentHistory,
    Department,
    Doctor,
    DoctorAvailability,
    SchedulingResult,
)
from app.services.appointment_service import (
    compute_end_time,
    compute_waiting_minutes,
    minutes_to_time,
    time_to_minutes,
)
from app.services.notification_service import notify_admins, notify_appointment_event


@dataclass(frozen=True)
class Slot:
    doctor_id: int
    doctor_name: str
    department_id: int
    slot_date: date
    start_minute: int
    end_minute: int

    @property
    def start_time(self) -> time:
        return minutes_to_time(self.start_minute)

    @property
    def end_time(self) -> time:
        return minutes_to_time(self.end_minute)

    @property
    def day_of_week(self) -> int:
        return self.slot_date.weekday()

    def overlaps(self, other: Slot) -> bool:
        if self.doctor_id != other.doctor_id or self.slot_date != other.slot_date:
            return False
        return self.start_minute < other.end_minute and self.end_minute > other.start_minute


@dataclass
class AppointmentRequest:
    id: int
    reference_code: str
    patient_id: int
    preferred_doctor_id: int | None
    department_id: int
    preferred_date: date
    preferred_time: time
    duration_minutes: int
    priority: str
    priority_score: int
    is_emergency: bool
    created_at: datetime

    @property
    def preferred_dt(self) -> datetime:
        return datetime.combine(self.preferred_date, self.preferred_time)


@dataclass
class ScheduleContext:
    requests: list[AppointmentRequest]
    doctors_by_id: dict[int, dict]
    dept_doctors: dict[int, list[int]]
    existing_confirmed: dict[int, dict[date, list[tuple[int, int]]]]
    existing_daily_counts: dict[tuple[int, date], int]
    availability_blocks: dict[tuple[int, int], list[tuple[int, int]]]
    candidate_slots_by_appt: dict[int, list[Slot]] = field(default_factory=dict)
    horizon_days: int = 7


def slot_waiting_minutes(req: AppointmentRequest, slot: Slot) -> int:
    sched_dt = datetime.combine(slot.slot_date, slot.start_time)
    diff = int((sched_dt - req.preferred_dt).total_seconds() // 60)
    return max(0, diff)


def build_schedule_context(
    horizon_days: int = 7,
    include_unscheduled: bool = True,
    appointment_ids: list[int] | None = None,
) -> ScheduleContext:
    statuses = ["pending", "reschedule_requested"]
    if include_unscheduled:
        statuses.append("unscheduled")

    query = Appointment.query.filter(Appointment.status.in_(statuses))
    if appointment_ids is not None:
        query = query.filter(Appointment.id.in_(appointment_ids))

    raw_requests = query.order_by(
        Appointment.is_emergency.desc(),
        Appointment.priority_score.desc(),
        Appointment.preferred_date.asc(),
        Appointment.preferred_time.asc(),
        Appointment.created_at.asc(),
        Appointment.id.asc(),
    ).all()

    requests = [
        AppointmentRequest(
            id=a.id,
            reference_code=a.reference_code,
            patient_id=a.patient_id,
            preferred_doctor_id=a.doctor_id,
            department_id=a.department_id,
            preferred_date=a.preferred_date,
            preferred_time=a.preferred_time,
            duration_minutes=max(10, a.duration_minutes or 30),
            priority=a.priority,
            priority_score=a.priority_score,
            is_emergency=a.is_emergency,
            created_at=a.created_at,
        )
        for a in raw_requests
    ]

    doctors = Doctor.query.filter_by(is_available=True).all()
    doctors_by_id: dict[int, dict] = {}
    dept_doctors: dict[int, list[int]] = {}
    for doc in doctors:
        doctors_by_id[doc.id] = {
            "id": doc.id,
            "name": doc.full_name,
            "department_id": doc.department_id,
            "max_daily_appointments": doc.max_daily_appointments or 14,
            "default_duration": doc.consultation_duration_minutes or 30,
        }
        dept_doctors.setdefault(doc.department_id, []).append(doc.id)

    # Availability blocks indexed by (doctor_id, day_of_week)
    availability_blocks: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for av in DoctorAvailability.query.filter_by(is_active=True).all():
        key = (av.doctor_id, av.day_of_week)
        availability_blocks.setdefault(key, []).append(
            (time_to_minutes(av.start_time), time_to_minutes(av.end_time))
        )

    # Existing confirmed appointments (hard non-overlap boundary)
    confirmed_appts = Appointment.query.filter(
        Appointment.status == "confirmed",
        Appointment.doctor_id.isnot(None),
        Appointment.scheduled_date.isnot(None),
        Appointment.scheduled_start_time.isnot(None),
        Appointment.scheduled_end_time.isnot(None),
    ).all()

    existing_confirmed: dict[int, dict[date, list[tuple[int, int]]]] = {}
    existing_daily_counts: dict[tuple[int, date], int] = {}
    for c in confirmed_appts:
        s_min = time_to_minutes(c.scheduled_start_time)
        e_min = time_to_minutes(c.scheduled_end_time)
        existing_confirmed.setdefault(c.doctor_id, {}).setdefault(
            c.scheduled_date, []
        ).append((s_min, e_min))
        existing_daily_counts[(c.doctor_id, c.scheduled_date)] = (
            existing_daily_counts.get((c.doctor_id, c.scheduled_date), 0) + 1
        )

    today = date.today()
    candidate_slots_by_appt: dict[int, list[Slot]] = {}

    for req in requests:
        doc_ids = dept_doctors.get(req.department_id, [])
        # Search starting from max(today, preferred_date) - if preferred_date is in past, start today
        start_search = max(today, req.preferred_date)
        slots: list[Slot] = []
        dur = req.duration_minutes
        pref_min = time_to_minutes(req.preferred_time)

        for day_offset in range(horizon_days):
            target_date = start_search + timedelta(days=day_offset)
            dow = target_date.weekday()

            for doc_id in doc_ids:
                doc_info = doctors_by_id[doc_id]
                if existing_daily_counts.get((doc_id, target_date), 0) >= doc_info["max_daily_appointments"]:
                    continue

                blocks = availability_blocks.get((doc_id, dow), [])
                busy_ranges = existing_confirmed.get(doc_id, {}).get(target_date, [])

                for b_start, b_end in blocks:
                    cur = b_start
                    while cur + dur <= b_end:
                        # On the exact preferred date, don't schedule earlier than preferred_time unless emergency
                        if target_date == req.preferred_date and not req.is_emergency and cur < pref_min:
                            cur += dur
                            continue

                        overlaps_existing = any(
                            cur < ex_end and (cur + dur) > ex_start
                            for ex_start, ex_end in busy_ranges
                        )
                        if not overlaps_existing:
                            slots.append(
                                Slot(
                                    doctor_id=doc_id,
                                    doctor_name=doc_info["name"],
                                    department_id=req.department_id,
                                    slot_date=target_date,
                                    start_minute=cur,
                                    end_minute=cur + dur,
                                )
                            )
                        cur += dur

        candidate_slots_by_appt[req.id] = slots

    return ScheduleContext(
        requests=requests,
        doctors_by_id=doctors_by_id,
        dept_doctors=dept_doctors,
        existing_confirmed=existing_confirmed,
        existing_daily_counts=existing_daily_counts,
        availability_blocks=availability_blocks,
        candidate_slots_by_appt=candidate_slots_by_appt,
        horizon_days=horizon_days,
    )


def diagnose_unscheduled_reason(req: AppointmentRequest, ctx: ScheduleContext) -> str:
    doc_ids = ctx.dept_doctors.get(req.department_id, [])
    if not doc_ids:
        return "No active available doctors in the requested department."
    if not ctx.candidate_slots_by_appt.get(req.id):
        return (
            f"No open availability slots found within {ctx.horizon_days}-day window "
            f"from {req.preferred_date.isoformat()} (outside shifts or fully booked)."
        )
    return "All compatible candidate time slots were occupied by higher-priority or emergency appointments."


def persist_schedule_result(
    ctx: ScheduleContext,
    assignments: dict[int, Slot | None],
    metrics: dict,
    algorithm_name: str,
    triggered_by_user_id: int | None = None,
    commit_appointments: bool = True,
    is_simulation: bool = False,
    generations_run: int | None = None,
    population_size: int | None = None,
    fitness_history: list | None = None,
    parameters: dict | None = None,
) -> SchedulingResult:
    """Persist SchedulingResult and optionally commit appointment allocations atomically."""
    run_code = f"RUN-{algorithm_name[:3].upper()}-{uuid.uuid4().hex[:6].upper()}"

    try:
        if commit_appointments:
            req_map = {r.id: r for r in ctx.requests}
            appt_objs = Appointment.query.filter(
                Appointment.id.in_(list(req_map.keys()))
            ).all()
            appt_by_id = {a.id: a for a in appt_objs}

            for req_id, slot in assignments.items():
                appt = appt_by_id.get(req_id)
                req = req_map.get(req_id)
                if not appt or not req:
                    continue
                prev_status = appt.status

                if slot is not None:
                    appt.doctor_id = slot.doctor_id
                    appt.scheduled_date = slot.slot_date
                    appt.scheduled_start_time = slot.start_time
                    appt.scheduled_end_time = slot.end_time
                    appt.waiting_time_minutes = compute_waiting_minutes(
                        appt.preferred_date,
                        appt.preferred_time,
                        slot.slot_date,
                        slot.start_time,
                    )
                    appt.status = "confirmed"
                    appt.scheduling_algorithm_used = algorithm_name
                    appt.unscheduled_reason = None

                    db.session.add(
                        AppointmentHistory(
                            appointment_id=appt.id,
                            changed_by_user_id=triggered_by_user_id,
                            previous_status=prev_status,
                            new_status="confirmed",
                            action=f"SCHEDULED_{algorithm_name.upper()}",
                            remarks=(
                                f"Allocated to Dr. {slot.doctor_name} on {slot.slot_date.isoformat()} "
                                f"{slot.start_time.strftime('%H:%M')}-{slot.end_time.strftime('%H:%M')} "
                                f"via {algorithm_name.title()} algorithm."
                            ),
                        )
                    )
                    notify_appointment_event(
                        appt,
                        title=f"Appointment Scheduled ({appt.reference_code})",
                        message=(
                            f"Scheduled with Dr. {slot.doctor_name} on {slot.slot_date.isoformat()} "
                            f"at {slot.start_time.strftime('%H:%M')} ({algorithm_name.title()} optimizer)."
                        ),
                        category="emergency" if appt.is_emergency else "schedule",
                        notify_patient=True,
                        notify_doctor=True,
                        notify_admin=False,
                        commit=False,
                    )
                else:
                    reason = diagnose_unscheduled_reason(req, ctx)
                    appt.status = "unscheduled"
                    appt.scheduled_date = None
                    appt.scheduled_start_time = None
                    appt.scheduled_end_time = None
                    appt.waiting_time_minutes = None
                    appt.scheduling_algorithm_used = algorithm_name
                    appt.unscheduled_reason = reason

                    db.session.add(
                        AppointmentHistory(
                            appointment_id=appt.id,
                            changed_by_user_id=triggered_by_user_id,
                            previous_status=prev_status,
                            new_status="unscheduled",
                            action=f"UNSCHEDULED_{algorithm_name.upper()}",
                            remarks=reason,
                        )
                    )
                    notify_appointment_event(
                        appt,
                        title=f"Appointment Unscheduled ({appt.reference_code})",
                        message=f"Could not allocate automatically: {reason}",
                        category="schedule",
                        notify_patient=True,
                        notify_doctor=False,
                        notify_admin=True,
                        commit=False,
                    )

        result_row = SchedulingResult(
            run_code=run_code,
            algorithm_name=algorithm_name,
            is_simulation=is_simulation,
            total_appointments=metrics["total_appointments"],
            scheduled_count=metrics["scheduled_count"],
            unscheduled_count=metrics["unscheduled_count"],
            emergency_total_count=metrics["emergency_total_count"],
            emergency_scheduled_count=metrics["emergency_scheduled_count"],
            avg_waiting_time_minutes=metrics["avg_waiting_time_minutes"],
            max_waiting_time_minutes=metrics["max_waiting_time_minutes"],
            workload_std_dev=metrics["workload_std_dev"],
            workload_distribution_json=json.dumps(metrics["workload_distribution"]),
            execution_time_ms=metrics["execution_time_ms"],
            conflicts_count=metrics["conflicts_count"],
            fitness_score=metrics["fitness_score"],
            generations_run=generations_run,
            population_size=population_size,
            fitness_history_json=json.dumps(fitness_history or []),
            parameters_json=json.dumps(parameters or {}),
            triggered_by_user_id=triggered_by_user_id,
        )
        db.session.add(result_row)

        if commit_appointments:
            notify_admins(
                title=f"{algorithm_name.title()} Scheduling Run Complete ({run_code})",
                message=(
                    f"Scheduled {metrics['scheduled_count']}/{metrics['total_appointments']} appointments "
                    f"(Fitness: {metrics['fitness_score']:.2f}, Avg Wait: {metrics['avg_waiting_time_minutes']:.1f} min)."
                ),
                category="schedule",
                commit=False,
            )

        db.session.commit()
        return result_row
    except Exception:
        db.session.rollback()
        raise
