import os
import tempfile
from pathlib import Path


os.environ.setdefault("数据目录", tempfile.mkdtemp(prefix="shadowbay-test-"))
os.environ.setdefault(
    "预置目录", str(Path(__file__).resolve().parents[2] / "fixtures")
)

import pytest
from fastapi.testclient import TestClient

from app.db import 库路径
from app.main import app


@pytest.fixture()
def 客():
    
    if 库路径.exists():
        库路径.unlink()
    with TestClient(app) as c:
        yield c
