from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import get_settings


def client_ip(request: Request) -> str:
    """The visitor's IP, used as the rate-limit key.

    Behind a hosting proxy every request comes from the proxy's address, so all visitors would share
    one limit. Set CLIENT_IP_HEADER to a header the platform's edge sets itself and visitors cannot
    fake (Render, behind Cloudflare: True-Client-IP). Do NOT use X-Forwarded-For on Render: it keeps
    whatever the visitor sends."""
    header = get_settings().client_ip_header
    if header:
        value = request.headers.get(header)
        if value:
            return value.split(",")[0].strip()[:64]
    return get_remote_address(request)


limiter = Limiter(key_func=client_ip)
