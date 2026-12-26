from services.montreal_service import cap_at_montreal_limit


def recommend_damage_resolution(
    damage_type: str,
    severity: str,
    purchase_value_usd: float,
) -> dict:
    """Recommend repair, replacement, voucher, or cash based on severity & bag value."""
    if severity == "minor" and damage_type in ("wheel", "handle", "zip", "lock"):
        recommended = "repair"
        rationale = (
            f"Minor {damage_type} damage is eligible for free partner-shop repair "
            "with doorstep pickup & return."
        )
        est_value = 0.0
    elif severity == "moderate" and purchase_value_usd >= 400:
        recommended = "repair"
        rationale = (
            f"High-value bag (${purchase_value_usd:.0f}) with moderate {damage_type} damage: "
            "partner repair preserves original luggage; travel voucher also available."
        )
        est_value = round(purchase_value_usd * 0.45, 2)
    elif severity == "severe" or damage_type in ("shell", "torn_fabric"):
        if purchase_value_usd <= 500:
            recommended = "replacement"
            rationale = (
                f"Severe {damage_type} damage on a ${purchase_value_usd:.0f} bag: "
                "new replacement bag recommended (subject to staff approval)."
            )
        else:
            recommended = "cash"
            rationale = (
                f"Severe {damage_type} damage on a ${purchase_value_usd:.0f} bag: "
                "cash compensation up to Montreal Convention limit (1,519 SDR) recommended."
            )
        est_value = purchase_value_usd
    else:
        recommended = "voucher"
        rationale = "Travel voucher (110% of estimated repair value) recommended."
        est_value = round(purchase_value_usd * 0.5, 2)

    capped_usd, capped_sdr, was_capped = cap_at_montreal_limit(est_value)
    return {
        "recommended_option": recommended,
        "rationale": rationale,
        "estimated_compensation_usd": capped_usd,
        "estimated_compensation_sdr": capped_sdr,
        "capped_by_montreal": was_capped,
        "options": [
            {"id": "repair", "label": "Free Partner Shop Repair (Pickup & Drop)", "cost_usd": 0.0},
            {"id": "replacement", "label": "Replacement Bag (Staff Approval)", "value_usd": capped_usd},
            {"id": "voucher", "label": "Airline Travel Voucher (+10% Bonus)", "value_usd": round(min(capped_usd * 1.1, cap_at_montreal_limit(999999)[0]), 2)},
            {"id": "cash", "label": "Cash Compensation (Staff Approval)", "value_usd": capped_usd, "value_sdr": capped_sdr},
        ],
    }
