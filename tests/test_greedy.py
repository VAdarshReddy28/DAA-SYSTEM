from datetime import date, time, timedelta

from app.algorithms.fitness import check_hard_constraints
from app.algorithms.greedy import run_greedy_scheduler
from app.models import Appointment, Department, Doctor, Patient, SchedulingResult
from app.services.appointment_service import create_appointment


def test_greedy_scheduler_prioritizes_emergency_and_avoids_conflicts(app):
    output = run_greedy_scheduler(commit=True, include_unscheduled=True, horizon_days=7)
    ctx = output["context"]
    chrom = output["chromosome"]
    metrics = output["metrics"]

    is_valid, violations, details = check_hard_constraints(chrom, ctx)
    assert is_valid, f"Hard constraint violations: {details}"
    assert violations == 0
    assert metrics["conflicts_count"] == 0
    assert metrics["emergency_scheduled_count"] == metrics["emergency_total_count"]
    assert metrics["scheduled_count"] > 0

    # Verify all persisted confirmed appointments for any doctor have zero overlaps
    confirmed = Appointment.query.filter_by(status="confirmed").all()
    seen_slots = {}
    for appt in confirmed:
        assert appt.doctor_id is not None
        assert appt.doctor.department_id == appt.department_id
        key = (appt.doctor_id, appt.scheduled_date)
        for s_t, e_t in seen_slots.get(key, []):
            assert not (appt.scheduled_start_time < e_t and appt.scheduled_end_time > s_t)
        seen_slots.setdefault(key, []).append(
            (appt.scheduled_start_time, appt.scheduled_end_time)
        )

    assert SchedulingResult.query.filter_by(algorithm_name="greedy").count() >= 1


def test_greedy_tracks_unscheduled_when_no_availability(app):
    # Create a new department with zero doctors -> must be tracked as unscheduled
    from app.extensions import db

    empty_dept = Department(name="Radiology", code="RADI", is_active=True)
    db.session.add(empty_dept)
    db.session.commit()

    pat = Patient.query.first()
    appt = create_appointment(
        patient_id=pat.id,
        department_id=empty_dept.id,
        preferred_date=date.today() + timedelta(days=1),
        preferred_time=time(10, 0),
        consultation_reason="MRI scan review",
        priority="normal",
    )

    run_greedy_scheduler(commit=True, include_unscheduled=False, horizon_days=7)
    refreshed = db.session.get(Appointment, appt.id)
    assert refreshed.status == "unscheduled"
    assert "No active available doctors" in (refreshed.unscheduled_reason or "")
