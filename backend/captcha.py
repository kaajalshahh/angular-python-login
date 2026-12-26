import base64
import secrets
import time

from database import get_connection

CAPTCHA_TTL_SECONDS = 300
CAPTCHA_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _prune_expired() -> None:
    now = time.time()
    with get_connection() as conn:
        conn.execute("DELETE FROM captchas WHERE expires_at <= ?", (now,))
        conn.commit()


def _render_svg_data_url(code: str) -> str:
    width = 180
    height = 54
    lines = []
    for _ in range(5):
        x1 = secrets.randbelow(width)
        y1 = secrets.randbelow(height)
        x2 = secrets.randbelow(width)
        y2 = secrets.randbelow(height)
        lines.append(
            f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" '
            'stroke="#94a3b8" stroke-width="1.4" opacity="0.65" />'
        )

    chars = []
    for i, ch in enumerate(code):
        x = 22 + i * 31
        y = 35 + (secrets.randbelow(9) - 4)
        angle = secrets.randbelow(28) - 14
        chars.append(
            f'<text x="{x}" y="{y}" font-family="monospace" font-size="26" '
            f'font-weight="700" fill="#1e293b" '
            f'transform="rotate({angle} {x} {y})">{ch}</text>'
        )

    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">'
        '<rect width="100%" height="100%" rx="8" fill="#f1f5f9" />'
        + "".join(lines)
        + "".join(chars)
        + "</svg>"
    )
    encoded = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


def create_captcha() -> tuple[str, str]:
    _prune_expired()
    code = "".join(secrets.choice(CAPTCHA_ALPHABET) for _ in range(5))
    captcha_id = secrets.token_urlsafe(16)
    expires_at = time.time() + CAPTCHA_TTL_SECONDS
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO captchas (captcha_id, answer, expires_at) VALUES (?, ?, ?)",
            (captcha_id, code, expires_at),
        )
        conn.commit()
    return captcha_id, _render_svg_data_url(code)


def verify_captcha(captcha_id: str, answer: str) -> bool:
    now = time.time()
    with get_connection() as conn:
        row = conn.execute(
            "SELECT answer, expires_at FROM captchas WHERE captcha_id = ?",
            (captcha_id,),
        ).fetchone()
        conn.execute("DELETE FROM captchas WHERE captcha_id = ?", (captcha_id,))
        conn.execute("DELETE FROM captchas WHERE expires_at <= ?", (now,))
        conn.commit()

    if row is None or now > row["expires_at"]:
        return False
    return secrets.compare_digest(answer.strip().upper(), row["answer"])
