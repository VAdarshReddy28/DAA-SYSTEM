from functools import wraps
from flask import abort, flash, g, redirect, request, session, url_for


def login_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not getattr(g, "current_user", None):
            flash("Please sign in to access this portal.", "warning")
            if request.path.startswith("/admin"):
                return redirect(url_for("auth.admin_login", next=request.path))
            if request.path.startswith("/doctor"):
                return redirect(url_for("auth.doctor_login", next=request.path))
            return redirect(url_for("auth.patient_login", next=request.path))
        return view_func(*args, **kwargs)

    return wrapped


def role_required(*allowed_roles):
    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def wrapped(*args, **kwargs):
            user = g.current_user
            if not user.is_active:
                session.clear()
                flash("Your account is deactivated. Please contact the hospital administrator.", "danger")
                return redirect(url_for("main.index"))
            if user.role not in allowed_roles:
                abort(403)
            return view_func(*args, **kwargs)

        return wrapped

    return decorator
