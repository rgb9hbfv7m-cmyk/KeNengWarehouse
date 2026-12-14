"""Single source of truth for writable application data paths."""
from pathlib import Path
import sys

if getattr(sys, "frozen", False):
    APP_HOME = Path(sys.executable).resolve().parent
else:
    APP_HOME = Path(__file__).resolve().parent

DATA_DIR = APP_HOME / "data"
DB_PATH = DATA_DIR / "warehouse.db"
LOG_DIR = APP_HOME / "logs"


def ensure_data_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
