from datetime import datetime, timezone
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from database import Base


class Flight(Base):
    __tablename__ = "flights"

    id = Column(Integer, primary_key=True, index=True)
    flight_number = Column(String(20), unique=True, nullable=False, index=True)
    airline = Column(String(80), nullable=False, default="BagTrack Air")
    origin_code = Column(String(8), ForeignKey("airports.code"), nullable=False)
    transfer_code = Column(String(8), ForeignKey("airports.code"), nullable=True)
    destination_code = Column(String(8), ForeignKey("airports.code"), nullable=False)
    aircraft = Column(String(64), nullable=False, default="Boeing 787-9 Dreamliner")
    terminal = Column(String(16), nullable=False, default="T3")
    gate = Column(String(16), nullable=False, default="B12")
    baggage_belt = Column(String(16), nullable=False, default="Belt 4")
    scheduled_departure = Column(DateTime, nullable=False)
    scheduled_arrival = Column(DateTime, nullable=False)
    status = Column(String(32), nullable=False, default="On Time")


class Passenger(Base):
    __tablename__ = "passengers"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=True)
    full_name = Column(String(120), nullable=False, index=True)
    phone = Column(String(40), nullable=False)
    alternate_phone = Column(String(40), nullable=False, default="")
    email = Column(String(255), nullable=False, index=True)
    passport_or_id = Column(String(64), nullable=False)
    nationality = Column(String(64), nullable=False, default="Indian")
    date_of_birth = Column(String(20), nullable=False, default="1992-05-14")
    frequent_flyer_tier = Column(String(24), nullable=False, default="Silver")
    frequent_flyer_number = Column(String(32), nullable=False, default="BT-FF-10001")
    emergency_contact = Column(String(120), nullable=False, default="")
    preferred_language = Column(String(32), nullable=False, default="English")
    preferred_contact_method = Column(String(32), nullable=False, default="Email")
    delivery_address = Column(String(300), nullable=False)
    pnr = Column(String(16), nullable=False, index=True)
    airline = Column(String(80), nullable=False, default="Air India")
    flight_number = Column(String(20), nullable=False, index=True)
    flight_date = Column(String(20), nullable=False, default="2026-12-23")
    origin_airport = Column(String(8), nullable=False, default="AMD")
    transfer_airport = Column(String(8), nullable=True, default="DXB")
    destination_airport = Column(String(8), nullable=False, default="LHR")
    cabin_class = Column(String(32), nullable=False, default="Economy")
    seat_number = Column(String(10), nullable=False, default="14A")
    booking_status = Column(String(32), nullable=False, default="Arrived")
    remarks = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    user = relationship("User", back_populates="passenger_profile")
    bags = relationship("Bag", back_populates="passenger", cascade="all, delete-orphan")
    lost_cases = relationship("LostCase", back_populates="passenger")
    damaged_cases = relationship("DamagedCase", back_populates="passenger")
    claims = relationship("ClaimOrExpense", back_populates="passenger")
    notifications = relationship("Notification", back_populates="passenger")
    enquiries = relationship("Enquiry", back_populates="passenger", cascade="all, delete-orphan")
    uploaded_files = relationship("UploadedFile", back_populates="passenger", cascade="all, delete-orphan")
    remark_entries = relationship(
        "CustomerRemark",
        back_populates="passenger",
        order_by="CustomerRemark.created_at.desc()",
        cascade="all, delete-orphan",
    )


class CustomerRemark(Base):
    __tablename__ = "customer_remarks"

    id = Column(Integer, primary_key=True, index=True)
    passenger_id = Column(Integer, ForeignKey("passengers.id"), nullable=False, index=True)
    author_name = Column(String(120), nullable=False)
    author_role = Column(String(32), nullable=False, default="staff")  # passenger | staff
    category = Column(String(32), nullable=False, default="General")
    remark_text = Column(Text, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    passenger = relationship("Passenger", back_populates="remark_entries")


class Enquiry(Base):
    __tablename__ = "enquiries"

    id = Column(Integer, primary_key=True, index=True)
    enquiry_number = Column(String(32), unique=True, nullable=False, index=True)
    passenger_id = Column(Integer, ForeignKey("passengers.id"), nullable=False, index=True)
    subject = Column(String(160), nullable=False)
    description = Column(Text, nullable=False)
    priority = Column(String(24), nullable=False, default="Normal")  # Low, Normal, High, Urgent
    status = Column(String(24), nullable=False, default="Open")  # Open, In Progress, Resolved, Escalated
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    passenger = relationship("Passenger", back_populates="enquiries")


class UploadedFile(Base):
    __tablename__ = "uploaded_files"

    id = Column(Integer, primary_key=True, index=True)
    passenger_id = Column(Integer, ForeignKey("passengers.id"), nullable=False, index=True)
    file_kind = Column(String(40), nullable=False)  # boarding_pass, bag_tag, id_doc, receipt, damage_photo
    original_filename = Column(String(255), nullable=False)
    stored_filename = Column(String(255), nullable=False, unique=True)
    mime_type = Column(String(100), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    passenger = relationship("Passenger", back_populates="uploaded_files")
