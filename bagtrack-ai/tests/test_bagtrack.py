from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from fastapi.testclient import TestClient

from main import app
from seed import seed_database


def _login_headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": password, "turnstile_token": "XXXX.DUMMY.TOKEN.XXXX"},
    )
    assert resp.status_code == 200
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_seed_and_health():
    summary = seed_database(reset=True)
    assert summary["airports"] == 5
    assert summary["passengers"] >= 20
    assert summary["bags"] >= 40

    with TestClient(app) as client:
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.json()["montreal_limit_sdr"] == 1519.0


def test_staff_tracking_and_non_staff_blocked():
    with TestClient(app) as client:
        # Non-staff login is blocked (Sign In Only for seeded staff accounts)
        r_pax = client.post(
            "/api/auth/login",
            json={"email": "passenger@bagtrack.ai", "password": "Demo1234!", "turnstile_token": "XXXX.DUMMY.TOKEN.XXXX"},
        )
        assert r_pax.status_code == 401

        s_headers = _login_headers(client, "staff@bagtrack.ai", "Staff1234!")
        r_own = client.get("/api/bags/BT-1001/track", headers=s_headers)
        assert r_own.status_code == 200
        assert r_own.json()["last_scan"]["airport_code"] in ("AMD", "DEL", "BOM", "DXB", "LHR")


def test_tagless_lost_matching_and_montreal_damage_window():
    with TestClient(app) as client:
        staff_headers = _login_headers(client, "staff@bagtrack.ai", "Staff1234!")

        # Expired 7-day Montreal damage window should be rejected
        old_date = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
        r_dmg_old = client.post(
            "/api/cases/damaged",
            headers=staff_headers,
            json={
                "bag_tag": "BT-1001",
                "damage_type": "wheel",
                "severity": "minor",
                "purchase_value_usd": 500,
                "received_bag_at": old_date,
            },
        )
        assert r_dmg_old.status_code in (400, 404)


def test_agent_confirmation_and_staff_raw_data():
    with TestClient(app) as client:
        staff_headers = _login_headers(client, "staff@bagtrack.ai", "Staff1234!")

        # Staff workspace agent confirmation check on step 9
        r1 = client.post(
            "/api/workspace/agent",
            headers=staff_headers,
            json={"message": "Submit this file", "current_step": 9, "confirmed": False},
        )
        assert r1.status_code == 200
        assert r1.json()["requires_confirmation"] is True

        r2 = client.post(
            "/api/workspace/agent",
            headers=staff_headers,
            json={"message": "Submit this file", "current_step": 9, "confirmed": True},
        )
        assert r2.status_code == 200
        assert r2.json()["requires_confirmation"] is False

        # Staff raw data explorer
        r_raw = client.get("/api/staff/raw-data", headers=staff_headers)
        assert r_raw.status_code == 200
        raw = r_raw.json()
        assert len(raw["passengers"]) >= 20
        assert len(raw["flights"]) >= 8
        assert len(raw["customer_remarks"]) >= 20


def test_desk_pnr_verification_private_uploads_and_staff_pin():
    with TestClient(app) as client:
        # Wrong last name fails
        r_bad = client.post("/api/desk/verify", json={"pnr": "BT1001", "last_name": "Wrong"})
        assert r_bad.status_code == 401

        # Valid PNR + last name verifies and hides staff remarks
        r_ok = client.post("/api/desk/verify", json={"pnr": "BT1001", "last_name": "Patel"})
        assert r_ok.status_code == 200
        state = r_ok.json()
        assert state["verified"] is True
        assert state["staff_remarks"] == []

        # Create enquiry
        r_enq = client.post(
            "/api/desk/enquiries",
            json={"subject": "Need hotel delivery", "description": "Deliver to Taj Hotel", "priority": "High"},
        )
        assert r_enq.status_code == 201
        assert r_enq.json()["enquiry_number"].startswith("ENQ-")

        # Reject non-image/non-PDF upload
        r_bad_file = client.post(
            "/api/desk/files",
            data={"file_kind": "receipt"},
            files={"file": ("script.txt", b"hello", "text/plain")},
        )
        assert r_bad_file.status_code == 400

        # Allow PDF upload privately
        r_pdf = client.post(
            "/api/desk/files",
            data={"file_kind": "boarding_pass"},
            files={"file": ("bp.pdf", b"%PDF-1.4 demo", "application/pdf")},
        )
        assert r_pdf.status_code == 201

        # Staff PIN page protection
        assert client.get("/api/desk/staff/overview").status_code == 401
        assert client.post("/api/desk/staff/pin-login", json={"pin": "2468"}).status_code == 200
        assert client.get("/api/desk/staff/overview").status_code == 200


def test_signin_only_and_9_page_workspace_validations():
    with TestClient(app) as client:
        # Sign up route must be removed
        r_reg = client.post("/api/auth/register", json={"email": "x@y.com", "password": "Password1", "full_name": "X"})
        assert r_reg.status_code in (404, 405)

        # Sign in as seeded staff
        staff_headers = _login_headers(client, "staff@bagtrack.ai", "Staff1234!")

        # Customer step validation (rejects bad email & missing last name)
        r_bad_cust = client.put(
            "/api/workspace/step/3",
            headers=staff_headers,
            json={"data": {"first_name": "Aarav", "middle_name": "", "last_name": "", "phone": "123", "email": "bad", "preferred_language": "English"}},
        )
        assert r_bad_cust.status_code == 422

        # Valid 3-part customer name succeeds
        r_ok_cust = client.put(
            "/api/workspace/step/3",
            headers=staff_headers,
            json={"data": {"first_name": "Aarav", "middle_name": "K.", "last_name": "Patel", "phone": "+91-9825010001", "email": "aarav.patel@example.com", "preferred_language": "English"}},
        )
        assert r_ok_cust.status_code == 200

        # Delivery validation: hotel until < from fails, hold past date fails
        r_bad_hotel = client.put(
            "/api/workspace/step/6",
            headers=staff_headers,
            json={"data": {"delivery_mode": "temporary", "delivery_data": {"temporary": {
                "temp_type": "Hotel", "hotel_name": "Taj", "staying_from": "2027-02-10", "staying_until": "2027-02-05",
                "reservation_name": "Aarav Patel", "phone": "+91-9825010001", "address": "1 MG", "city": "Mumbai",
                "state": "MH", "postal_code": "400001", "country": "India"
            }}}},
        )
        assert r_bad_hotel.status_code == 422

        r_bad_hold = client.put(
            "/api/workspace/step/6",
            headers=staff_headers,
            json={"data": {"delivery_mode": "hold", "delivery_data": {"hold": {
                "airport": "AMD", "collection_date": "2020-01-01", "collection_time": "10:00",
                "collector_name": "Aarav Patel", "phone": "+91-9825010001", "id_type": "Passport"
            }}}},
        )
        assert r_bad_hold.status_code == 422

        # Valid Home delivery succeeds
        r_ok_home = client.put(
            "/api/workspace/step/6",
            headers=staff_headers,
            json={"data": {"delivery_mode": "home", "delivery_data": {"home": {
                "line1": "11B Emerald", "line2": "Navrangpura", "line3": "CG Road",
                "city": "Ahmedabad", "state": "Gujarat", "postal_code": "380009", "country": "India"
            }}, "delivery_instructions": "Call before arrival"}},
        )
        assert r_ok_home.status_code == 200


def test_all_locales_have_exact_same_keys_and_rtl():
    locales_dir = Path(__file__).resolve().parent.parent / "locales"
    en_keys = set(json.loads((locales_dir / "en.json").read_text(encoding="utf-8")).keys())
    for code in ("hi", "gu", "es", "fr", "ar"):
        keys = set(json.loads((locales_dir / f"{code}.json").read_text(encoding="utf-8")).keys())
        assert keys == en_keys, f"Key mismatch in {code}.json: missing={en_keys - keys}, extra={keys - en_keys}"

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        for code in ("en", "hi", "gu", "es", "fr", "ar"):
            r = client.get(f"/api/workspace/i18n/{code}")
            assert r.status_code == 200
            assert r.json()["dir"] == ("rtl" if code == "ar" else "ltr")


def test_full_9_step_flow_and_all_delivery_options():
    with TestClient(app) as client:
        staff_headers = _login_headers(client, "staff@bagtrack.ai", "Staff1234!")
        future_date = (datetime.now(timezone.utc) + timedelta(days=5)).strftime("%Y-%m-%d")

        assert client.put("/api/workspace/step/1", headers=staff_headers, json={"data": {
            "file_reference": "BT-FILE-1001", "case_type": "Lost", "priority": "High",
            "intake_airport": "DXB", "montreal_deadline": future_date,
        }}).status_code == 200

        assert client.post("/api/workspace/remarks", headers=staff_headers, json={
            "author_role": "passenger", "remark_text": "Handle carefully",
        }).status_code == 200

        assert client.put("/api/workspace/step/3", headers=staff_headers, json={"data": {
            "first_name": "Aarav", "middle_name": "K.", "last_name": "Patel",
            "phone": "+91-9825010001", "email": "aarav.patel@example.com", "preferred_language": "hi",
        }}).status_code == 200

        assert client.put("/api/workspace/step/4", headers=staff_headers, json={"data": {
            "pnr": "BT1001", "airline": "Air India", "flight_number": "AI-101",
            "flight_date": future_date, "origin_airport": "AMD", "destination_airport": "LHR",
            "transit_airport": "DXB", "seat_number": "11B",
        }}).status_code == 200

        assert client.put("/api/workspace/step/5", headers=staff_headers, json={"data": {
            "bag_tag": "BT-1001", "bag_type": "Hard-shell", "bag_color": "Navy",
            "bag_size": "Large", "bag_brand": "Samsonite", "weight_kg": 21.5,
            "value_usd": 650, "issue_type": "Lost", "contents": "Clothes",
        }}).status_code == 200

        # Test all remaining delivery modes: forward, hold, tba
        assert client.put("/api/workspace/step/6", headers=staff_headers, json={"data": {
            "delivery_mode": "forward",
            "delivery_data": {"forward": {"station": "LHR", "flight_number": "BA-198", "date": future_date}},
        }}).status_code == 200

        assert client.put("/api/workspace/step/6", headers=staff_headers, json={"data": {
            "delivery_mode": "hold",
            "delivery_data": {"hold": {
                "airport": "LHR", "collection_date": future_date, "collection_time": "14:00",
                "collector_name": "Aarav Patel", "phone": "+91-9825010001", "id_type": "Passport",
            }},
        }}).status_code == 200

        assert client.put("/api/workspace/step/6", headers=staff_headers, json={"data": {
            "delivery_mode": "tba",
            "delivery_data": {"tba": {"follow_up_date": future_date, "note": "Passenger travelling"}},
        }}).status_code == 200

        assert client.put("/api/workspace/step/7", headers=staff_headers, json={"data": {
            "interim_expense_usd": 80, "courier_cost_usd": 0,
            "resolution_option": "Courier Delivery", "compensation_usd": 80,
        }}).status_code == 200

        sub = client.post("/api/workspace/submit", headers=staff_headers)
        assert sub.status_code == 200
        assert sub.json()["is_submitted"] is True


def test_turnstile_captcha_refresh_rotation_and_admin_dashboard():
    from admin_app import admin_app

    with TestClient(app) as client:
        # CAPTCHA failure must be rejected
        r_cap_fail = client.post(
            "/api/auth/login",
            json={"email": "staff@bagtrack.ai", "password": "Staff1234!", "turnstile_token": "FAIL"},
        )
        assert r_cap_fail.status_code == 400

        # Valid login issues access, refresh, and csrf cookies
        r_ok = client.post(
            "/api/auth/login",
            json={"email": "staff@bagtrack.ai", "password": "Staff1234!", "turnstile_token": "XXXX.DUMMY.TOKEN.XXXX"},
        )
        assert r_ok.status_code == 200
        csrf = client.cookies.get("bagbeacon_csrf")
        assert csrf

        # Refresh without CSRF fails
        assert client.post("/api/auth/refresh").status_code == 403

        # Refresh with CSRF succeeds & rotates token
        r_ref = client.post("/api/auth/refresh", headers={"X-CSRF-Token": csrf})
        assert r_ref.status_code == 200
        assert r_ref.json()["refreshed"] is True

        # Draft auto-save works
        r_draft = client.put("/api/workspace/draft/3", json={"data": {"middle_name": "K."}})
        assert r_draft.status_code == 200

        # Logout revokes refresh token
        assert client.post("/api/auth/logout").status_code == 200

    # Separate Admin Dashboard (port 8001 app) hides private fields
    with TestClient(admin_app) as adm:
        assert adm.get("/api/admin/records").status_code == 401
        assert adm.post("/api/admin/login", json={"email": "admin@bagbeacon.app", "password": "Admin1234!"}).status_code == 200
        recs = adm.get("/api/admin/records").json()
        assert len(recs) >= 1
        first = recs[0]
        assert "file_reference" in first and "customer_name" in first and "pnr" in first
        assert "passport_or_id" not in first and "email" not in first and "phone" not in first


def test_v2_station_three_file_types_damage_postal_and_soft_delete():
    with TestClient(app) as client:
        # Staff sign in via cookie endpoint (no signup allowed)
        r_login = client.post(
            "/api/auth/login",
            json={
                "email": "staff@bagtrack.ai",
                "password": "Staff1234!",
                "turnstile_token": "test-pass",
            },
        )
        assert r_login.status_code == 200
        csrf = client.cookies.get("bagbeacon_csrf")
        assert csrf

        # Catalog check: 8 airlines, 4 job roles, damage locations & types
        cat = client.get("/api/files/catalog").json()
        assert len(cat["airline_flights"]) == 8
        assert "Baggage Agent" in cat["job_roles"]
        assert "Left to right" in cat["damage_locations"]
        assert "Torn fabric" in cat["damage_types"]

        # Create all 3 file types
        r_del = client.post(
            "/api/files",
            headers={"X-CSRF-Token": csrf},
            json={"file_type": "delivery", "station_code": "AMD", "job_role": "Baggage Agent", "timeframe_mode": "2h"},
        )
        r_dmg = client.post(
            "/api/files",
            headers={"X-CSRF-Token": csrf},
            json={"file_type": "damaged", "station_code": "LHR", "job_role": "Supervisor", "timeframe_mode": "6h"},
        )
        r_mis = client.post(
            "/api/files",
            headers={"X-CSRF-Token": csrf},
            json={"file_type": "missing", "station_code": "DXB", "job_role": "Central Tracing", "timeframe_mode": "tomorrow"},
        )
        assert r_del.status_code == 201
        assert r_dmg.status_code == 201
        assert r_mis.status_code == 201

        del_file = r_del.json()
        dmg_file = r_dmg.json()
        mis_file = r_mis.json()

        assert [s["key"] for s in del_file["steps"]] == ["file", "customer", "flight", "bag", "delivery", "remarks"]
        assert [s["key"] for s in dmg_file["steps"]] == ["file", "customer", "home_address", "flight", "bag", "damage", "delivery", "remarks"]
        assert [s["key"] for s in mis_file["steps"]] == ["file", "customer", "flight", "bag", "delivery", "remarks"]

        # Home address postal code validation for India (must be 6 digits)
        r_bad_postal = client.put(
            f"/api/files/{dmg_file['id']}/step/home_address",
            headers={"X-CSRF-Token": csrf},
            json={
                "data": {
                    "home_address": {
                        "flat": "402",
                        "society": "Greenwood",
                        "area": "Satellite",
                        "city": "Ahmedabad",
                        "state": "Gujarat",
                        "country": "India",
                        "postal_code": "ABC",
                    }
                }
            },
        )
        assert r_bad_postal.status_code == 422
        assert "home_addr.postal_code" in r_bad_postal.json()["detail"]["errors"]

        r_good_postal = client.put(
            f"/api/files/{dmg_file['id']}/step/home_address",
            headers={"X-CSRF-Token": csrf},
            json={
                "data": {
                    "home_address": {
                        "flat": "402",
                        "society": "Greenwood",
                        "area": "Satellite",
                        "city": "Ahmedabad",
                        "state": "Gujarat",
                        "country": "India",
                        "postal_code": "380015",
                    }
                }
            },
        )
        assert r_good_postal.status_code == 200

        # Multi-damage entries on damaged bag
        r_dmg_save = client.put(
            f"/api/files/{dmg_file['id']}/step/damage",
            headers={"X-CSRF-Token": csrf},
            json={
                "data": {
                    "damage_items": [
                        {"location": "Top", "damage_type": "Handle", "notes": "Cracked top grip"},
                        {"location": "Left to right", "damage_type": "Zip", "notes": "Slider missing"},
                    ]
                }
            },
        )
        assert r_dmg_save.status_code == 200
        assert len(r_dmg_save.json()["damage_items"]) == 2
        assert len(r_dmg_save.json()["history"]) >= 2

        # Agent fills current page from chat and gates submit/delete behind confirmation
        r_ag_fill = client.post(
            f"/api/files/{mis_file['id']}/agent",
            headers={"X-CSRF-Token": csrf},
            json={"message": "email is priya.patel@example.com", "current_step": "customer", "confirmed": False},
        )
        assert r_ag_fill.status_code == 200
        assert r_ag_fill.json()["file"]["email"] == "priya.patel@example.com"

        r_ag_ask = client.post(
            f"/api/files/{mis_file['id']}/agent",
            headers={"X-CSRF-Token": csrf},
            json={"message": "Submit this file", "current_step": "remarks", "confirmed": False},
        )
        assert r_ag_ask.status_code == 200
        assert r_ag_ask.json()["requires_confirmation"] is True
        assert client.get(f"/api/files/{mis_file['id']}").json()["is_submitted"] is False

        r_ag_confirm = client.post(
            f"/api/files/{mis_file['id']}/agent",
            headers={"X-CSRF-Token": csrf},
            json={"message": "Submit this file", "current_step": "remarks", "confirmed": True},
        )
        assert r_ag_confirm.status_code == 200
        assert r_ag_confirm.json()["requires_confirmation"] is False
        assert r_ag_confirm.json()["file"]["is_submitted"] is True

        # Soft delete hides from list
        r_soft = client.delete(f"/api/files/{del_file['id']}", headers={"X-CSRF-Token": csrf})
        assert r_soft.status_code == 200
        active_ids = [f["id"] for f in client.get("/api/files").json()]
        assert del_file["id"] not in active_ids


def test_cookies_path_and_all_three_file_types_full_flow():
    with TestClient(app) as client:
        r_login = client.post(
            "/api/auth/login",
            json={
                "email": "staff@bagtrack.ai",
                "password": "Staff1234!",
                "turnstile_token": "test-pass",
            },
        )
        assert r_login.status_code == 200

        # Verify Set-Cookie headers for access_token (15m) and refresh_token (7d) both with Path=/, HttpOnly, SameSite=lax
        set_cookies = r_login.headers.get_list("set-cookie")
        acc_hdr = next((h for h in set_cookies if h.startswith("access_token=")), "")
        ref_hdr = next((h for h in set_cookies if h.startswith("refresh_token=")), "")
        assert "HttpOnly" in acc_hdr and "Path=/" in acc_hdr and "Max-Age=900" in acc_hdr and "SameSite=lax" in acc_hdr
        assert "HttpOnly" in ref_hdr and "Path=/" in ref_hdr and "Max-Age=604800" in ref_hdr and "SameSite=lax" in ref_hdr

        csrf = client.cookies.get("bagbeacon_csrf")
        before_count = len(client.get("/api/files").json())

        # Deferred DB creation: opening /case/new/<type>/file must NOT create a DB row
        for ft in ("delivery", "damaged", "missing"):
            r_new = client.get(f"/case/new/{ft}/file")
            assert r_new.status_code == 200
        assert len(client.get("/api/files").json()) == before_count

        # Walk File info -> Remarks for all 3 file types with type-specific fields
        type_payloads = {
            "delivery": {
                "bag": {"bag_tag": "BT-2001", "bag_type": "Hard-shell", "bag_color": "Black", "bag_size": "Medium", "bag_brand": "Samsonite", "value_usd": 350},
                "delivery": {
                    "delivery_mode": "home",
                    "delivery_data": {"home": {"flat": "10", "society": "Palm", "area": "CG Rd", "city": "Ahmedabad", "state": "Gujarat", "country": "India", "postal_code": "380009"}},
                    "delivery_instructions": "Ring bell",
                    "type_specific": {"delivery_order_number": "DO-901", "courier": "BlueDart", "delivery_date": "2027-01-10", "delivery_time_window": "09:00-12:00", "delivery_status": "Scheduled"},
                },
            },
            "damaged": {
                "bag": {"bag_tag": "BT-2002", "bag_type": "Soft-shell", "bag_color": "Navy", "bag_size": "Large", "bag_brand": "Tumi", "value_usd": 650},
                "damage": {
                    "date_received": "2026-12-23",
                    "value_usd": 650,
                    "damage_items": [{"location": "Top", "damage_type": "Handle", "notes": "Broken"}],
                    "type_specific": {"resolution_choice": "Repair", "damage_photos": "handle.jpg"},
                },
                "delivery": {
                    "delivery_mode": "tba",
                    "delivery_data": {"tba": {"follow_up_date": "2027-01-12", "note": "Call passenger"}},
                },
            },
            "missing": {
                "bag": {
                    "bag_tag": "BT-2003", "bag_type": "Hard-shell", "bag_color": "Red", "bag_size": "Medium", "bag_brand": "Rimowa", "value_usd": 900,
                    "contents": "Suits, shoes, charger",
                    "type_specific": {"last_seen_airport": "DXB", "distinctive_marks": "Yellow ribbon", "temporary_address": "Taj Hotel", "essential_expenses_usd": 120},
                },
                "delivery": {
                    "delivery_mode": "forward",
                    "delivery_data": {"forward": {"station": "BOM", "flight_number": "AI-101", "date": "2027-01-11"}},
                },
            },
        }

        for idx, (ft, extra) in enumerate(type_payloads.items(), start=1):
            created = client.post(
                "/api/files",
                headers={"X-CSRF-Token": csrf},
                json={"file_type": ft, "station_code": "AMD", "job_role": "Baggage Agent", "timeframe_mode": "2h"},
            ).json()
            fid = created["id"]
            assert client.put(f"/api/files/{fid}/step/file", headers={"X-CSRF-Token": csrf}, json={"data": {"file_reference": f"BB-E2E-{idx}", "priority": "High", "intake_airport": "AMD"}}).status_code == 200
            assert client.put(f"/api/files/{fid}/step/customer", headers={"X-CSRF-Token": csrf}, json={"data": {"first_name": "Asha", "middle_name": "", "last_name": "Patel", "phone_country_code": "+91", "phone": "9825011223", "email": "asha@example.com"}}).status_code == 200
            if ft == "damaged":
                assert client.put(f"/api/files/{fid}/step/home_address", headers={"X-CSRF-Token": csrf}, json={"data": {"home_address": {"flat": "12", "society": "Oak", "area": "Main", "city": "Ahmedabad", "state": "Gujarat", "country": "India", "postal_code": "380015"}}}).status_code == 200
            assert client.put(f"/api/files/{fid}/step/flight", headers={"X-CSRF-Token": csrf}, json={"data": {"pnr": "AB12CD", "airline": "IndiGo", "flight_number": "6E-142", "flight_date": "2026-12-24", "origin_airport": "AMD", "destination_airport": "LHR"}}).status_code == 200
            assert client.put(f"/api/files/{fid}/step/bag", headers={"X-CSRF-Token": csrf}, json={"data": extra["bag"]}).status_code == 200
            if ft == "damaged":
                assert client.put(f"/api/files/{fid}/step/damage", headers={"X-CSRF-Token": csrf}, json={"data": extra["damage"]}).status_code == 200
            r_del = client.put(f"/api/files/{fid}/step/delivery", headers={"X-CSRF-Token": csrf}, json={"data": extra["delivery"]})
            assert r_del.status_code == 200
            assert client.post(f"/api/files/{fid}/remarks", headers={"X-CSRF-Token": csrf}, json={"role": "staff", "text": "Verified at desk"}).status_code == 200
            assert client.post(f"/api/files/{fid}/submit", headers={"X-CSRF-Token": csrf}).status_code == 200

        # Refresh rotates token, logout clears both cookies & revokes refresh token
        r_ref = client.post("/api/auth/refresh", headers={"X-CSRF-Token": csrf})
        assert r_ref.status_code == 200
        old_refresh = client.cookies.get("refresh_token")
        r_out = client.post("/api/auth/logout")
        assert r_out.status_code == 200
        out_cookies = r_out.headers.get_list("set-cookie")
        assert any(c.startswith("access_token=") and "Max-Age=0" in c for c in out_cookies)
        assert any(c.startswith("refresh_token=") and "Max-Age=0" in c for c in out_cookies)
        assert client.post("/api/auth/refresh", headers={"X-CSRF-Token": csrf}).status_code in (401, 403)
