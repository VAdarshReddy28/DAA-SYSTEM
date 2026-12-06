from datetime import date, time
import pytest

from app.extensions import db
from app.models import (
    Appointment,
    AppointmentHistory,
    Department,
    Doctor,
    DoctorAvailability,
    Notification,
    Patient,
    SchedulingResult,
    User,
)
from app.services.seed_service import seed_demo_data


def test_all_nine_models_seeded(app):
    assert User.query.filter_by(role="admin").count() >= 1
    assert Department.query.count() >= 6
    assert Doctor.query.count() >= 8
    assert Patient.query.count() >= 10
    assert DoctorAvailability.query.count() > 20
    assert Appointment.query.count() >= 20
    assert AppointmentHistory.query.count() >= 20
    assert Notification.query.count() >= 1
    assert SchedulingResult.query.count() >= 2


def test_seed_data_is_idempotent(app):
    before_users = User.query.count()
    before_appts = Appointment.query.count()
    before_depts = Department.query.count()

    seed_demo_data()

    assert User.query.count() == before_users
    assert Appointment.query.count() == before_appts
    assert Department.query.count() == before_depts


def test_password_hashing_and_priority_validation(app):
    user = User.query.filter_by(username="admin").first()
    assert user.check_password("AdminPassword123!")
    assert not user.check_password("wrong-password")

    prio, score, is_em = Appointment.compute_priority_score("normal", is_emergency=True)
    assert prio == "emergency"
    assert score == 100
    assert is_em is True

    with pytest.raises(ValueError):
        Appointment.compute_priority_score("invalid-tier")


def test_appointment_status_transitions(app):
    appt = Appointment.query.filter_by(status="completed").first()
    assert not appt.can_transition_to("pending")

    pending = Appointment.query.filter_by(status="pending").first()
    assert pending.can_transition_to("confirmed")
    assert pending.can_transition_to("cancelled")
