"""Start the API server for the React frontend.

    python server.py                    # http://127.0.0.1:8010
    python server.py --port 8080 --host 0.0.0.0

If `frontend/dist` exists (npm run build), the UI is served from the same address.
"""

import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

# CrewAI looks for the `knowledge/` folder in the current directory.
BACKEND_DIR = Path(__file__).resolve().parent
os.chdir(BACKEND_DIR)
sys.path.insert(0, str(BACKEND_DIR))
load_dotenv(BACKEND_DIR / ".env")
# CrewAI keeps knowledge embeddings, task logs and memory under a folder named
# after the current directory ("backend" would be shared with every other
# project folder called "backend"). Keep them inside this project instead.
os.environ.setdefault("CREWAI_STORAGE_DIR", str(BACKEND_DIR / ".crewai"))

import uvicorn  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="CrewAI support system API")
    parser.add_argument("--host", default=os.getenv("API_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("API_PORT", "8010")))
    args = parser.parse_args()
    uvicorn.run("api.app:app", host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
