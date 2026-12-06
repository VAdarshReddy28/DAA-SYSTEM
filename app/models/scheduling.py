import json
from app.extensions import db
from app.models.user import utc_now


class SchedulingResult(db.Model):
    __tablename__ = "scheduling_results"

    id = db.Column(db.Integer, primary_key=True)
    run_code = db.Column(db.String(32), unique=True, nullable=False, index=True)
    algorithm_name = db.Column(db.String(32), nullable=False, index=True)
    is_simulation = db.Column(db.Boolean, default=False, nullable=False)

    total_appointments = db.Column(db.Integer, default=0, nullable=False)
    scheduled_count = db.Column(db.Integer, default=0, nullable=False)
    unscheduled_count = db.Column(db.Integer, default=0, nullable=False)
    emergency_total_count = db.Column(db.Integer, default=0, nullable=False)
    emergency_scheduled_count = db.Column(db.Integer, default=0, nullable=False)

    avg_waiting_time_minutes = db.Column(db.Float, default=0.0, nullable=False)
    max_waiting_time_minutes = db.Column(db.Integer, default=0, nullable=False)
    workload_std_dev = db.Column(db.Float, default=0.0, nullable=False)
    workload_distribution_json = db.Column(db.Text, default="{}", nullable=False)

    execution_time_ms = db.Column(db.Float, default=0.0, nullable=False)
    conflicts_count = db.Column(db.Integer, default=0, nullable=False)
    fitness_score = db.Column(db.Float, default=0.0, nullable=False)

    generations_run = db.Column(db.Integer, nullable=True)
    population_size = db.Column(db.Integer, nullable=True)
    fitness_history_json = db.Column(db.Text, nullable=True)
    parameters_json = db.Column(db.Text, nullable=True)

    triggered_by_user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    triggered_by = db.relationship("User")

    @property
    def workload_distribution(self) -> dict:
        try:
            return json.loads(self.workload_distribution_json or "{}")
        except json.JSONDecodeError:
            return {}

    @property
    def fitness_history(self) -> list:
        try:
            return json.loads(self.fitness_history_json or "[]")
        except json.JSONDecodeError:
            return []

    @property
    def parameters(self) -> dict:
        try:
            return json.loads(self.parameters_json or "{}")
        except json.JSONDecodeError:
            return {}

    @property
    def success_rate(self) -> float:
        if not self.total_appointments:
            return 0.0
        return round((self.scheduled_count / self.total_appointments) * 100.0, 2)

    def __repr__(self) -> str:
        return f"<SchedulingResult {self.run_code} {self.algorithm_name} fitness={self.fitness_score:.2f}>"


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    appointment_id = db.Column(
        db.Integer, db.ForeignKey("appointments.id", ondelete="SET NULL"), nullable=True
    )
    title = db.Column(db.String(140), nullable=False)
    message = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(32), default="info", nullable=False, index=True)
    is_read = db.Column(db.Boolean, default=False, nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    user = db.relationship("User", back_populates="notifications")
    appointment = db.relationship("Appointment", back_populates="notifications")

    def __repr__(self) -> str:
        return f"<Notification user={self.user_id} read={self.is_read} {self.title}>"
