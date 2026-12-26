import os
import smtplib
from email.message import EmailMessage

ENV_MODE = os.getenv("ENV", "development").lower()
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", "no-reply@example.com")


def send_verification_email(recipient: str, code: str) -> str | None:
    """Send 6-digit verification code via SMTP if configured; otherwise return dev code."""
    if SMTP_HOST:
        msg = EmailMessage()
        msg["Subject"] = "Verify your account"
        msg["From"] = SMTP_FROM
        msg["To"] = recipient
        msg.set_content(
            f"Your 6-digit verification code is: {code}\n\n"
            "This code expires in 15 minutes."
        )
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as server:
            server.starttls()
            if SMTP_USER and SMTP_PASSWORD:
                server.login(SMTP_USER, SMTP_PASSWORD)
            server.send_message(msg)
        return None

    print(f"[DEV EMAIL] Verification code for {recipient}: {code}")
    return code if ENV_MODE == "development" else None
