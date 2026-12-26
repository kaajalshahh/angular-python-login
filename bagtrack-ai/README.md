# SkyCare Baggage — Airline Lost & Damaged Luggage System

Full-stack airline baggage operations and passenger self-service platform built with **FastAPI**, **SQLAlchemy**, **SQLite**, **Jinja2**, **Tailwind CSS**, **Leaflet (OpenStreetMap)**, **WebSockets**, and a **10-tool AI Agent** (Gemini API + rule-based fallback).

## Key Features
- **JWT Auth & RBAC:** `Passenger` and `Airline Staff` roles (`HttpOnly` cookie + Bearer token).
- **Rich Customer, Flight & Remarks Data:** 5 airports (`AMD`, `DEL`, `BOM`, `DXB`, `LHR`), 8 flights, 20 passengers (passport, frequent flyer tier, cabin/seat, emergency contact, delivery address), 26+ staff remarks, and 40 bags.
- **Lost Luggage & Tagless Matching:** Scan timeline (`check-in → security → loaded → transfer → unloaded → belt`), missed-airport detection, color/brand/size/description match scoring with staff confirmation, and 5 return options (Courier, Next Flight, Airport Pickup, Interim Expense, 21-Day Lost Compensation).
- **Damaged Luggage & Montreal Convention Rules:** 7-day damage window, 21-day delay window, 1,519 SDR liability cap (configurable in `config.py` / `.env`), severity/value recommendation engine, and 4-stage repair tracker (`Picked Up → Repairing → Ready → Returned`).
- **Live Map & WebSocket Simulator:** Leaflet + OpenStreetMap hub markers, scan route polyline, and real-time bag movement across `AMD`, `DEL`, `BOM`, `DXB`, and `LHR`.
- **AI Agent (10 Tools):** `get_passenger`, `track_bag`, `search_found_bags`, `create_case`, `get_return_options`, `book_courier`, `create_repair_ticket`, `estimate_compensation`, `send_notification`, `escalate_to_staff` — with booking confirmation prompts, strict passenger isolation, and staff action logs.
- **Raw Data Explorer:** Staff page (`/staff/raw-data`) to inspect and download `bagtrack-raw-data.json`.

---

## Setup & Run

```powershell
cd skycare-baggage
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe seed.py
.\.venv\Scripts\uvicorn.exe main:app --host 127.0.0.1 --port 8010
```

Open **http://127.0.0.1:8010/** (Swagger API docs: **http://127.0.0.1:8010/docs**).

*(Optional: set `GEMINI_API_KEY` in `.env` to enable Gemini tool-calling; leave blank to use the built-in rule-based fallback.)*

---

## Demo Accounts
- **Passenger:** `passenger@bagtrack.ai` / `Demo1234!` (owns lost bag `BT-1001`)
- **Airline Staff:** `staff@bagtrack.ai` / `Staff1234!`

## 2-Minute Demo Script
1. Open `/login` and click **Demo Passenger** → **Sign In**.
2. On **Live Tracking** (`/tracking`), inspect `BT-1001` at `DXB` and click **Simulate Next Hop** to watch WebSocket + Leaflet map updates.
3. Open **AI Agent** (`/agent`), click **Track BT-1001**, then **Book Courier** (notice confirmation prompt) → click **Confirm & Proceed**.
4. Open **Report Lost** (`/report-lost`) and submit a tagless Red American Tourister Large bag to see candidate match scoring.
5. Log out, click **Demo Airline Staff** → **Sign In**, and open:
   - **Staff Dashboard** (`/staff/dashboard`) to approve claims/matches, view Chart.js analytics, and inspect the **AI Agent Action Log**.
   - **Customers** (`/staff/customers`) to search the 20 passengers, view flight details, and add **Staff Remarks**.
   - **Raw Data** (`/staff/raw-data`) to inspect/download raw JSON for all 11 tables.

## Run Tests
```powershell
cd skycare-baggage
.\.venv\Scripts\python.exe -m pytest -v
```

---

## Deploy to Render with PostgreSQL (Public Live Link)
This repository includes `render.yaml` (Render Blueprint) and `psycopg2-binary` for PostgreSQL:
1. Push `skycare-baggage/` to a new GitHub repository.
2. In **Render Dashboard** (https://dashboard.render.com/), click **New + → Blueprint**.
3. Connect your GitHub repository and select `render.yaml`.
4. Render will automatically provision **bagtrack-db (PostgreSQL)** and **skycare-baggage (Web Service)**, inject `DATABASE_URL` and `JWT_SECRET`, seed the database on startup, and give you a public `https://skycare-baggage.onrender.com` URL.
5. *(Optional)* Add `GEMINI_API_KEY` in the Render service's **Environment** tab to enable Gemini tool calling.
