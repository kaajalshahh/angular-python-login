import re
from pydantic import BaseModel, EmailStr, Field, field_validator


class CaptchaResponse(BaseModel):
    captcha_id: str
    image_data_url: str


class SignupRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    captcha_id: str = Field(..., min_length=1)
    captcha_answer: str = Field(..., min_length=1, max_length=16)

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, value: str) -> str:
        if not re.search(r"[A-Z]", value):
            raise ValueError("Password must include at least one uppercase letter.")
        if not re.search(r"[a-z]", value):
            raise ValueError("Password must include at least one lowercase letter.")
        if not re.search(r"\d", value):
            raise ValueError("Password must include at least one digit.")
        if not re.search(r"[^A-Za-z0-9]", value):
            raise ValueError("Password must include at least one special character.")
        return value


class SignupResponse(BaseModel):
    message: str
    verification_required: bool = True
    dev_verification_code: str | None = None


class VerifyEmailRequest(BaseModel):
    email: EmailStr
    code: str = Field(..., min_length=6, max_length=6)


class ResendVerificationRequest(BaseModel):
    email: EmailStr
    captcha_id: str = Field(..., min_length=1)
    captcha_answer: str = Field(..., min_length=1, max_length=16)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)
    captcha_id: str = Field(..., min_length=1)
    captcha_answer: str = Field(..., min_length=1, max_length=16)


class UserResponse(BaseModel):
    id: int
    name: str
    email: EmailStr
    is_verified: bool = True
    login_count: int = 0
    last_login_at: str | None = None
    created_at: str


class LoginHistoryItem(BaseModel):
    ip_address: str
    logged_in_at: str


class DashboardResponse(BaseModel):
    user: UserResponse
    total_users: int
    recent_logins: list[LoginHistoryItem]


class AuthResponse(BaseModel):
    user: UserResponse
