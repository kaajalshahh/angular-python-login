import json
from sqlalchemy.orm import Session

from models import Bag, FoundBagMatch, LostCase


def compute_match_score(lost_bag: Bag, found_bag: Bag) -> tuple[float, list[str]]:
    score = 0.0
    reasons: list[str] = []

    if lost_bag.color.strip().lower() == found_bag.color.strip().lower():
        score += 35.0
        reasons.append(f"Exact color match ({found_bag.color})")

    if lost_bag.brand.strip().lower() == found_bag.brand.strip().lower():
        score += 30.0
        reasons.append(f"Exact brand match ({found_bag.brand})")

    if lost_bag.size.strip().lower() == found_bag.size.strip().lower():
        score += 20.0
        reasons.append(f"Exact size match ({found_bag.size})")

    lost_words = {
        w.strip(".,()").lower()
        for w in (lost_bag.contents_summary or "").split()
        if len(w) > 3
    }
    found_words = {
        w.strip(".,()").lower()
        for w in (found_bag.contents_summary or "").split()
        if len(w) > 3
    }
    overlap = lost_words & found_words
    if overlap:
        bonus = min(15.0, len(overlap) * 5.0)
        score += bonus
        reasons.append(f"Description keywords matched: {', '.join(sorted(overlap)[:4])}")

    return round(min(score, 100.0), 1), reasons


def find_and_store_matches(db: Session, lost_case: LostCase) -> list[FoundBagMatch]:
    lost_bag = db.query(Bag).filter(Bag.id == lost_case.bag_id).first()
    if not lost_bag:
        return []

    found_bags = db.query(Bag).filter(Bag.status == "found_unmatched").all()
    created_matches: list[FoundBagMatch] = []

    for fb in found_bags:
        existing = (
            db.query(FoundBagMatch)
            .filter(FoundBagMatch.lost_case_id == lost_case.id, FoundBagMatch.found_bag_id == fb.id)
            .first()
        )
        if existing:
            created_matches.append(existing)
            continue

        score, reasons = compute_match_score(lost_bag, fb)
        if score >= 35.0:
            match = FoundBagMatch(
                lost_case_id=lost_case.id,
                found_bag_id=fb.id,
                match_score=score,
                match_reasons=json.dumps(reasons),
                status="pending_staff",
            )
            db.add(match)
            created_matches.append(match)

    db.flush()
    return sorted(created_matches, key=lambda m: m.match_score, reverse=True)
