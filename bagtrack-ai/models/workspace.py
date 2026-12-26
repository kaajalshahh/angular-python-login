from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text

from database import Base


class WorkspaceFile(Base):
    __tablename__ = "workspace_files"

    id = Column(Integer, primary_key=True, index=True)
    file_reference = Column(String(32), unique=True, nullable=False, index=True)
    passenger_id = Column(Integer, ForeignKey("passengers.id"), nullable=True)

    # Station & File Type
    file_type = Column(String(24), nullable=False, default="missing")  # delivery | damaged | missing
    station_code = Column(String(8), nullable=False, default="AMD")
    job_role = Column(String(40), nullable=False, default="Baggage Agent")
    timeframe_mode = Column(String(32), nullable=False, default="2h")

    # 1. File information
    case_type = Column(String(24), nullable=False, default="Missing")
    file_status = Column(String(32), nullable=False, default="Open")
    priority = Column(String(24), nullable=False, default="High")
    intake_airport = Column(String(8), nullable=False, default="DXB")
    montreal_deadline = Column(String(20), nullable=False, default="2027-01-13")
    is_closed = Column(Boolean, nullable=False, default=False)
    is_submitted = Column(Boolean, nullable=False, default=False)
    is_deleted = Column(Boolean, nullable=False, default=False, index=True)
    deleted_at = Column(DateTime, nullable=True)

    # 2. Customer information
    first_name = Column(String(60), nullable=False, default="")
    middle_name = Column(String(60), nullable=False, default="")
    last_name = Column(String(60), nullable=False, default="")
    phone_country_code = Column(String(10), nullable=False, default="+91")
    phone = Column(String(40), nullable=False, default="")
    email = Column(String(255), nullable=False, default="")
    preferred_language = Column(String(32), nullable=False, default="English")

    # 3. Home address (for Damaged bag dedicated step & Delivery default)
    home_address_json = Column(Text, nullable=False, default="{}")

    # 4. Flight information
    pnr = Column(String(16), nullable=False, default="")
    airline = Column(String(80), nullable=False, default="Air India")
    flight_number = Column(String(20), nullable=False, default="")
    flight_date = Column(String(20), nullable=False, default="")
    origin_airport = Column(String(8), nullable=False, default="")
    destination_airport = Column(String(8), nullable=False, default="")
    transit_airport = Column(String(8), nullable=False, default="")
    seat_number = Column(String(10), nullable=False, default="")

    # 5. Baggage information
    bag_count = Column(Integer, nullable=False, default=1)
    bag_tag = Column(String(32), nullable=False, default="")
    bag_type = Column(String(40), nullable=False, default="Hard-shell Spinner")
    bag_color = Column(String(40), nullable=False, default="")
    bag_size = Column(String(32), nullable=False, default="Medium")
    bag_brand = Column(String(64), nullable=False, default="")
    weight_kg = Column(Float, nullable=False, default=18.0)
    contents = Column(Text, nullable=False, default="")
    value_usd = Column(Float, nullable=False, default=400.0)
    issue_type = Column(String(24), nullable=False, default="Missing")
    date_received = Column(String(20), nullable=False, default="")

    # 6. Damage items (multi-entry for Damaged bag)
    damage_items_json = Column(Text, nullable=False, default="[]")

    # 7. Delivery information
    delivery_mode = Column(String(24), nullable=False, default="home")
    delivery_data_json = Column(Text, nullable=False, default="{}")
    delivery_instructions = Column(Text, nullable=False, default="")

    # Cost and compensation (legacy compatibility)
    interim_expense_usd = Column(Float, nullable=False, default=0.0)
    courier_cost_usd = Column(Float, nullable=False, default=0.0)
    resolution_option = Column(String(32), nullable=False, default="Pending")
    compensation_usd = Column(Float, nullable=False, default=0.0)
    compensation_sdr = Column(Float, nullable=False, default=0.0)
    approval_status = Column(String(32), nullable=False, default="Pending")

    # 8. Remarks & History
    remarks_json = Column(Text, nullable=False, default="[]")
    history_json = Column(Text, nullable=False, default="[]")
    type_specific_json = Column(Text, nullable=False, default="{}")

    # Step validation & visited state
    visited_steps_json = Column(Text, nullable=False, default="[]")
    step_status_json = Column(Text, nullable=False, default="{}")
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
