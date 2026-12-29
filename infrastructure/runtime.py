"""Local integration profile. Each process receives only its own secret directory."""
import os
import ssl
from pathlib import Path


def credentials() -> Path:
    return Path(os.environ["VT_CREDENTIALS"])


def tls_context() -> ssl.SSLContext:
    folder = credentials()
    ctx = ssl.create_default_context(cafile=folder / "ca.pem")
    ctx.load_cert_chain(folder / "client.pem", folder / "client.key")
    return ctx


def database_url(role: str) -> str:
    host = os.environ["VT_PG_HOST"]
    port = int(os.getenv("VT_PG_PORT", "5432"))
    password = (credentials() / "password").read_text().strip()
    return f"postgresql+asyncpg://vt_{role}:{password}@{host}:{port}/volttrace"
