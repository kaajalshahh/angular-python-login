from sqlalchemy.orm import Session

from models import Notification, Passenger


def send_notification(
    db: Session,
    passenger: Passenger,
    channel: str,
    subject: str,
    body: str,
) -> Notification:
    """Mock email/SMS/in-app notification service. Easy to swap with SendGrid/Twilio."""
    recipient = passenger.phone if channel == "sms" else passenger.email
    notif = Notification(
        passenger_id=passenger.id,
        channel=channel,
        recipient=recipient,
        subject=subject,
        body=body,
        status="sent",
    )
    db.add(notif)
    db.flush()
    print(f"[MOCK {channel.upper()}] To {recipient} | {subject}: {body}")
    return notif
