import csv
import io
import json
import secrets
import uuid
from datetime import date, datetime, time
from flask import (
    Blueprint,
    Response,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)

from app.algorithms.comparison import compare_algorithms
from app.algorithms.genetic import run_genetic_scheduler
from app.algorithms.greedy import run_greedy_scheduler
from app.auth.decorators import role_required
from app.extensions import db
from app.models import (
    Appointment,
    Department,
    Doctor,
    DoctorAvailability,
    Notification,
    Patient,
    SchedulingResult,
    User,
)
from app.services.appointment_service import (
    create_appointment,
    transition_appointment_status,
)
from app.services.notification_service import (
    create_notification,
    mark_all_as_read,
    mark_as_read,
)

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/dashboard")
@role_required("admin")
def dashboard():
    today = date.today()

    total_patients = Patient.query.count()
    total_doctors = Doctor.query.count()
    total_appointments = Appointment.query.count()
    todays_appointments = Appointment.query.filter(
        (Appointment.scheduled_date == today)
        | ((Appointment.scheduled_date.is_(None)) & (Appointment.preferred_date == today))
    ).count()
    confirmed_appointments = Appointment.query.filter_by(status="confirmed").count()
    pending_appointments = Appointment.query.filter(
        Appointment.status.in_(["pending", "reschedule_requested"])
    ).count()
    emergency_cases = Appointment.query.filter(
        Appointment.is_emergency.is_(True),
        Appointment.status.in_(["pending", "confirmed", "reschedule_requested"]),
    ).count()
    unscheduled_count = Appointment.query.filter_by(status="unscheduled").count()
    completed_count = Appointment.query.filter_by(status="completed").count()
    cancelled_count = Appointment.query.filter_by(status="cancelled").count()

    kpis = {
        "total_patients": total_patients,
        "total_doctors": total_doctors,
        "total_appointments": total_appointments,
        "todays_appointments": todays_appointments,
        "confirmed_appointments": confirmed_appointments,
        "pending_appointments": pending_appointments,
        "emergency_cases": emergency_cases,
        "unscheduled_count": unscheduled_count,
        "completed_count": completed_count,
        "cancelled_count": cancelled_count,
    }

    recent_appointments = (
        Appointment.query.order_by(Appointment.created_at.desc()).limit(8).all()
    )
    emergency_queue = (
        Appointment.query.filter(
            Appointment.is_emergency.is_(True),
            Appointment.status.in_(["pending", "unscheduled", "reschedule_requested"]),
        )
        .order_by(Appointment.created_at.asc())
        .all()
    )
    recent_runs = (
        SchedulingResult.query.order_by(SchedulingResult.created_at.desc()).limit(5).all()
    )

    dept_stats = []
    for dept in Department.query.order_by(Department.name.asc()).all():
        dept_stats.append(
            {
                "name": dept.name,
                "count": Appointment.query.filter_by(department_id=dept.id).count(),
            }
        )

    status_chart = {
        "labels": ["Confirmed", "Pending", "Completed", "Unscheduled", "Cancelled"],
        "values": [
            confirmed_appointments,
            pending_appointments,
            completed_count,
            unscheduled_count,
            cancelled_count,
        ],
    }

    return render_template(
        "admin/dashboard.html",
        kpis=kpis,
        recent_appointments=recent_appointments,
        emergency_queue=emergency_queue,
        recent_runs=recent_runs,
        dept_stats=dept_stats,
        status_chart=status_chart,
    )


@admin_bp.route("/patients", methods=["GET", "POST"])
@role_required("admin")
def patients():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "toggle_active":
            user_id = request.form.get("user_id", type=int)
            user = db.session.get(User, user_id)
            if user and user.role == "patient":
                user.is_active = not user.is_active
                db.session.commit()
                flash(
                    f"Patient {user.full_name} {'activated' if user.is_active else 'deactivated'}.",
                    "info",
                )
        elif action == "create_patient":
            full_name = (request.form.get("full_name") or "").strip()
            username = (request.form.get("username") or "").strip().lower()
            email = (request.form.get("email") or "").strip().lower()
            phone = (request.form.get("phone") or "").strip()
            gender = (request.form.get("gender") or "").strip()
            blood_group = (request.form.get("blood_group") or "").strip()
            raw_password = (request.form.get("password") or "").strip()
            generated_pw = False
            if not raw_password:
                raw_password = secrets.token_urlsafe(10)
                generated_pw = True

            try:
                if len(full_name) < 2 or len(username) < 3 or "@" not in email:
                    raise ValueError("Valid full name, username, and email are required.")
                if User.query.filter((User.username == username) | (User.email == email)).first():
                    raise ValueError("Username or email already exists.")
                user = User(
                    username=username,
                    email=email,
                    role="patient",
                    full_name=full_name,
                    phone=phone or None,
                    is_active=True,
                )
                user.set_password(raw_password)
                db.session.add(user)
                db.session.flush()
                db.session.add(
                    Patient(
                        user_id=user.id,
                        patient_code=f"PAT-{uuid.uuid4().hex[:6].upper()}",
                        gender=gender or None,
                        blood_group=blood_group or None,
                    )
                )
                db.session.commit()
                msg = f"Patient {full_name} added successfully."
                if generated_pw:
                    msg += f" Temporary password: {raw_password}"
                flash(msg, "success")
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "danger")
        return redirect(url_for("admin.patients"))

    q = (request.args.get("q") or "").strip().lower()
    all_patients = Patient.query.join(User).order_by(Patient.created_at.desc()).all()
    if q:
        all_patients = [
            p
            for p in all_patients
            if q in p.full_name.lower()
            or q in p.patient_code.lower()
            or q in p.user.email.lower()
        ]
    return render_template("admin/patients.html", patients=all_patients, search_query=q)


@admin_bp.route("/doctors", methods=["GET", "POST"])
@role_required("admin")
def doctors():
    departments = Department.query.filter_by(is_active=True).order_by(Department.name.asc()).all()

    if request.method == "POST":
        action = request.form.get("action")
        if action == "toggle_availability":
            doc_id = request.form.get("doctor_id", type=int)
            doc = db.session.get(Doctor, doc_id)
            if doc:
                doc.is_available = not doc.is_available
                db.session.commit()
                flash(f"Dr. {doc.full_name} availability updated.", "info")
        elif action == "create_doctor":
            full_name = (request.form.get("full_name") or "").strip()
            username = (request.form.get("username") or "").strip().lower()
            email = (request.form.get("email") or "").strip().lower()
            phone = (request.form.get("phone") or "").strip()
            dept_id = request.form.get("department_id", type=int)
            specialization = (request.form.get("specialization") or "").strip()
            license_no = (request.form.get("license_number") or "").strip().upper()
            qualification = (request.form.get("qualification") or "").strip()
            experience = request.form.get("experience_years", type=int) or 5
            duration = request.form.get("consultation_duration_minutes", type=int) or 30
            max_daily = request.form.get("max_daily_appointments", type=int) or 12
            raw_password = (request.form.get("password") or "").strip()
            generated_pw = False
            if not raw_password:
                raw_password = secrets.token_urlsafe(10)
                generated_pw = True

            try:
                if not dept_id or len(full_name) < 2 or len(username) < 3 or not license_no:
                    raise ValueError("Please fill all required doctor fields.")
                if User.query.filter((User.username == username) | (User.email == email)).first():
                    raise ValueError("Username or email already exists.")
                if Doctor.query.filter_by(license_number=license_no).first():
                    raise ValueError("License number is already registered.")

                user = User(
                    username=username,
                    email=email,
                    role="doctor",
                    full_name=full_name,
                    phone=phone or None,
                    is_active=True,
                )
                user.set_password(raw_password)
                db.session.add(user)
                db.session.flush()

                doc = Doctor(
                    user_id=user.id,
                    department_id=dept_id,
                    doctor_code=f"DOC-{uuid.uuid4().hex[:5].upper()}",
                    specialization=specialization or "General Practice",
                    license_number=license_no,
                    qualification=qualification or "MD",
                    experience_years=experience,
                    consultation_duration_minutes=duration,
                    max_daily_appointments=max_daily,
                    is_available=True,
                )
                db.session.add(doc)
                db.session.flush()

                # Add default Mon-Fri schedule
                for dow in range(0, 5):
                    db.session.add(
                        DoctorAvailability(
                            doctor_id=doc.id,
                            day_of_week=dow,
                            start_time=time(9, 0),
                            end_time=time(17, 0),
                            slot_duration_minutes=duration,
                            is_active=True,
                        )
                    )
                db.session.commit()
                msg = f"Doctor {full_name} added with default Mon–Fri shift."
                if generated_pw:
                    msg += f" Temporary password: {raw_password}"
                flash(msg, "success")
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "danger")
        return redirect(url_for("admin.doctors"))

    all_doctors = Doctor.query.join(Department).order_by(Department.name.asc()).all()
    doctor_loads = {
        d.id: Appointment.query.filter_by(doctor_id=d.id, status="confirmed").count()
        for d in all_doctors
    }
    return render_template(
        "admin/doctors.html",
        doctors=all_doctors,
        departments=departments,
        doctor_loads=doctor_loads,
    )


@admin_bp.route("/departments", methods=["GET", "POST"])
@role_required("admin")
def departments():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "toggle_active":
            dept_id = request.form.get("department_id", type=int)
            dept = db.session.get(Department, dept_id)
            if dept:
                dept.is_active = not dept.is_active
                db.session.commit()
                flash(f"Department {dept.name} status updated.", "info")
        elif action == "create_department":
            name = (request.form.get("name") or "").strip()
            code = (request.form.get("code") or "").strip().upper()
            floor = (request.form.get("floor_location") or "").strip()
            head = (request.form.get("head_doctor_name") or "").strip()
            desc = (request.form.get("description") or "").strip()

            try:
                if len(name) < 2 or len(code) < 2:
                    raise ValueError("Department name and code are required.")
                if Department.query.filter((Department.name == name) | (Department.code == code)).first():
                    raise ValueError("Department name or code already exists.")
                db.session.add(
                    Department(
                        name=name,
                        code=code,
                        floor_location=floor or None,
                        head_doctor_name=head or None,
                        description=desc or None,
                        is_active=True,
                    )
                )
                db.session.commit()
                flash(f"Department {name} created.", "success")
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "danger")
        return redirect(url_for("admin.departments"))

    all_depts = Department.query.order_by(Department.name.asc()).all()
    dept_counts = {
        d.id: {
            "doctors": Doctor.query.filter_by(department_id=d.id).count(),
            "appointments": Appointment.query.filter_by(department_id=d.id).count(),
            "pending": Appointment.query.filter_by(department_id=d.id, status="pending").count(),
        }
        for d in all_depts
    }
    return render_template("admin/departments.html", departments=all_depts, dept_counts=dept_counts)


@admin_bp.route("/appointments", methods=["GET", "POST"])
@role_required("admin")
def appointments():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "create_emergency":
            patient_id = request.form.get("patient_id", type=int)
            dept_id = request.form.get("department_id", type=int)
            doctor_id = request.form.get("doctor_id", type=int) or None
            reason = (request.form.get("consultation_reason") or "").strip()
            try:
                now_t = datetime.now().time().replace(second=0, microsecond=0)
                appt = create_appointment(
                    patient_id=patient_id,
                    department_id=dept_id,
                    doctor_id=doctor_id,
                    preferred_date=date.today(),
                    preferred_time=now_t,
                    consultation_reason=reason,
                    priority="emergency",
                    is_emergency=True,
                    created_by_user_id=g.current_user.id,
                )
                flash(f"Emergency case {appt.reference_code} logged and alerted.", "warning")
            except ValueError as exc:
                flash(str(exc), "danger")
            return redirect(url_for("admin.appointments"))

    status_filter = (request.args.get("status") or "all").strip().lower()
    dept_filter = request.args.get("department_id", type=int)
    emergency_only = request.args.get("emergency") == "1"

    query = Appointment.query
    if status_filter != "all":
        query = query.filter_by(status=status_filter)
    if dept_filter:
        query = query.filter_by(department_id=dept_filter)
    if emergency_only:
        query = query.filter_by(is_emergency=True)

    items = query.order_by(
        Appointment.is_emergency.desc(),
        Appointment.priority_score.desc(),
        Appointment.created_at.desc(),
    ).all()

    return render_template(
        "admin/appointments.html",
        appointments=items,
        departments=Department.query.order_by(Department.name.asc()).all(),
        doctors=Doctor.query.filter_by(is_available=True).all(),
        patients=Patient.query.all(),
        status_filter=status_filter,
        dept_filter=dept_filter,
        emergency_only=emergency_only,
        today_str=date.today().isoformat(),
    )


@admin_bp.route("/appointments/<int:appointment_id>/assign", methods=["POST"])
@role_required("admin")
def assign_appointment(appointment_id: int):
    appt = db.session.get(Appointment, appointment_id)
    if not appt:
        abort(404)

    doctor_id = request.form.get("doctor_id", type=int)
    date_str = (request.form.get("scheduled_date") or "").strip()
    time_str = (request.form.get("scheduled_start_time") or "").strip()
    remarks = (request.form.get("remarks") or "Manually assigned by administrator.").strip()

    try:
        s_date = datetime.strptime(date_str, "%Y-%m-%d").date()
        s_time = datetime.strptime(time_str, "%H:%M").time()
        transition_appointment_status(
            appointment=appt,
            new_status="confirmed",
            actor_user_id=g.current_user.id,
            action="ADMIN_MANUAL_ASSIGN",
            remarks=remarks,
            scheduled_date=s_date,
            scheduled_start_time=s_time,
            doctor_id=doctor_id,
            algorithm_used="manual",
        )
        flash(f"Appointment {appt.reference_code} confirmed.", "success")
    except ValueError as exc:
        flash(str(exc), "danger")

    return redirect(request.referrer or url_for("admin.appointments"))


@admin_bp.route("/appointments/<int:appointment_id>/status", methods=["POST"])
@role_required("admin")
def update_appointment_status(appointment_id: int):
    appt = db.session.get(Appointment, appointment_id)
    if not appt:
        abort(404)
    new_status = (request.form.get("status") or "").strip().lower()
    remarks = (request.form.get("remarks") or "Status updated by administrator.").strip()

    try:
        transition_appointment_status(
            appointment=appt,
            new_status=new_status,
            actor_user_id=g.current_user.id,
            action=f"ADMIN_MARKED_{new_status.upper()}",
            remarks=remarks,
        )
        flash(f"Appointment {appt.reference_code} updated to {new_status}.", "info")
    except ValueError as exc:
        flash(str(exc), "danger")

    return redirect(request.referrer or url_for("admin.appointments"))


@admin_bp.route("/scheduling", methods=["GET", "POST"])
@admin_bp.route("/scheduling/greedy", methods=["GET", "POST"])
@role_required("admin")
def greedy_scheduling():
    run_output = None
    if request.method == "POST":
        mode = request.form.get("mode", "commit")
        horizon_days = request.form.get("horizon_days", type=int) or 7
        include_unscheduled = request.form.get("include_unscheduled") == "on"
        commit = mode == "commit"

        run_output = run_greedy_scheduler(
            triggered_by_user_id=g.current_user.id,
            commit=commit,
            include_unscheduled=include_unscheduled,
            horizon_days=max(1, min(30, horizon_days)),
            save_result=True,
        )
        m = run_output["metrics"]
        flash(
            f"Greedy Algorithm {'committed' if commit else 'simulated'}: "
            f"{m['scheduled_count']}/{m['total_appointments']} scheduled, "
            f"Fitness {m['fitness_score']}, Avg Wait {m['avg_waiting_time_minutes']} min.",
            "success" if commit else "info",
        )

    pending_queue = (
        Appointment.query.filter(
            Appointment.status.in_(["pending", "reschedule_requested", "unscheduled"])
        )
        .order_by(Appointment.is_emergency.desc(), Appointment.priority_score.desc())
        .all()
    )
    greedy_history = (
        SchedulingResult.query.filter_by(algorithm_name="greedy")
        .order_by(SchedulingResult.created_at.desc())
        .limit(8)
        .all()
    )
    return render_template(
        "admin/greedy.html",
        pending_queue=pending_queue,
        greedy_history=greedy_history,
        run_output=run_output,
    )


@admin_bp.route("/scheduling/genetic", methods=["GET", "POST"])
@role_required("admin")
def genetic_scheduling():
    run_output = None
    if request.method == "POST":
        mode = request.form.get("mode", "commit")
        horizon_days = request.form.get("horizon_days", type=int) or 7
        population_size = request.form.get("population_size", type=int) or 40
        generations = request.form.get("generations", type=int) or 50
        crossover_rate = request.form.get("crossover_rate", type=float) or 0.80
        mutation_rate = request.form.get("mutation_rate", type=float) or 0.18
        elite_size = request.form.get("elite_size", type=int) or 3
        include_unscheduled = request.form.get("include_unscheduled") == "on"
        commit = mode == "commit"

        run_output = run_genetic_scheduler(
            triggered_by_user_id=g.current_user.id,
            commit=commit,
            include_unscheduled=include_unscheduled,
            horizon_days=max(1, min(30, horizon_days)),
            population_size=max(8, min(120, population_size)),
            generations=max(5, min(150, generations)),
            crossover_rate=max(0.1, min(1.0, crossover_rate)),
            mutation_rate=max(0.01, min(0.8, mutation_rate)),
            elite_size=max(1, min(10, elite_size)),
            save_result=True,
        )
        m = run_output["metrics"]
        flash(
            f"Genetic Algorithm {'committed' if commit else 'simulated'}: "
            f"{m['scheduled_count']}/{m['total_appointments']} scheduled, "
            f"Fitness {m['fitness_score']}, Workload StdDev {m['workload_std_dev']}.",
            "success" if commit else "info",
        )

    pending_queue = (
        Appointment.query.filter(
            Appointment.status.in_(["pending", "reschedule_requested", "unscheduled"])
        )
        .order_by(Appointment.is_emergency.desc(), Appointment.priority_score.desc())
        .all()
    )
    ga_history = (
        SchedulingResult.query.filter_by(algorithm_name="genetic")
        .order_by(SchedulingResult.created_at.desc())
        .limit(8)
        .all()
    )
    latest_ga = run_output["result"] if run_output else (ga_history[0] if ga_history else None)
    fitness_history = (
        run_output["fitness_history"]
        if run_output
        else (latest_ga.fitness_history if latest_ga else [])
    )

    return render_template(
        "admin/genetic.html",
        pending_queue=pending_queue,
        ga_history=ga_history,
        latest_ga=latest_ga,
        fitness_history=fitness_history,
        run_output=run_output,
    )


@admin_bp.route("/scheduling/comparison", methods=["GET", "POST"])
@role_required("admin")
def algorithm_comparison():
    comparison = None
    if request.method == "POST":
        commit_winner = request.form.get("commit_winner") == "on"
        population_size = request.form.get("population_size", type=int) or 40
        generations = request.form.get("generations", type=int) or 50
        horizon_days = request.form.get("horizon_days", type=int) or 7

        comparison = compare_algorithms(
            triggered_by_user_id=g.current_user.id,
            commit_winner=commit_winner,
            save_results=True,
            include_unscheduled=True,
            horizon_days=max(1, min(30, horizon_days)),
            population_size=max(8, min(120, population_size)),
            generations=max(5, min(150, generations)),
        )
        flash(
            f"Comparison complete! Winner: {comparison['winner'].title()} Algorithm "
            f"(Fitness delta: {comparison['deltas']['fitness_improvement']:+.2f}).",
            "success",
        )

    latest_greedy = (
        SchedulingResult.query.filter_by(algorithm_name="greedy")
        .order_by(SchedulingResult.created_at.desc())
        .first()
    )
    latest_ga = (
        SchedulingResult.query.filter_by(algorithm_name="genetic")
        .order_by(SchedulingResult.created_at.desc())
        .first()
    )
    recent_results = (
        SchedulingResult.query.order_by(SchedulingResult.created_at.desc()).limit(12).all()
    )

    return render_template(
        "admin/comparison.html",
        comparison=comparison,
        latest_greedy=latest_greedy,
        latest_ga=latest_ga,
        recent_results=recent_results,
    )


@admin_bp.route("/scheduling/unscheduled", methods=["GET", "POST"])
@role_required("admin")
def unscheduled_tracking():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "requeue":
            appt_id = request.form.get("appointment_id", type=int)
            appt = db.session.get(Appointment, appt_id)
            if appt:
                try:
                    transition_appointment_status(
                        appointment=appt,
                        new_status="pending",
                        actor_user_id=g.current_user.id,
                        action="ADMIN_REQUEUED",
                        remarks="Re-queued from unscheduled tracking by admin.",
                    )
                    flash(f"{appt.reference_code} moved back to Pending queue.", "success")
                except ValueError as exc:
                    flash(str(exc), "danger")
        elif action == "requeue_all":
            unsched = Appointment.query.filter_by(status="unscheduled").all()
            count = 0
            for appt in unsched:
                transition_appointment_status(
                    appointment=appt,
                    new_status="pending",
                    actor_user_id=g.current_user.id,
                    action="ADMIN_BULK_REQUEUE",
                    remarks="Bulk re-queued for optimization.",
                )
                count += 1
            flash(f"Re-queued {count} unscheduled appointments to Pending.", "info")
        return redirect(url_for("admin.unscheduled_tracking"))

    unscheduled = (
        Appointment.query.filter_by(status="unscheduled")
        .order_by(Appointment.is_emergency.desc(), Appointment.priority_score.desc())
        .all()
    )
    doctors = Doctor.query.filter_by(is_available=True).all()
    return render_template(
        "admin/unscheduled.html",
        unscheduled=unscheduled,
        doctors=doctors,
        today_str=date.today().isoformat(),
    )


@admin_bp.route("/reports")
@role_required("admin")
def reports():
    departments = Department.query.order_by(Department.name.asc()).all()
    dept_report = []
    for d in departments:
        total = Appointment.query.filter_by(department_id=d.id).count()
        confirmed = Appointment.query.filter_by(department_id=d.id, status="confirmed").count()
        completed = Appointment.query.filter_by(department_id=d.id, status="completed").count()
        pending = Appointment.query.filter_by(department_id=d.id, status="pending").count()
        unscheduled = Appointment.query.filter_by(department_id=d.id, status="unscheduled").count()
        dept_report.append(
            {
                "name": d.name,
                "code": d.code,
                "doctors": Doctor.query.filter_by(department_id=d.id).count(),
                "total": total,
                "confirmed": confirmed,
                "completed": completed,
                "pending": pending,
                "unscheduled": unscheduled,
            }
        )

    doctors = Doctor.query.all()
    doctor_report = []
    for doc in doctors:
        assigned = Appointment.query.filter_by(doctor_id=doc.id).count()
        confirmed = Appointment.query.filter_by(doctor_id=doc.id, status="confirmed").count()
        completed = Appointment.query.filter_by(doctor_id=doc.id, status="completed").count()
        doctor_report.append(
            {
                "name": doc.full_name,
                "department": doc.department.name,
                "assigned": assigned,
                "confirmed": confirmed,
                "completed": completed,
                "max_daily": doc.max_daily_appointments,
            }
        )

    priority_counts = {
        p: Appointment.query.filter_by(priority=p).count()
        for p in ("emergency", "urgent", "high", "normal", "low")
    }
    algo_runs = SchedulingResult.query.order_by(SchedulingResult.created_at.desc()).limit(10).all()

    return render_template(
        "admin/reports.html",
        dept_report=dept_report,
        doctor_report=doctor_report,
        priority_counts=priority_counts,
        algo_runs=algo_runs,
    )


@admin_bp.route("/reports/export.csv")
@role_required("admin")
def export_reports_csv():
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "Reference",
            "Patient",
            "Department",
            "Doctor",
            "Priority",
            "Emergency",
            "Status",
            "Preferred Date",
            "Preferred Time",
            "Scheduled Date",
            "Scheduled Start",
            "Waiting Minutes",
            "Algorithm",
        ]
    )
    for appt in Appointment.query.order_by(Appointment.created_at.desc()).all():
        writer.writerow(
            [
                appt.reference_code,
                appt.patient.full_name if appt.patient else "",
                appt.department.name if appt.department else "",
                appt.doctor.full_name if appt.doctor else "Unassigned",
                appt.priority,
                "Yes" if appt.is_emergency else "No",
                appt.status,
                appt.preferred_date.isoformat(),
                appt.preferred_time.strftime("%H:%M"),
                appt.scheduled_date.isoformat() if appt.scheduled_date else "",
                appt.scheduled_start_time.strftime("%H:%M") if appt.scheduled_start_time else "",
                appt.waiting_time_minutes if appt.waiting_time_minutes is not None else "",
                appt.scheduling_algorithm_used or "",
            ]
        )

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=medoptima_appointments_report.csv"},
    )


@admin_bp.route("/notifications", methods=["GET", "POST"])
@role_required("admin")
def notifications():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "mark_all":
            mark_all_as_read(g.current_user.id)
            flash("All admin notifications marked as read.", "success")
        elif action == "mark_one":
            notif_id = request.form.get("notification_id", type=int)
            if notif_id:
                mark_as_read(notif_id, g.current_user.id)
        elif action == "broadcast":
            target_role = (request.form.get("target_role") or "all").strip()
            title = (request.form.get("title") or "").strip()
            message = (request.form.get("message") or "").strip()
            if title and message:
                q = User.query.filter_by(is_active=True)
                if target_role in ("patient", "doctor"):
                    q = q.filter_by(role=target_role)
                else:
                    q = q.filter(User.role.in_(["patient", "doctor"]))
                users = q.all()
                for u in users:
                    create_notification(u.id, title, message, category="system", commit=False)
                db.session.commit()
                flash(f"Broadcast notification sent to {len(users)} users.", "success")
        return redirect(url_for("admin.notifications"))

    items = (
        Notification.query.filter_by(user_id=g.current_user.id)
        .order_by(Notification.created_at.desc())
        .all()
    )
    return render_template("admin/notifications.html", notifications=items)
