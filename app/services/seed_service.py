import os
from datetime import date, time, timedelta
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
from app.services.appointment_service import compute_end_time, compute_waiting_minutes


def _get_or_create_user(
    username: str,
    email: str,
    password: str,
    role: str,
    full_name: str,
    phone: str,
) -> tuple[User, bool]:
    user = User.query.filter(
        (User.username == username) | (User.email == email)
    ).first()
    if user:
        return user, False
    user = User(
        username=username,
        email=email,
        role=role,
        full_name=full_name,
        phone=phone,
        is_active=True,
    )
    user.set_password(password)
    db.session.add(user)
    db.session.flush()
    return user, True


def seed_demo_data() -> dict:
    """Idempotently populate synthetic departments, users, doctors, availability, and appointments."""
    demo_admin_pw = os.environ.get("DEMO_ADMIN_PASSWORD", "AdminPassword123!")
    demo_doctor_pw = os.environ.get("DEMO_DOCTOR_PASSWORD", "DoctorPassword123!")
    demo_patient_pw = os.environ.get("DEMO_PATIENT_PASSWORD", "PatientPassword123!")

    created_counts = {
        "departments": 0,
        "admins": 0,
        "doctors": 0,
        "patients": 0,
        "availabilities": 0,
        "appointments": 0,
    }

    # 1. Administrator
    admin_user, created = _get_or_create_user(
        username="admin",
        email="admin@medoptima.org",
        password=demo_admin_pw,
        role="admin",
        full_name="Dr. Elena Rostova (Chief Medical Admin)",
        phone="+1-555-0100",
    )
    if created:
        created_counts["admins"] += 1

    # 2. Departments
    departments_spec = [
        {
            "code": "CARD",
            "name": "Cardiology",
            "description": "Heart care, interventional cardiology, ECG diagnostics, and hypertension clinics.",
            "floor_location": "Floor 2 - Wing A",
            "head_doctor_name": "Dr. Aarav Sharma",
        },
        {
            "code": "NEUR",
            "name": "Neurology",
            "description": "Brain, spine, stroke rehabilitation, and neurological disorder consultations.",
            "floor_location": "Floor 3 - Wing B",
            "head_doctor_name": "Dr. Vikram Kapoor",
        },
        {
            "code": "ORTH",
            "name": "Orthopedics",
            "description": "Joint replacement, sports injury care, fracture clinic, and spine orthopedics.",
            "floor_location": "Floor 2 - Wing C",
            "head_doctor_name": "Dr. Ananya Iyer",
        },
        {
            "code": "PEDI",
            "name": "Pediatrics",
            "description": "Comprehensive infant, child, and adolescent preventive and acute medical care.",
            "floor_location": "Floor 1 - Wing A",
            "head_doctor_name": "Dr. Rohan Nair",
        },
        {
            "code": "EMER",
            "name": "Emergency Medicine",
            "description": "24/7 triage, acute trauma stabilization, and high-priority urgent care.",
            "floor_location": "Ground Floor - Trauma Wing",
            "head_doctor_name": "Dr. Sneha Verma",
        },
        {
            "code": "GENM",
            "name": "General Medicine",
            "description": "Primary care, internal medicine, chronic disease management, and health screenings.",
            "floor_location": "Floor 1 - Wing B",
            "head_doctor_name": "Dr. Kabir Patel",
        },
    ]

    dept_map: dict[str, Department] = {}
    for spec in departments_spec:
        dept = Department.query.filter_by(code=spec["code"]).first()
        if not dept:
            dept = Department(**spec, is_active=True)
            db.session.add(dept)
            db.session.flush()
            created_counts["departments"] += 1
        dept_map[spec["code"]] = dept

    # 3. Doctors
    doctors_spec = [
        {
            "username": "dr.sharma",
            "email": "sharma@medoptima.org",
            "full_name": "Dr. Aarav Sharma",
            "phone": "+1-555-0201",
            "dept": "CARD",
            "doctor_code": "DOC-101",
            "specialization": "Interventional Cardiology",
            "license_number": "MED-CARD-8801",
            "qualification": "MD, DM (Cardiology)",
            "experience_years": 14,
            "duration": 30,
            "max_daily": 12,
            "bio": "Senior cardiologist specializing in preventive heart care and echocardiography.",
        },
        {
            "username": "dr.mehta",
            "email": "mehta@medoptima.org",
            "full_name": "Dr. Priya Mehta",
            "phone": "+1-555-0202",
            "dept": "CARD",
            "doctor_code": "DOC-102",
            "specialization": "Non-Invasive Cardiology",
            "license_number": "MED-CARD-8802",
            "qualification": "MD, FACC",
            "experience_years": 9,
            "duration": 30,
            "max_daily": 12,
            "bio": "Focuses on arrhythmia management, heart failure clinics, and stress testing.",
        },
        {
            "username": "dr.kapoor",
            "email": "kapoor@medoptima.org",
            "full_name": "Dr. Vikram Kapoor",
            "phone": "+1-555-0203",
            "dept": "NEUR",
            "doctor_code": "DOC-103",
            "specialization": "Clinical Neurology",
            "license_number": "MED-NEUR-8803",
            "qualification": "MD, DM (Neurology)",
            "experience_years": 16,
            "duration": 30,
            "max_daily": 10,
            "bio": "Specialist in migraine, epilepsy, and cerebrovascular disorders.",
        },
        {
            "username": "dr.iyer",
            "email": "iyer@medoptima.org",
            "full_name": "Dr. Ananya Iyer",
            "phone": "+1-555-0204",
            "dept": "ORTH",
            "doctor_code": "DOC-104",
            "specialization": "Sports & Joint Orthopedics",
            "license_number": "MED-ORTH-8804",
            "qualification": "MS (Orthopedics)",
            "experience_years": 11,
            "duration": 30,
            "max_daily": 12,
            "bio": "Expert in minimally invasive arthroscopy and musculoskeletal rehabilitation.",
        },
        {
            "username": "dr.nair",
            "email": "nair@medoptima.org",
            "full_name": "Dr. Rohan Nair",
            "phone": "+1-555-0205",
            "dept": "PEDI",
            "doctor_code": "DOC-105",
            "specialization": "Pediatric Care",
            "license_number": "MED-PEDI-8805",
            "qualification": "MD (Pediatrics)",
            "experience_years": 8,
            "duration": 30,
            "max_daily": 14,
            "bio": "Dedicated to childhood immunization, developmental checks, and acute care.",
        },
        {
            "username": "dr.verma",
            "email": "verma@medoptima.org",
            "full_name": "Dr. Sneha Verma",
            "phone": "+1-555-0206",
            "dept": "EMER",
            "doctor_code": "DOC-106",
            "specialization": "Emergency & Trauma Care",
            "license_number": "MED-EMER-8806",
            "qualification": "MD (Emergency Medicine)",
            "experience_years": 12,
            "duration": 30,
            "max_daily": 16,
            "bio": "Leads rapid triage protocols and acute stabilization teams.",
        },
        {
            "username": "dr.patel",
            "email": "patel@medoptima.org",
            "full_name": "Dr. Kabir Patel",
            "phone": "+1-555-0207",
            "dept": "GENM",
            "doctor_code": "DOC-107",
            "specialization": "Internal Medicine",
            "license_number": "MED-GENM-8807",
            "qualification": "MD (General Medicine)",
            "experience_years": 10,
            "duration": 30,
            "max_daily": 14,
            "bio": "Specializes in metabolic disorders, diabetes care, and preventive medicine.",
        },
        {
            "username": "dr.desai",
            "email": "desai@medoptima.org",
            "full_name": "Dr. Meera Desai",
            "phone": "+1-555-0208",
            "dept": "GENM",
            "doctor_code": "DOC-108",
            "specialization": "Family & Primary Care",
            "license_number": "MED-GENM-8808",
            "qualification": "MBBS, DNB (Family Medicine)",
            "experience_years": 7,
            "duration": 30,
            "max_daily": 14,
            "bio": "Provides holistic primary consultations and longitudinal chronic care.",
        },
    ]

    doctor_map: dict[str, Doctor] = {}
    for spec in doctors_spec:
        user, u_created = _get_or_create_user(
            username=spec["username"],
            email=spec["email"],
            password=demo_doctor_pw,
            role="doctor",
            full_name=spec["full_name"],
            phone=spec["phone"],
        )
        doc = Doctor.query.filter_by(doctor_code=spec["doctor_code"]).first()
        if not doc:
            doc = Doctor(
                user_id=user.id,
                department_id=dept_map[spec["dept"]].id,
                doctor_code=spec["doctor_code"],
                specialization=spec["specialization"],
                license_number=spec["license_number"],
                qualification=spec["qualification"],
                experience_years=spec["experience_years"],
                consultation_duration_minutes=spec["duration"],
                max_daily_appointments=spec["max_daily"],
                bio=spec["bio"],
                is_available=True,
            )
            db.session.add(doc)
            db.session.flush()
            created_counts["doctors"] += 1
        doctor_map[spec["username"]] = doc

        # Availability: Monday (0) to Friday (4) morning & afternoon; Saturday (5) morning
        # Note: On Sunday (6), only Emergency doctor dr.verma works morning shift.
        blocks = []
        for dow in range(0, 5):
            blocks.append((dow, time(9, 0), time(12, 30)))
            blocks.append((dow, time(14, 0), time(17, 0)))
        blocks.append((5, time(9, 0), time(13, 0)))
        if spec["dept"] == "EMER":
            blocks.append((6, time(9, 0), time(13, 0)))

        for dow, s_t, e_t in blocks:
            existing_av = DoctorAvailability.query.filter_by(
                doctor_id=doc.id, day_of_week=dow, start_time=s_t
            ).first()
            if not existing_av:
                db.session.add(
                    DoctorAvailability(
                        doctor_id=doc.id,
                        day_of_week=dow,
                        start_time=s_t,
                        end_time=e_t,
                        slot_duration_minutes=spec["duration"],
                        is_active=True,
                    )
                )
                created_counts["availabilities"] += 1

    # 4. Patients (Synthetic demo records)
    patients_spec = [
        ("rahul.sen", "rahul.sen@example.com", "Rahul Sen", "+1-555-0301", "PAT-2001", date(1988, 4, 14), "Male", "O+", "14 Oakridge Lane"),
        ("maya.lin", "maya.lin@example.com", "Maya Lin", "+1-555-0302", "PAT-2002", date(1993, 8, 22), "Female", "A+", "228 Riverview Ave"),
        ("arjun.rao", "arjun.rao@example.com", "Arjun Rao", "+1-555-0303", "PAT-2003", date(1975, 11, 5), "Male", "B+", "71 Maple Terrace"),
        ("clara.bennett", "clara.bennett@example.com", "Clara Bennett", "+1-555-0304", "PAT-2004", date(1999, 2, 19), "Female", "AB+", "902 Cedar Blvd"),
        ("david.okafor", "david.okafor@example.com", "David Okafor", "+1-555-0305", "PAT-2005", date(1967, 6, 30), "Male", "O-", "45 Summit Drive"),
        ("zara.khan", "zara.khan@example.com", "Zara Khan", "+1-555-0306", "PAT-2006", date(1991, 9, 12), "Female", "A-", "318 Willow Ct"),
        ("lucas.moretti", "lucas.moretti@example.com", "Lucas Moretti", "+1-555-0307", "PAT-2007", date(1983, 1, 25), "Male", "B-", "509 Pine Street"),
        ("nina.chatterjee", "nina.chatterjee@example.com", "Nina Chatterjee", "+1-555-0308", "PAT-2008", date(2016, 5, 8), "Female", "O+", "112 Birchwood Rd"),
        ("omar.farooq", "omar.farooq@example.com", "Omar Farooq", "+1-555-0309", "PAT-2009", date(1979, 12, 3), "Male", "A+", "640 Highland Way"),
        ("hannah.kim", "hannah.kim@example.com", "Hannah Kim", "+1-555-0310", "PAT-2010", date(1995, 7, 17), "Female", "AB-", "83 Harbor View"),
    ]

    patient_map: dict[str, Patient] = {}
    for uname, email, fname, phone, pcode, dob, gender, bg, addr in patients_spec:
        user, _ = _get_or_create_user(
            username=uname,
            email=email,
            password=demo_patient_pw,
            role="patient",
            full_name=fname,
            phone=phone,
        )
        pat = Patient.query.filter_by(patient_code=pcode).first()
        if not pat:
            pat = Patient(
                user_id=user.id,
                patient_code=pcode,
                date_of_birth=dob,
                gender=gender,
                blood_group=bg,
                address=addr,
                emergency_contact="+1-555-0999",
                medical_notes="Synthetic demo profile for academic demonstration.",
            )
            db.session.add(pat)
            db.session.flush()
            created_counts["patients"] += 1
        patient_map[uname] = pat

    # 5. Appointments
    today = date.today()

    def next_weekday(offset_days: int) -> date:
        d = today + timedelta(days=offset_days)
        while d.weekday() == 6:  # avoid Sunday unless explicitly testing unscheduled
            d += timedelta(days=1)
        return d

    def next_sunday() -> date:
        d = today
        while d.weekday() != 6:
            d += timedelta(days=1)
        return d

    d0 = next_weekday(0)
    d1 = next_weekday(1)
    d2 = next_weekday(2)
    d3 = next_weekday(3)
    prev1 = today - timedelta(days=1)
    prev2 = today - timedelta(days=2)
    sun = next_sunday()

    appointments_spec = [
        # --- CONFIRMED (existing committed schedule blocks) ---
        ("APT-SEED-001", "rahul.sen", "CARD", "dr.sharma", d0, time(9, 0), d0, time(9, 0), "normal", False, "confirmed", "Routine blood pressure & ECG follow-up", "manual"),
        ("APT-SEED-002", "maya.lin", "CARD", "dr.sharma", d0, time(9, 30), d0, time(9, 30), "high", False, "confirmed", "Recurring palpitations during exercise", "manual"),
        ("APT-SEED-003", "arjun.rao", "NEUR", "dr.kapoor", d0, time(10, 0), d0, time(10, 0), "normal", False, "confirmed", "Chronic migraine evaluation", "manual"),
        ("APT-SEED-004", "clara.bennett", "ORTH", "dr.iyer", d1, time(9, 0), d1, time(9, 0), "normal", False, "confirmed", "Knee ligament physiotherapy review", "manual"),
        ("APT-SEED-005", "nina.chatterjee", "PEDI", "dr.nair", d0, time(10, 30), d0, time(10, 30), "normal", False, "confirmed", "Annual pediatric wellness & immunization", "manual"),
        ("APT-SEED-006", "omar.farooq", "GENM", "dr.patel", d1, time(10, 0), d1, time(10, 0), "normal", False, "confirmed", "Quarterly HbA1c and diabetes management", "manual"),

        # --- PENDING (queued for Greedy & Genetic optimization, including overlaps & emergencies!) ---
        ("APT-SEED-101", "david.okafor", "CARD", None, d0, time(9, 0), None, None, "emergency", True, "pending", "Acute chest tightness and elevated blood pressure", None),
        ("APT-SEED-102", "zara.khan", "EMER", "dr.verma", d0, time(9, 0), None, None, "emergency", True, "pending", "Severe allergic reaction with breathing discomfort", None),
        ("APT-SEED-103", "lucas.moretti", "CARD", "dr.sharma", d0, time(9, 0), None, None, "urgent", False, "pending", "Post-stent cardiology check and medication review", None),
        ("APT-SEED-104", "hannah.kim", "CARD", None, d0, time(9, 30), None, None, "high", False, "pending", "Dizziness and irregular pulse episodes", None),
        ("APT-SEED-105", "rahul.sen", "CARD", None, d0, time(10, 0), None, None, "normal", False, "pending", "Cholesterol panel discussion", None),
        ("APT-SEED-106", "maya.lin", "NEUR", "dr.kapoor", d0, time(10, 0), None, None, "urgent", False, "pending", "Sudden visual aura and severe headache", None),
        ("APT-SEED-107", "arjun.rao", "ORTH", "dr.iyer", d1, time(9, 0), None, None, "high", False, "pending", "Acute lower back stiffness after lifting", None),
        ("APT-SEED-108", "clara.bennett", "GENM", None, d0, time(11, 0), None, None, "normal", False, "pending", "Persistent seasonal fever and fatigue", None),
        ("APT-SEED-109", "david.okafor", "GENM", "dr.patel", d1, time(10, 0), None, None, "normal", False, "pending", "Annual executive health checkup", None),
        ("APT-SEED-110", "zara.khan", "GENM", None, d1, time(10, 0), None, None, "low", False, "pending", "Routine vitamin deficiency follow-up", None),
        ("APT-SEED-111", "lucas.moretti", "PEDI", "dr.nair", d2, time(14, 0), None, None, "normal", False, "pending", "Childhood allergy consultation (family dependent)", None),
        ("APT-SEED-112", "hannah.kim", "NEUR", None, d2, time(11, 0), None, None, "high", False, "pending", "Carpal tunnel numbness assessment", None),
        ("APT-SEED-113", "omar.farooq", "CARD", None, d1, time(14, 0), None, None, "normal", False, "pending", "Pre-travel cardiac clearance", None),
        ("APT-SEED-114", "nina.chatterjee", "GENM", None, d2, time(9, 30), None, None, "low", False, "pending", "General wellness certificate", None),

        # --- COMPLETED ---
        ("APT-SEED-201", "rahul.sen", "GENM", "dr.patel", prev2, time(9, 30), prev2, time(9, 30), "normal", False, "completed", "General physical examination", "greedy"),
        ("APT-SEED-202", "maya.lin", "ORTH", "dr.iyer", prev2, time(11, 0), prev2, time(11, 0), "normal", False, "completed", "Wrist sprain assessment", "genetic"),
        ("APT-SEED-203", "david.okafor", "CARD", "dr.mehta", prev1, time(10, 0), prev1, time(10, 0), "high", False, "completed", "Hypertension medication titration", "genetic"),
        ("APT-SEED-204", "zara.khan", "EMER", "dr.verma", prev1, time(14, 0), prev1, time(14, 0), "emergency", True, "completed", "High fever and dehydration stabilization", "greedy"),
        ("APT-SEED-205", "lucas.moretti", "NEUR", "dr.kapoor", prev1, time(15, 0), prev1, time(15, 0), "normal", False, "completed", "Sleep pattern and tension headache check", "genetic"),

        # --- CANCELLED ---
        ("APT-SEED-301", "clara.bennett", "CARD", "dr.mehta", d2, time(10, 30), None, None, "low", False, "cancelled", "Elective lipid screening (cancelled by patient)", None),
        ("APT-SEED-302", "omar.farooq", "ORTH", "dr.iyer", d3, time(11, 0), None, None, "normal", False, "cancelled", "Mild shoulder ache (rescheduled externally)", None),

        # --- UNSCHEDULED (realistic examples) ---
        ("APT-SEED-401", "hannah.kim", "ORTH", "dr.iyer", sun, time(10, 0), None, None, "normal", False, "unscheduled", "Sunday orthopedic consultation request", "greedy"),
        ("APT-SEED-402", "arjun.rao", "CARD", "dr.sharma", sun, time(16, 0), None, None, "low", False, "unscheduled", "Weekend cardiac consultation outside shift hours", "greedy"),
    ]

    for (
        ref,
        p_uname,
        dept_code,
        d_uname,
        pref_d,
        pref_t,
        sched_d,
        sched_t,
        prio,
        emerg,
        status,
        reason,
        algo_used,
    ) in appointments_spec:
        existing = Appointment.query.filter_by(reference_code=ref).first()
        if existing:
            continue

        pat = patient_map[p_uname]
        dept = dept_map[dept_code]
        doc = doctor_map[d_uname] if d_uname else None
        norm_prio, prio_score, is_emerg = Appointment.compute_priority_score(prio, emerg)
        dur = doc.consultation_duration_minutes if doc else 30
        sched_end = compute_end_time(sched_t, dur) if sched_t else None
        wait_mins = (
            compute_waiting_minutes(pref_d, pref_t, sched_d, sched_t)
            if sched_d and sched_t
            else None
        )
        unsched_reason = (
            "No available doctor shift on Sunday for the requested department."
            if status == "unscheduled"
            else None
        )

        appt = Appointment(
            reference_code=ref,
            patient_id=pat.id,
            doctor_id=doc.id if doc else None,
            department_id=dept.id,
            preferred_date=pref_d,
            preferred_time=pref_t,
            scheduled_date=sched_d,
            scheduled_start_time=sched_t,
            scheduled_end_time=sched_end,
            duration_minutes=dur,
            priority=norm_prio,
            priority_score=prio_score,
            is_emergency=is_emerg,
            status=status,
            consultation_reason=reason,
            scheduling_algorithm_used=algo_used,
            unscheduled_reason=unsched_reason,
            waiting_time_minutes=wait_mins,
        )
        db.session.add(appt)
        db.session.flush()

        db.session.add(
            AppointmentHistory(
                appointment_id=appt.id,
                changed_by_user_id=admin_user.id,
                previous_status=None,
                new_status=status,
                action="SEEDED",
                remarks=f"Seeded demonstration record ({status}).",
            )
        )
        created_counts["appointments"] += 1

    # Seed initial notifications if none exist
    if Notification.query.count() == 0:
        db.session.add(
            Notification(
                user_id=admin_user.id,
                title="Pending Emergency Cases Require Optimization",
                message="2 emergency and 12 pending appointments are queued. Run Greedy or Genetic Algorithm in the Scheduling Console.",
                category="emergency",
            )
        )
        db.session.add(
            Notification(
                user_id=doctor_map["dr.verma"].user_id,
                title="Emergency Triage Queue Active",
                message="Emergency Medicine has pending high-priority triage requests awaiting assignment.",
                category="emergency",
            )
        )
        db.session.add(
            Notification(
                user_id=patient_map["rahul.sen"].user_id,
                title="Appointment Confirmed (APT-SEED-001)",
                message="Your Cardiology appointment with Dr. Aarav Sharma is confirmed.",
                category="appointment",
            )
        )

    db.session.commit()

    # Seed an initial simulation comparison run if none exist so Analytics has live baseline data
    if SchedulingResult.query.count() == 0:
        from app.algorithms.comparison import compare_algorithms

        compare_algorithms(
            triggered_by_user_id=admin_user.id,
            commit_winner=False,
            save_results=True,
            generations=35,
            population_size=24,
        )

    return created_counts
