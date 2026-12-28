# Angular + FastAPI Login & Signup

Full-stack authentication app with:
- **Backend (`backend/`)**: Python, FastAPI, SQLite, `bcrypt`, `PyJWT`, CAPTCHA, email verification, CSRF protection, and rate limiting
- **Frontend (`frontend/`)**: Angular 19 (standalone components, reactive forms, route guards, HTTP interceptor, dev proxy)

## Quick Start (Recommended)

From the project root (`c:\Users\KAJAL SHAH\Desktop\angular-python-login`), run:

```powershell
.\start.ps1
```

*(If PowerShell blocks script execution, run `powershell -ExecutionPolicy Bypass -File .\start.ps1`.)*

This creates `.venv` / installs dependencies if needed and launches both HTTP servers in separate persistent windows.

Then open **`http://localhost:4200`** in your browser.

> Angular proxies `/api` requests to `http://127.0.0.1:8000` via [proxy.conf.json](frontend/proxy.conf.json), so cookies and CSRF tokens work on the same origin (`http://localhost:4200`).

## Manual Start

### 1. Run the Backend (FastAPI over HTTP)

From `backend/`:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

- API base URL: `http://127.0.0.1:8000`
- Interactive Swagger docs: `http://127.0.0.1:8000/docs`
- Health check: `http://127.0.0.1:8000/api/health`
- Optional env vars: `JWT_SECRET`, `ACCESS_TOKEN_MINUTES` (default `15`), `REFRESH_TOKEN_DAYS` (default `7`), `COOKIE_SECURE` (default `false` for local HTTP — set to `true` in production with HTTPS)

### 2. Run the Frontend (Angular over HTTP)

Requires Node.js (v18.19+ or v20.11+). From `frontend/`:

```powershell
npm install
npm start
```

- App URL: **`http://localhost:4200`**

## API Endpoints

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/health` | No | Health check |
| `GET` | `/api/auth/captcha` | No | Generate CAPTCHA SVG challenge |
| `POST` | `/api/auth/signup` | No | Create account and send 6-digit verification code |
| `POST` | `/api/auth/verify-email` | No | Verify email code and start session |
| `POST` | `/api/auth/resend-verification` | No | Resend 6-digit verification code |
| `POST` | `/api/auth/login` | No | Verify credentials + CAPTCHA and set HttpOnly cookies |
| `POST` | `/api/auth/refresh` | Refresh cookie + CSRF | Rotate session cookies |
| `POST` | `/api/auth/logout` | Refresh cookie + CSRF | Revoke refresh token and clear cookies |
| `GET` | `/api/auth/me` | Access cookie / Bearer JWT | Return current authenticated user |
| `GET` | `/api/auth/dashboard` | Access cookie / Bearer JWT | Return user stats and recent login history |
