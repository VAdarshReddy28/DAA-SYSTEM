from app.extensions import db
from app.models.user import utc_now

PRIORITY_WEIGHTS = {
    "emergency": 100,
    "urgent": 75,
    "high": 50,
    "normal": 25,
    "low": 10,
}

VALID_PRIORITIES = tuple(PRIORITY_WEIGHTS.keys())

VALID_STATUSES = (
    "pending",
    "confirmed",
    "completed",
    "cancelled",
    "unscheduled",
    "reschedule_requested",
)

ALLOWED_TRANSITIONS = {
    "pending": {"confirmed", "cancelled", "unscheduled", "reschedule_requested"},
    "confirmed": {"completed", "cancelled", "reschedule_requested", "pending"},
    "unscheduled": {"confirmed", "pending", "cancelled", "reschedule_requested"},
    "reschedule_requested": {"confirmed", "pending", "cancelled", "unscheduled"},
    "completed": set(),
    "cancelled": {"pending"},
}


class Appointment(db.Model):
    __tablename__ = "appointments"

    id = db.Column(db.Integer, primary_key=True)
    reference_code = db.Column(db.String(32), unique=True, nullable=False, index=True)
    patient_id = db.Column(
        db.Integer, db.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    doctor_id = db.Column(
        db.Integer, db.ForeignKey("doctors.id", ondelete="SET NULL"), nullable=True, index=True
    )
    department_id = db.Column(
        db.Integer, db.ForeignKey("departments.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    preferred_date = db.Column(db.Date, nullable=False, index=True)
    preferred_time = db.Column(db.Time, nullable=False)
    scheduled_date = db.Column(db.Date, nullable=True, index=True)
    scheduled_start_time = db.Column(db.Time, nullable=True)
    scheduled_end_time = db.Column(db.Time, nullable=True)
    duration_minutes = db.Column(db.Integer, default=30, nullable=False)

    priority = db.Column(db.String(20), default="normal", nullable=False, index=True)
    priority_score = db.Column(db.Integer, default=25, nullable=False)
    is_emergency = db.Column(db.Boolean, default=False, nullable=False, index=True)

    status = db.Column(db.String(32), default="pending", nullable=False, index=True)
    consultation_reason = db.Column(db.Text, nullable=False)
    notes = db.Column(db.Text, nullable=True)
    scheduling_algorithm_used = db.Column(db.String(32), nullable=True)
    unscheduled_reason = db.Column(db.String(255), nullable=True)
    waiting_time_minutes = db.Column(db.Integer, nullable=True)

    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    updated_at = db.Column(db.DateTime, default=utc_now, onupdate=utc_now, nullable=False)

    patient = db.relationship("Patient", back_populates="appointments")
    doctor = db.relationship("Doctor", back_populates="appointments")
    department = db.relationship("Department", back_populates="appointments")
    history_entries = db.relationship(
        "AppointmentHistory",
        back_populates="appointment",
        cascade="all, delete-orphan",
        order_by="AppointmentHistory.created_at.desc()",
    )
    notifications = db.relationship("Notification", back_populates="appointment")

    @staticmethod
    def compute_priority_score(priority: str, is_emergency: bool = False) -> tuple[str, int, bool]:
        normalized = (priority or "normal").strip().lower()
        if is_emergency:
            normalized = "emergency"
        if normalized not in PRIORITY_WEIGHTS:
            raise ValueError(f"Invalid priority '{priority}'. Must be one of {VALID_PRIORITIES}.")
        return normalized, PRIORITY_WEIGHTS[normalized], (normalized == "emergency")

    def can_transition_to(self, new_status: str) -> bool:
        if new_status not in VALID_STATUSES:
            return False
        if new_status == self.status:
            return True
        return new_status in ALLOWED_TRANSITIONS.get(self.status, set())

    def __repr__(self) -> str:
        return f"<Appointment {self.reference_code} [{self.status}] {self.priority}>"


class AppointmentHistory(db.Model):
    __tablename__ = "appointment_histories"

    id = db.Column(db.Integer, primary_key=True)
    appointment_id = db.Column(
        db.Integer, db.ForeignKey("appointments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    changed_by_user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    previous_status = db.Column(db.String(32), nullable=True)
    new_status = db.Column(db.String(32), nullable=False)
    action = db.Column(db.String(64), nullable=False)
    remarks = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    appointment = db.relationship("Appointment", back_populates="history_entries")
    changed_by_user = db.relationship("User", back_populates="appointment_changes")

    def __repr__(self) -> str:
        return f"<AppointmentHistory appt={self.appointment_id} {self.previous_status}->{self.new_status}>"
