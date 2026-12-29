"""The migrations form one chain.

Two branches can each add a migration with the same number. Git sees no conflict, because the file
names differ, and Alembic only warns and then skips one of them.
"""

import re
from collections import Counter
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

ALEMBIC_DIR = Path(__file__).parent.parent / "alembic"


def test_every_revision_is_used_once():
    revisions = [
        re.search(r'^revision(?:: str)? = "(\w+)"', path.read_text(encoding="utf-8"), re.MULTILINE).group(1)
        for path in (ALEMBIC_DIR / "versions").glob("*.py")
    ]
    assert [revision for revision, count in Counter(revisions).items() if count > 1] == []


def test_there_is_one_head():
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    assert len(ScriptDirectory.from_config(config).get_heads()) == 1
