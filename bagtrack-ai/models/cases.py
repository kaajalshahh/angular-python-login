from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from database import Base


class LostCase(Base):
    __tablename__ = "lost_cases"

    id = Column(Integer, primary_key=True, index=True)
    case_code = Column(String(32), unique=True, nullable=False, index=True)
    bag_id = Column(Integer, ForeignKey("bags.id"), nullable=False)
    passenger_id = Column(Integer, ForeignKey("passengers.id"), nullable=False, index=True)
    status = Column(String(32), nullable=False, default="Reported")
    # Reported, Searching, Located, In Transit, Delivered, Closed
    last_known_airport = Column(String(8), ForeignKey("airports.code"), nullable=True)
    missed_at_airport = Column(String(8), ForeignKey("airports.code"), nullable=True)
    return_option = Column(String(40), nullable=True)
    # courier, next_flight, airport_pickup, interim_expense, lost_compensation
    delivery_address = Column(String(300), nullable=True)
    delivery_date = Column(String(20), nullable=True)
    delivery_time_slot = Column(String(40), nullable=True)
    receiver_name = Column(String(120), nullable=True)
    receiver_phone = Column(String(40), nullable=True)
    courier_partner = Column(String(80), nullable=True)
    courier_tracking_id = Column(String(64), nullable=True)
    delivery_status = Column(String(40), nullable=True)
    estimated_cost_usd = Column(Float, nullable=False, default=0.0)
    estimated_eta = Column(String(64), nullable=True)
    received_bag_at = Column(DateTime, nullable=True)
    montreal_deadline_at = Column(DateTime, nullable=True)
    marked_lost_after_21d = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    passenger = relationship("Passenger", back_populates="lost_cases")
    bag = relationship("Bag")
    matches = relationship("FoundBagMatch", back_populates="lost_case", cascade="all, delete-orphan")


class FoundBagMatch(Base):
    __tablename__ = "found_bag_matches"

    id = Column(Integer, primary_key=True, index=True)
    lost_case_id = Column(Integer, ForeignKey("lost_cases.id"), nullable=False, index=True)
    found_bag_id = Column(Integer, ForeignKey("bags.id"), nullable=False)
    match_score = Column(Float, nullable=False)
    match_reasons = Column(Text, nullable=False, default="[]")
    status = Column(String(24), nullable=False, default="pending_staff")  # pending_staff, confirmed, rejected
    reviewed_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)

    lost_case = relationship("LostCase", back_populates="matches")
    found_bag = relationship("Bag")


class DamagedCase(Base):
    __tablename__ = "damaged_cases"

    id = Column(Integer, primary_key=True, index=True)
    case_code = Column(String(32), unique=True, nullable=False, index=True)
    bag_id = Column(Integer, ForeignKey("bags.id"), nullable=False)
    passenger_id = Column(Integer, ForeignKey("passengers.id"), nullable=False, index=True)
    damage_type = Column(String(32), nullable=False)  # wheel, handle, zip, lock, shell, torn_fabric
    severity = Column(String(24), nullable=False)  # minor, moderate, severe
    purchase_value_usd = Column(Float, nullable=False)
    photos_json = Column(Text, nullable=False, default="[]")
    description = Column(Text, nullable=False, default="")
    recommended_option = Column(String(32), nullable=False)  # repair, replacement, voucher, cash
    selected_option = Column(String(32), nullable=True)
    repair_status = Column(String(32), nullable=True)  # Picked Up, Repairing, Ready, Returned
    compensation_usd = Column(Float, nullable=False, default=0.0)
    compensation_sdr = Column(Float, nullable=False, default=0.0)
    approval_status = Column(String(24), nullable=False, default="pending_staff")
    approved_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    received_bag_at = Column(DateTime, nullable=False)
    montreal_deadline_at = Column(DateTime, nullable=False)
    within_montreal_window = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    passenger = relationship("Passenger", back_populates="damaged_cases")
    bag = relationship("Bag")


class ClaimOrExpense(Base):
    __tablename__ = "claims_and_expenses"

    id = Column(Integer, primary_key=True, index=True)
    case_type = Column(String(16), nullable=False)  # lost | damaged
    case_id = Column(Integer, nullable=False, index=True)
    passenger_id = Column(Integer, ForeignKey("passengers.id"), nullable=False, index=True)
    claim_kind = Column(String(32), nullable=False)
    # interim_expense, lost_compensation, damage_compensation, replacement, voucher
    amount_usd = Column(Float, nullable=False)
    amount_sdr = Column(Float, nullable=False)
    receipt_notes = Column(Text, nullable=False, default="")
    approval_status = Column(String(24), nullable=False, default="pending_staff")
    approved_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    passenger = relationship("Passenger", back_populates="claims")
