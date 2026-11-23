import itertools
import os
import tempfile

import pytest

_HOME = tempfile.mkdtemp(prefix="teamkit-test-home-")
os.environ["HERMES_HOME"] = _HOME
os.environ.pop("HERMES_KANBAN_BOARD", None)
os.environ.pop("HERMES_KANBAN_TASK", None)

_counter = itertools.count()


@pytest.fixture
def board():
    from hermes_cli.kanban_db_boards import create_board

    slug = f"b{next(_counter)}"
    create_board(slug)
    return slug


@pytest.fixture
def cfg(board):
    from hermes_teamkit import config

    data = {**config.DEFAULTS, "owner": "t-owner", "reviewer": "t-reviewer", "roles": ["t-owner", "t-worker"],
            "card_creators": ["t-owner"], "research": True}
    config.save(board, data)
    return config.load(board)


@pytest.fixture
def as_profile(monkeypatch):
    from hermes_teamkit import config

    def use(name):
        monkeypatch.setattr(config, "current_profile", lambda: name)
    return use
