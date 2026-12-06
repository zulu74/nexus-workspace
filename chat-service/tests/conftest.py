"""Env must be set before the app is imported: the DB path and JWT secret are
read at import time. Run pytest from the service folder (the app mounts ./static)."""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("NEXUS_JWT_SECRET", "test-secret-" + "x" * 40)
os.environ.setdefault("CHAT_DB_PATH", os.path.join(tempfile.mkdtemp(), "chat.db"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
