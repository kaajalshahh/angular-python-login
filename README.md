# Angular + FastAPI Login & Signup

Basic full-stack authentication app with:
- **Backend (`backend/`)**: Python, FastAPI, SQLite, `bcrypt`, and `PyJWT`
- **Frontend (`frontend/`)**: Angular 19 (standalone components, reactive forms, route guards, HTTP interceptor)

## Run the Backend (FastAPI)

From `backend/`:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

- API base URL: `http://localhost:8000`
- Interactive Swagger docs: `http://localhost:8000/docs`
- Optional env vars: `JWT_SECRET` (defaults to a dev secret), `JWT_EXPIRE_HOURS` (defaults to `24`)

## Run the Frontend (Angular)

Requires Node.js (v18.19+ or v20.11+). From `frontend/`:

```powershell
npm install
npm start
```

- App URL: `http://localhost:4200`

## API Endpoints

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/health` | No | Health check |
| `POST` | `/api/auth/signup` | No | Create user (`name`, `email`, `password`) and return JWT |
| `POST` | `/api/auth/login` | No | Verify credentials (`email`, `password`) and return JWT |
| `GET` | `/api/auth/me` | Bearer JWT | Return current authenticated user |
