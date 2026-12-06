from datetime import date, timedelta
from tests.conftest import login_as
from app.extensions import db
from app.models import Appointment, Department, Doctor, Patient, User


def test_role_based_access_control(client):
    # Unauthenticated redirect
    resp = client.get("/admin/dashboard")
    assert resp.status_code == 302
    assert "/auth/admin/login" in resp.location

    # Patient cannot access doctor or admin portals
    login_as(client, "patient", "rahul.sen", "PatientPassword123!")
    assert client.get("/patient/dashboard").status_code == 200
    assert client.get("/doctor/dashboard").status_code == 403
    assert client.get("/admin/dashboard").status_code == 403

    # Wrong portal login rejected
    client.get("/auth/logout")
    resp = client.post(
        "/auth/admin/login",
        data={"username": "rahul.sen", "password": "PatientPassword123!"},
    )
    assert resp.status_code == 403


def test_patient_registration_booking_reschedule_cancel_and_isolation(app, client):
    resp = client.post(
        "/auth/patient/register",
        data={
            "full_name": "Elena Gilbert",
            "username": "elena.test",
            "email": "elena.test@example.com",
            "phone": "+1-555-9911",
            "password": "TestPassword123!",
            "confirm_password": "TestPassword123!",
            "gender": "Female",
            "blood_group": "O+",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Elena Gilbert" in resp.data

    dept = Department.query.filter_by(code="CARD").first()
    target_day = (date.today() + timedelta(days=2)).isoformat()

    book_resp = client.post(
        "/patient/book",
        data={
            "department_id": dept.id,
            "preferred_date": target_day,
            "preferred_time": "10:00",
            "priority": "high",
            "consultation_reason": "Chest discomfort checkup",
        },
        follow_redirects=True,
    )
    assert book_resp.status_code == 200
    assert b"Appointment request" in book_resp.data

    my_user = User.query.filter_by(username="elena.test").first()
    my_appt = Appointment.query.filter_by(patient_id=my_user.patient_profile.id).first()
    assert my_appt is not None
    assert my_appt.status == "pending"

    # Cross-patient isolation: rahul.sen cannot cancel elena's appointment
    client.get("/auth/logout")
    login_as(client, "patient", "rahul.sen", "PatientPassword123!")
    assert client.post(f"/patient/appointments/{my_appt.id}/cancel").status_code == 403

    # Owner can reschedule then cancel
    client.get("/auth/logout")
    login_as(client, "patient", "elena.test", "TestPassword123!")
    resched = client.post(
        f"/patient/appointments/{my_appt.id}/reschedule",
        data={"preferred_date": target_day, "preferred_time": "11:00", "remarks": "Prefer later"},
        follow_redirects=True,
    )
    assert resched.status_code == 200
    assert db.session.get(Appointment, my_appt.id).status == "reschedule_requested"

    cancel_resp = client.post(
        f"/patient/appointments/{my_appt.id}/cancel",
        follow_redirects=True,
    )
    assert cancel_resp.status_code == 200
    assert db.session.get(Appointment, my_appt.id).status == "cancelled"


def test_doctor_portal_schedule_availability_and_isolation(app, client):
    login_as(client, "doctor", "dr.sharma", "DoctorPassword123!")
    assert client.get("/doctor/dashboard").status_code == 200
    assert client.get("/doctor/schedule").status_code == 200
    assert client.get("/doctor/availability").status_code == 200

    # Add Sunday shift for Dr. Sharma
    add_av = client.post(
        "/doctor/availability",
        data={
            "action": "add_slot",
            "day_of_week": 6,
            "start_time": "10:00",
            "end_time": "12:00",
            "slot_duration_minutes": 30,
        },
        follow_redirects=True,
    )
    assert add_av.status_code == 200
    assert b"Sunday" in add_av.data

    # Dr. Sharma cannot complete Dr. Kapoor's appointment
    dr_kapoor = Doctor.query.filter_by(doctor_code="DOC-103").first()
    kapoor_appt = Appointment.query.filter_by(doctor_id=dr_kapoor.id, status="confirmed").first()
    assert (
        client.post(
            f"/doctor/appointments/{kapoor_appt.id}/status",
            data={"status": "completed"},
        ).status_code
        == 403
    )

    # Dr. Sharma can complete his own confirmed appointment
    dr_sharma = Doctor.query.filter_by(doctor_code="DOC-101").first()
    sharma_appt = Appointment.query.filter_by(doctor_id=dr_sharma.id, status="confirmed").first()
    ok = client.post(
        f"/doctor/appointments/{sharma_appt.id}/status",
        data={"status": "completed", "notes": "Vitals stable."},
        follow_redirects=True,
    )
    assert ok.status_code == 200
    assert db.session.get(Appointment, sharma_appt.id).status == "completed"


def test_admin_conflict_prevention_and_management(app, client):
    login_as(client, "admin", "admin", "AdminPassword123!")
    dr_sharma = Doctor.query.filter_by(doctor_code="DOC-101").first()
    existing_conf = Appointment.query.filter_by(
        doctor_id=dr_sharma.id, status="confirmed"
    ).first()
    pending_card = Appointment.query.filter_by(
        department_id=dr_sharma.department_id, status="pending"
    ).first()

    # Attempt manual double-booking onto exact occupied slot -> rejected cleanly
    resp = client.post(
        f"/admin/appointments/{pending_card.id}/assign",
        data={
            "doctor_id": dr_sharma.id,
            "scheduled_date": existing_conf.scheduled_date.isoformat(),
            "scheduled_start_time": existing_conf.scheduled_start_time.strftime("%H:%M"),
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Double booking prevented" in resp.data
    assert db.session.get(Appointment, pending_card.id).status == "pending"

    # CSV export works
    csv_resp = client.get("/admin/reports/export.csv")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.content_type
    assert b"APT-SEED-001" in csv_resp.data
