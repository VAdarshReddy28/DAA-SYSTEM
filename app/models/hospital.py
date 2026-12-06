from app.extensions import db
from app.models.user import utc_now

DAY_NAMES = {
    0: "Monday",
    1: "Tuesday",
    2: "Wednesday",
    3: "Thursday",
    4: "Friday",
    5: "Saturday",
    6: "Sunday",
}


class Department(db.Model):
    __tablename__ = "departments"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    code = db.Column(db.String(20), unique=True, nullable=False, index=True)
    description = db.Column(db.Text, nullable=True)
    floor_location = db.Column(db.String(64), nullable=True)
    head_doctor_name = db.Column(db.String(120), nullable=True)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    doctors = db.relationship("Doctor", back_populates="department", cascade="all, delete-orphan")
    appointments = db.relationship("Appointment", back_populates="department")

    def __repr__(self) -> str:
        return f"<Department {self.code}: {self.name}>"


class Doctor(db.Model):
    __tablename__ = "doctors"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    department_id = db.Column(
        db.Integer, db.ForeignKey("departments.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    doctor_code = db.Column(db.String(24), unique=True, nullable=False, index=True)
    specialization = db.Column(db.String(120), nullable=False)
    license_number = db.Column(db.String(64), unique=True, nullable=False)
    qualification = db.Column(db.String(120), nullable=True)
    experience_years = db.Column(db.Integer, default=5, nullable=False)
    consultation_duration_minutes = db.Column(db.Integer, default=30, nullable=False)
    max_daily_appointments = db.Column(db.Integer, default=14, nullable=False)
    bio = db.Column(db.Text, nullable=True)
    is_available = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    user = db.relationship("User", back_populates="doctor_profile")
    department = db.relationship("Department", back_populates="doctors")
    availabilities = db.relationship(
        "DoctorAvailability",
        back_populates="doctor",
        cascade="all, delete-orphan",
        order_by="DoctorAvailability.day_of_week, DoctorAvailability.start_time",
    )
    appointments = db.relationship("Appointment", back_populates="doctor")

    @property
    def full_name(self) -> str:
        return self.user.full_name if self.user else "Unknown Doctor"

    def __repr__(self) -> str:
        return f"<Doctor {self.doctor_code}: {self.full_name}>"


class DoctorAvailability(db.Model):
    __tablename__ = "doctor_availabilities"
    __table_args__ = (
        db.UniqueConstraint("doctor_id", "day_of_week", "start_time", name="uq_doctor_day_start"),
        db.CheckConstraint("day_of_week >= 0 AND day_of_week <= 6", name="ck_valid_day_of_week"),
    )

    id = db.Column(db.Integer, primary_key=True)
    doctor_id = db.Column(
        db.Integer, db.ForeignKey("doctors.id", ondelete="CASCADE"), nullable=False, index=True
    )
    day_of_week = db.Column(db.Integer, nullable=False)
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)
    slot_duration_minutes = db.Column(db.Integer, default=30, nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    doctor = db.relationship("Doctor", back_populates="availabilities")

    @property
    def day_name(self) -> str:
        return DAY_NAMES.get(self.day_of_week, "Unknown")

    def __repr__(self) -> str:
        return f"<DoctorAvailability doc={self.doctor_id} {self.day_name} {self.start_time}-{self.end_time}>"
