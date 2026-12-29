"""app.models has to be complete by itself, since the commands in app.cli do not load the whole app."""

import subprocess
import sys
from pathlib import Path


def test_the_models_find_each_other():
    # In a process of its own: the other tests have loaded every model already
    code = "import app.models; from sqlalchemy.orm import configure_mappers; configure_mappers()"
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=Path(__file__).parent.parent, capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr[-500:]
