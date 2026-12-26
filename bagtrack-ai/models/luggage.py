from datetime import datetime, timezone
from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from database import Base


class Bag(Base):
    __tablename__ = "bags"

    id = Column(Integer, primary_key=True, index=True)
    passenger_id = Column(Integer, ForeignKey("passengers.id"), nullable=True, index=True)
    tag_number = Column(String(32), unique=True, nullable=True, index=True)
    bag_type = Column(String(32), nullable=False, default="Hard-shell Spinner")
    color = Column(String(40), nullable=False)
    size = Column(String(32), nullable=False)  # Cabin, Medium, Large, Oversized
    brand = Column(String(64), nullable=False)
    weight_kg = Column(Float, nullable=False, default=18.5)
    contents_summary = Column(Text, nullable=False, default="")
    photo_url = Column(String(500), nullable=False, default="")
    estimated_value_usd = Column(Float, nullable=False, default=350.0)
    status = Column(String(32), nullable=False, default="checked_in")
    current_airport_code = Column(String(8), ForeignKey("airports.code"), nullable=True)
    destination_airport_code = Column(String(8), ForeignKey("airports.code"), nullable=True)
    received_bag_at = Column(DateTime, nullable=True)
    expected_arrival_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    passenger = relationship("Passenger", back_populates="bags")
    scan_events = relationship(
        "ScanEvent",
        back_populates="bag",
        order_by="ScanEvent.scanned_at.asc()",
        cascade="all, delete-orphan",
    )


class ScanEvent(Base):
    __tablename__ = "scan_events"

    id = Column(Integer, primary_key=True, index=True)
    bag_id = Column(Integer, ForeignKey("bags.id"), nullable=False, index=True)
    airport_code = Column(String(8), ForeignKey("airports.code"), nullable=False)
    stage = Column(String(32), nullable=False)  # check-in, security, loaded, transfer, unloaded, belt
    scanner_id = Column(String(64), nullable=False, default="SYS-AUTO")
    notes = Column(String(255), nullable=False, default="")
    scanned_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False, index=True)

    bag = relationship("Bag", back_populates="scan_events")
