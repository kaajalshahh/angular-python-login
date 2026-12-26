JOB_ROLES = [
    "Baggage Agent",
    "Supervisor",
    "Baggage Room",
    "Central Tracing",
]

STATIONS = [
    {"code": "AMD", "name": "Sardar Vallabhbhai Patel Intl", "city": "Ahmedabad", "country": "India"},
    {"code": "DEL", "name": "Indira Gandhi Intl", "city": "Delhi", "country": "India"},
    {"code": "BOM", "name": "Chhatrapati Shivaji Maharaj Intl", "city": "Mumbai", "country": "India"},
    {"code": "BLR", "name": "Kempegowda Intl", "city": "Bengaluru", "country": "India"},
    {"code": "DXB", "name": "Dubai International", "city": "Dubai", "country": "UAE"},
    {"code": "DOH", "name": "Hamad International", "city": "Doha", "country": "Qatar"},
    {"code": "LHR", "name": "London Heathrow", "city": "London", "country": "United Kingdom"},
    {"code": "FRA", "name": "Frankfurt Airport", "city": "Frankfurt", "country": "Germany"},
    {"code": "MUC", "name": "Munich Airport", "city": "Munich", "country": "Germany"},
    {"code": "SIN", "name": "Singapore Changi", "city": "Singapore", "country": "Singapore"},
    {"code": "JFK", "name": "John F. Kennedy Intl", "city": "New York", "country": "United States"},
    {"code": "ORD", "name": "O'Hare International", "city": "Chicago", "country": "United States"},
    {"code": "CDG", "name": "Charles de Gaulle", "city": "Paris", "country": "France"},
    {"code": "SYD", "name": "Sydney Kingsford Smith", "city": "Sydney", "country": "Australia"},
]

AIRLINE_FLIGHTS = {
    "IndiGo": ["6E-142", "6E-1804", "6E-24"],
    "Air India": ["AI-101", "AI-131", "AI-111"],
    "British Airways": ["BA-198", "BA-142", "BA-138"],
    "Emirates": ["EK-501", "EK-541", "EK-003"],
    "Qatar Airways": ["QR-535", "QR-571", "QR-007"],
    "Lufthansa": ["LH-761", "LH-755", "LH-902"],
    "United": ["UA-083", "UA-802", "UA-941"],
    "Singapore Airlines": ["SQ-421", "SQ-322", "SQ-529"],
}

COUNTRIES = [
    {"name": "India", "phone_code": "+91", "postal_regex": r"^\d{6}$", "postal_hint": "6 digits (e.g. 380009)"},
    {"name": "United Kingdom", "phone_code": "+44", "postal_regex": r"^[A-Z0-9\s]{5,8}$", "postal_hint": "UK postcode (e.g. TW6 1EW)"},
    {"name": "United States", "phone_code": "+1", "postal_regex": r"^\d{5}(-\d{4})?$", "postal_hint": "5 digits (e.g. 10001)"},
    {"name": "UAE", "phone_code": "+971", "postal_regex": r"^[A-Z0-9\-\s]{4,10}$", "postal_hint": "4-10 chars or 00000"},
    {"name": "Germany", "phone_code": "+49", "postal_regex": r"^\d{5}$", "postal_hint": "5 digits (e.g. 60549)"},
    {"name": "Singapore", "phone_code": "+65", "postal_regex": r"^\d{6}$", "postal_hint": "6 digits (e.g. 819643)"},
    {"name": "Qatar", "phone_code": "+974", "postal_regex": r"^[A-Z0-9\-\s]{4,10}$", "postal_hint": "4-10 chars or 00000"},
    {"name": "France", "phone_code": "+33", "postal_regex": r"^\d{5}$", "postal_hint": "5 digits (e.g. 95700)"},
    {"name": "Australia", "phone_code": "+61", "postal_regex": r"^\d{4}$", "postal_hint": "4 digits (e.g. 2020)"},
]

DAMAGE_LOCATIONS = ["Top", "Bottom", "Left to right", "Right to left", "Front", "Back"]
DAMAGE_TYPES = ["Handle", "Zip", "Wheel", "Lock", "Shell", "Strap", "Torn fabric"]

FILE_TYPE_STEPS = {
    "delivery": [
        {"key": "file", "label": "File info", "code": "FIL"},
        {"key": "customer", "label": "Customer", "code": "CUS"},
        {"key": "flight", "label": "Flight", "code": "FLT"},
        {"key": "bag", "label": "Bag", "code": "BAG"},
        {"key": "delivery", "label": "Delivery", "code": "DEL"},
        {"key": "remarks", "label": "Remarks", "code": "RMK"},
    ],
    "damaged": [
        {"key": "file", "label": "File info", "code": "FIL"},
        {"key": "customer", "label": "Customer", "code": "CUS"},
        {"key": "home_address", "label": "Home address", "code": "ADR"},
        {"key": "flight", "label": "Flight", "code": "FLT"},
        {"key": "bag", "label": "Bag", "code": "BAG"},
        {"key": "damage", "label": "Damage", "code": "DMG"},
        {"key": "delivery", "label": "Delivery", "code": "DEL"},
        {"key": "remarks", "label": "Remarks", "code": "RMK"},
    ],
    "missing": [
        {"key": "file", "label": "File info", "code": "FIL"},
        {"key": "customer", "label": "Customer", "code": "CUS"},
        {"key": "flight", "label": "Flight", "code": "FLT"},
        {"key": "bag", "label": "Bag", "code": "BAG"},
        {"key": "delivery", "label": "Delivery", "code": "DEL"},
        {"key": "remarks", "label": "Remarks", "code": "RMK"},
    ],
}
