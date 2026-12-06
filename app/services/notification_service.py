from app.extensions import db
from app.models import Notification, User


def create_notification(
    user_id: int,
    title: str,
    message: str,
    category: str = "info",
    appointment_id: int | None = None,
    commit: bool = False,
) -> Notification:
    notification = Notification(
        user_id=user_id,
        appointment_id=appointment_id,
        title=title[:140],
        message=message,
        category=category,
        is_read=False,
    )
    db.session.add(notification)
    if commit:
        db.session.commit()
    return notification


def notify_admins(
    title: str,
    message: str,
    category: str = "system",
    appointment_id: int | None = None,
    commit: bool = False,
) -> list[Notification]:
    admins = User.query.filter_by(role="admin", is_active=True).all()
    created = [
        create_notification(
            user_id=admin.id,
            title=title,
            message=message,
            category=category,
            appointment_id=appointment_id,
            commit=False,
        )
        for admin in admins
    ]
    if commit:
        db.session.commit()
    return created


def notify_appointment_event(
    appointment,
    title: str,
    message: str,
    category: str = "appointment",
    notify_patient: bool = True,
    notify_doctor: bool = True,
    notify_admin: bool = False,
    commit: bool = False,
) -> list[Notification]:
    created = []
    if notify_patient and appointment.patient and appointment.patient.user_id:
        created.append(
            create_notification(
                user_id=appointment.patient.user_id,
                title=title,
                message=message,
                category=category,
                appointment_id=appointment.id,
                commit=False,
            )
        )
    if notify_doctor and appointment.doctor and appointment.doctor.user_id:
        created.append(
            create_notification(
                user_id=appointment.doctor.user_id,
                title=title,
                message=message,
                category=category,
                appointment_id=appointment.id,
                commit=False,
            )
        )
    if notify_admin:
        created.extend(
            notify_admins(
                title=title,
                message=message,
                category=category,
                appointment_id=appointment.id,
                commit=False,
            )
        )
    if commit:
        db.session.commit()
    return created


def mark_as_read(notification_id: int, user_id: int) -> bool:
    notif = Notification.query.filter_by(id=notification_id, user_id=user_id).first()
    if not notif:
        return False
    notif.is_read = True
    db.session.commit()
    return True


def mark_all_as_read(user_id: int) -> int:
    updated = (
        Notification.query.filter_by(user_id=user_id, is_read=False)
        .update({"is_read": True})
    )
    db.session.commit()
    return updated


def get_unread_count(user_id: int) -> int:
    return Notification.query.filter_by(user_id=user_id, is_read=False).count()
