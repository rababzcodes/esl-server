"""Settings. Change them with environment variables."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# SQLite is fine to start. For production use PostgreSQL, for example:
# DATABASE_URL=postgresql+psycopg://user:pass@localhost/esl
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'esl.db'}")
# Hosting sites give "postgres://..." links; SQLAlchemy needs the driver name.
for _old in ("postgres://", "postgresql://"):
    if DATABASE_URL.startswith(_old):
        DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL[len(_old):]
        break

# Where the fake AP saves label pictures.
OUTPUT_DIR = Path(os.getenv("OUTPUT_DIR", BASE_DIR / "output"))

# Prices in files without a time zone are read in this time zone.
TIMEZONE = os.getenv("TIMEZONE", "Asia/Qatar")

CURRENCY = os.getenv("CURRENCY", "QAR")

# Which AP connection to use:
#   "emulator" = APs (the emulator now, a real AP later) connect to this server, collect
#                their label pictures and report back. See ap_emulator/.
#   "fake"     = no AP at all, pictures are just saved as files.
GATEWAY = os.getenv("GATEWAY", "emulator")

# Key the APs must send (header X-AP-Key). Empty = use DEMO_PASSWORD. Both empty = no key.
AP_KEY = os.getenv("AP_KEY", "")

# An AP that has not called in for this many seconds is shown as offline.
AP_OFFLINE_AFTER = float(os.getenv("AP_OFFLINE_AFTER", "20"))

# If an AP collected a picture but did not confirm within this time, count it as a failed try.
AP_ACK_TIMEOUT = float(os.getenv("AP_ACK_TIMEOUT", "60"))

# How often the background worker runs (seconds).
WORKER_INTERVAL = float(os.getenv("WORKER_INTERVAL", "5"))

# How many times to try a label before marking it failed.
MAX_TRIES = int(os.getenv("MAX_TRIES", "3"))

# Simple API key for the import API. Set this in production.
API_KEY = os.getenv("API_KEY", "")

# Password for the whole site (admin page + API). Empty = no password (only for your own computer).
DEMO_USER = os.getenv("DEMO_USER", "admin")
DEMO_PASSWORD = os.getenv("DEMO_PASSWORD", "")

# Load sample products, prices and labels when the database is empty.
SEED_DEMO = os.getenv("SEED_DEMO", "0") == "1"
