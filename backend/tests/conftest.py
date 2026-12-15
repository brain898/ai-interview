"""测试隔离：每个用例使用独立的 SQLite 文件，避免把测试面试写进开发数据库。"""
from __future__ import annotations

import pytest

from app.storage import db as store


@pytest.fixture(autouse=True)
def isolated_interview_db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "interview.db")
