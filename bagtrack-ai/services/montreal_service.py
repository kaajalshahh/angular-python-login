from datetime import datetime, timedelta, timezone

from config import get_settings


def usd_to_sdr(amount_usd: float) -> float:
    settings = get_settings()
    return round(amount_usd / settings.SDR_TO_USD_RATE, 2)


def sdr_to_usd(amount_sdr: float) -> float:
    settings = get_settings()
    return round(amount_sdr * settings.SDR_TO_USD_RATE, 2)


def cap_at_montreal_limit(requested_usd: float) -> tuple[float, float, bool]:
    """Return (capped_usd, capped_sdr, was_capped)."""
    settings = get_settings()
    max_usd = settings.max_liability_usd
    if requested_usd > max_usd:
        return max_usd, settings.MONTREAL_LIABILITY_SDR, True
    return round(requested_usd, 2), usd_to_sdr(requested_usd), False


def check_damage_window(received_bag_at: datetime, filed_at: datetime | None = None) -> tuple[bool, datetime]:
    settings = get_settings()
    filed = filed_at or datetime.now(timezone.utc)
    rec = received_bag_at if received_bag_at.tzinfo else received_bag_at.replace(tzinfo=timezone.utc)
    deadline = rec + timedelta(days=settings.DAMAGE_CLAIM_WINDOW_DAYS)
    return filed <= deadline, deadline


def check_delay_window(received_bag_at: datetime | None, created_at: datetime) -> tuple[bool, datetime]:
    settings = get_settings()
    ref = received_bag_at or created_at
    ref_aware = ref if ref.tzinfo else ref.replace(tzinfo=timezone.utc)
    deadline = ref_aware + timedelta(days=settings.DELAY_CLAIM_WINDOW_DAYS)
    now = datetime.now(timezone.utc)
    return now <= deadline, deadline
