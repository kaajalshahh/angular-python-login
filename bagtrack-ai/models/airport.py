from sqlalchemy import Column, Float, String

from database import Base


class Airport(Base):
    __tablename__ = "airports"

    code = Column(String(8), primary_key=True, index=True)
    name = Column(String(160), nullable=False)
    city = Column(String(100), nullable=False)
    country = Column(String(100), nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
