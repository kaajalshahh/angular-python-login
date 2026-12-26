from datetime import datetime
from pathlib import Path
import shutil
from sqlalchemy import text

from database import Base, engine
from services.logging_service import configure_safe_logging

logger = configure_safe_logging()
BASE_DIR = Path(__file__).resolve().parent.parent
BACKUP_DIR = BASE_DIR / "backups"


def backup_sqlite_db(db_url: str) -> Path | None:
    """Create a timestamped backup of the SQLite database before schema/seed changes."""
    if not db_url.startswith("sqlite:///"):
        return None
    raw_path = db_url.replace("sqlite:///", "", 1)
    db_path = Path(raw_path)
    if not db_path.is_absolute():
        db_path = (BASE_DIR / raw_path).resolve()
    if not db_path.exists() or db_path.stat().st_size == 0:
        return None

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = BACKUP_DIR / f"bagtrack_{stamp}.db"
    shutil.copy2(db_path, backup_path)

    # Keep only the 5 most recent backups
    backups = sorted(BACKUP_DIR.glob("bagtrack_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in backups[5:]:
        old.unlink(missing_ok=True)

    logger.info("Database backed up to %s", backup_path.name)
    return backup_path


def run_migrations() -> None:
    """Ensure all tables exist and safely add any missing columns without losing data."""
    Base.metadata.create_all(bind=engine)
    if not str(engine.url).startswith("sqlite"):
        return

    with engine.begin() as conn:
        cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(passengers)")).fetchall()
        }
        alters = [
            ("alternate_phone", "TEXT NOT NULL DEFAULT ''"),
            ("preferred_contact_method", "TEXT NOT NULL DEFAULT 'Email'"),
            ("airline", "TEXT NOT NULL DEFAULT 'Air India'"),
            ("flight_date", "TEXT NOT NULL DEFAULT '2026-12-23'"),
        ]
        for col_name, col_def in alters:
            if cols and col_name not in cols:
                conn.execute(text(f"ALTER TABLE passengers ADD COLUMN {col_name} {col_def}"))
                logger.info("Migrated passengers table: added column %s", col_name)
