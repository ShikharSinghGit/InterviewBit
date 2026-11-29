"""Regression: the worker process must register all ORM models without importing routers."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

API_ROOT = Path(__file__).resolve().parents[1]


def test_worker_imports_register_all_models() -> None:
    code = (
        "import app.worker\n"
        "from sqlalchemy.orm import configure_mappers\n"
        "from app.core.db import Base\n"
        "configure_mappers()\n"
        "expected = {'users', 'background_jobs', 'ai_runs', 'user_sessions', 'resumes',\n"
        "            'prep_kits', 'kit_topics', 'kit_questions', 'kit_change_proposals'}\n"
        "missing = expected - set(Base.metadata.tables)\n"
        "assert not missing, missing\n"
    )
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], cwd=API_ROOT, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
