from datetime import datetime
from typing import Literal, Optional
from pydantic import BaseModel, EmailStr, Field


class RegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(..., min_length=6, max_length=128)
    role: Literal["passenger", "staff"] = "passenger"
    phone: str = "+91-9000000000"
    passport_or_id: str = "P0000000"
    delivery_address: str = "Pending address"
    pnr: str = "BT9999"
    flight_number: str = "AI-101"


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1)
    turnstile_token: str = Field(default="")


class PassengerUpdateRequest(BaseModel):
    full_name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[EmailStr] = None
    passport_or_id: Optional[str] = None
    nationality: Optional[str] = None
    date_of_birth: Optional[str] = None
    frequent_flyer_tier: Optional[str] = None
    frequent_flyer_number: Optional[str] = None
    emergency_contact: Optional[str] = None
    preferred_language: Optional[str] = None
    delivery_address: Optional[str] = None
    pnr: Optional[str] = None
    flight_number: Optional[str] = None
    origin_airport: Optional[str] = None
    transfer_airport: Optional[str] = None
    destination_airport: Optional[str] = None
    cabin_class: Optional[str] = None
    seat_number: Optional[str] = None
    booking_status: Optional[str] = None
    remarks: Optional[str] = None


class RemarkCreateRequest(BaseModel):
    category: Literal["General", "VIP", "Baggage", "Customs", "Escalation"] = "General"
    remark_text: str = Field(..., min_length=2, max_length=1000)


class LostCaseCreateRequest(BaseModel):
    bag_tag: Optional[str] = None
    color: str = Field(..., min_length=2, max_length=40)
    size: Literal["Cabin", "Medium", "Large", "Oversized"] = "Medium"
    brand: str = Field(..., min_length=2, max_length=64)
    contents_summary: str = Field(default="", max_length=500)
    photo_url: str = ""
    estimated_value_usd: float = Field(default=400.0, gt=0)
    missed_or_last_airport: str = "AMD"


class ReturnOptionSelectRequest(BaseModel):
    option: Literal[
        "courier",
        "next_flight",
        "airport_pickup",
        "interim_expense",
        "lost_compensation",
    ]
    delivery_address: Optional[str] = None
    expense_amount_usd: Optional[float] = Field(default=None, gt=0)
    receipt_notes: str = ""


class DamagedCaseCreateRequest(BaseModel):
    bag_tag: str = Field(..., min_length=3, max_length=32)
    damage_type: Literal["wheel", "handle", "zip", "lock", "shell", "torn_fabric"]
    severity: Literal["minor", "moderate", "severe"] = "moderate"
    purchase_value_usd: float = Field(..., gt=0)
    description: str = Field(default="", max_length=1000)
    photos: list[str] = Field(default_factory=list)
    received_bag_at: Optional[datetime] = None
    selected_option: Optional[Literal["repair", "replacement", "voucher", "cash"]] = None


class RepairStatusUpdateRequest(BaseModel):
    repair_status: Literal["Picked Up", "Repairing", "Ready", "Returned"]


class ApprovalDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]


class AgentChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    session_id: str = "default-session"
    confirmed: bool = False
