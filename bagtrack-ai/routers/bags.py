from pathlib import Path
import secrets
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from database import get_db
from models import Airport, Bag, Passenger, User
from services.auth_service import get_current_user
from services.tracking_service import get_bag_tracking_payload

router = APIRouter(prefix="/api/bags", tags=["Bags"])
UPLOAD_DIR = Path(__file__).resolve().parent.parent / "static" / "uploads"


@router.get("/airports")
def list_airports(db: Session = Depends(get_db)):
    return [
        {
            "code": a.code,
            "name": a.name,
            "city": a.city,
            "country": a.country,
            "latitude": a.latitude,
            "longitude": a.longitude,
        }
        for a in db.query(Airport).order_by(Airport.code.asc()).all()
    ]


@router.get("")
def list_bags(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.role == "staff":
        bags = db.query(Bag).order_by(Bag.id.asc()).all()
    else:
        passenger = db.query(Passenger).filter(Passenger.user_id == user.id).first()
        if not passenger:
            return []
        bags = db.query(Bag).filter(Bag.passenger_id == passenger.id).all()

    return [
        {
            "id": b.id,
            "tag_number": b.tag_number,
            "color": b.color,
            "size": b.size,
            "brand": b.brand,
            "status": b.status,
            "current_airport_code": b.current_airport_code,
            "destination_airport_code": b.destination_airport_code,
            "estimated_value_usd": b.estimated_value_usd,
        }
        for b in bags
    ]


@router.get("/{bag_tag}/track")
def track_bag(bag_tag: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    bag = db.query(Bag).filter(Bag.tag_number == bag_tag.strip().upper()).first()
    if not bag:
        raise HTTPException(status_code=404, detail=f"Bag '{bag_tag}' not found.")

    if user.role != "staff":
        passenger = db.query(Passenger).filter(Passenger.user_id == user.id).first()
        if not passenger or bag.passenger_id != passenger.id:
            raise HTTPException(status_code=403, detail="You can only track your own bags.")

    return get_bag_tracking_payload(db, bag)


@router.post("/upload-photo")
async def upload_photo(
    file: UploadFile = File(...),
    _user: User = Depends(get_current_user),
):
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    ext = Path(file.filename or "photo.png").suffix.lower() or ".png"
    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".svg"):
        raise HTTPException(status_code=400, detail="Unsupported image format.")
    filename = f"{secrets.token_hex(8)}{ext}"
    dest = UPLOAD_DIR / filename
    content = await file.read()
    dest.write_bytes(content)
    return {"photo_url": f"/static/uploads/{filename}"}
