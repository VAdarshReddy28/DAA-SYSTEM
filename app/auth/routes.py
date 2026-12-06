from datetime import datetime
import uuid
from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for

from app.extensions import db
from app.models import Patient, User
from app.services.notification_service import create_notification

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


def _redirect_by_role(role: str):
    if role == "admin":
        return redirect(url_for("admin.dashboard"))
    if role == "doctor":
        return redirect(url_for("doctor.dashboard"))
    return redirect(url_for("patient.dashboard"))


def _handle_portal_login(expected_role: str, template_name: str):
    if getattr(g, "current_user", None) and g.current_user.role == expected_role:
        return _redirect_by_role(expected_role)

    if request.method == "POST":
        identifier = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        user = User.query.filter(
            (User.username == identifier) | (User.email == identifier)
        ).first()

        if not user or not user.check_password(password):
            flash("Invalid username/email or password.", "danger")
            return render_template(template_name), 401

        if user.role != expected_role:
            flash(
                f"Access denied: this login portal is reserved for {expected_role} accounts.",
                "danger",
            )
            return render_template(template_name), 403

        if not user.is_active:
            flash("Your account is currently inactive. Contact hospital administration.", "danger")
            return render_template(template_name), 403

        session.clear()
        session["user_id"] = user.id
        session["user_role"] = user.role
        flash(f"Welcome back, {user.full_name}.", "success")

        next_url = request.args.get("next") or request.form.get("next")
        if next_url and next_url.startswith("/"):
            return redirect(next_url)
        return _redirect_by_role(expected_role)

    return render_template(template_name)


@auth_bp.route("/patient/login", methods=["GET", "POST"])
def patient_login():
    return _handle_portal_login("patient", "auth/patient_login.html")


@auth_bp.route("/doctor/login", methods=["GET", "POST"])
def doctor_login():
    return _handle_portal_login("doctor", "auth/doctor_login.html")


@auth_bp.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    return _handle_portal_login("admin", "auth/admin_login.html")


@auth_bp.route("/patient/register", methods=["GET", "POST"])
def patient_register():
    if getattr(g, "current_user", None) and g.current_user.role == "patient":
        return redirect(url_for("patient.dashboard"))

    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        username = (request.form.get("username") or "").strip().lower()
        email = (request.form.get("email") or "").strip().lower()
        phone = (request.form.get("phone") or "").strip()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""
        dob_str = (request.form.get("date_of_birth") or "").strip()
        gender = (request.form.get("gender") or "").strip()
        blood_group = (request.form.get("blood_group") or "").strip()
        address = (request.form.get("address") or "").strip()
        emergency_contact = (request.form.get("emergency_contact") or "").strip()

        errors = []
        if len(full_name) < 2:
            errors.append("Full name is required.")
        if len(username) < 3:
            errors.append("Username must be at least 3 characters.")
        if "@" not in email:
            errors.append("A valid email address is required.")
        if len(password) < 6:
            errors.append("Password must be at least 6 characters.")
        if password != confirm_password:
            errors.append("Passwords do not match.")
        if User.query.filter_by(username=username).first():
            errors.append("That username is already registered.")
        if User.query.filter_by(email=email).first():
            errors.append("That email address is already registered.")

        dob = None
        if dob_str:
            try:
                dob = datetime.strptime(dob_str, "%Y-%m-%d").date()
            except ValueError:
                errors.append("Invalid date of birth format (YYYY-MM-DD).")

        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template("auth/patient_register.html", form_data=request.form), 400

        try:
            user = User(
                username=username,
                email=email,
                role="patient",
                full_name=full_name,
                phone=phone,
                is_active=True,
            )
            user.set_password(password)
            db.session.add(user)
            db.session.flush()

            patient = Patient(
                user_id=user.id,
                patient_code=f"PAT-{uuid.uuid4().hex[:6].upper()}",
                date_of_birth=dob,
                gender=gender or None,
                blood_group=blood_group or None,
                address=address or None,
                emergency_contact=emergency_contact or None,
            )
            db.session.add(patient)
            db.session.flush()

            create_notification(
                user_id=user.id,
                title="Welcome to MedOptima Health Center",
                message="Your patient portal account is ready. Book an appointment anytime.",
                category="system",
                commit=False,
            )
            db.session.commit()

            session.clear()
            session["user_id"] = user.id
            session["user_role"] = user.role
            flash("Registration complete! Welcome to your Patient Portal.", "success")
            return redirect(url_for("patient.dashboard"))
        except Exception as exc:
            db.session.rollback()
            flash(f"Could not complete registration: {exc}", "danger")
            return render_template("auth/patient_register.html", form_data=request.form), 400

    return render_template("auth/patient_register.html", form_data={})


@auth_bp.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    flash("You have been safely signed out.", "info")
    return redirect(url_for("main.index"))
