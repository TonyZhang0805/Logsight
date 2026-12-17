import os
import tempfile
from datetime import date

os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(prefix="logsight-test-"), "test.db")
os.environ["AUTO_SEED"] = "false"
os.environ["LLM_MODE"] = "mock"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.core.db import Base, SessionLocal, init_db
from app.core.hash import hash_content
from app.main import app
from app.models import Entry


@pytest.fixture(scope="session", autouse=True)
def _db():
    init_db()


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(autouse=True)
def clean(db):
    for table in reversed(Base.metadata.sorted_tables):
        db.execute(delete(table))
    db.commit()
    yield


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


# 纯虚构测试语料，与作者本地真实日记无关。
STORY = [
    (
        "2026-06-01",
        "社区花园今天开了第一次志愿者例会。我负责整理工具间，把洒水壶和园艺剪按大小排好，"
        "回家时手上全是泥土味。",
    ),
    ("2026-06-10", "傍晚沿着河堤慢慢走了一圈。远处的合唱队正在排练，我停下来听了一会儿，有点想加入。"),
    ("2026-06-12", "社区旧书交换会开张了。我抱去一箱旧杂志，换回一本植物图鉴，回家一路上都在翻。"),
    ("2026-07-29", "周末去上了第一堂陶艺体验课。老师让我们先学揉泥，我做得满手都是水，却觉得很新鲜。"),
    ("2026-08-05", "第一次把自己做的陶杯带回家。杯口有一点歪，但装水不会漏，我把它摆在窗台上看了好几次。"),
    ("2026-08-08", "楼下修车师傅帮我调好了自行车刹车，怎么也不肯收钱。我买了两杯豆浆放在他摊上，他笑着收下了。"),
    ("2026-08-15", "读书会的朋友带我去旧城区逛小店。我们在一家巷子口吃了芝麻糊，又挑了张旧唱片才回去。"),
    ("2026-08-29", "周末下大雨，我把阳台上的花盆全搬进了屋。忙完坐在地板上听雨声，觉得房间比平时安静很多。"),
    ("2026-09-10", "清早去了河边的小菜场。跟着摊主学会怎么挑番茄，原来颜色和软硬都有讲究。"),
    ("2026-11-25", "室友张罗了一顿火锅，大家聊到很晚。我说起刚搬来时连超市都找不到，忽然觉得这几个月过得很快。"),
]


@pytest.fixture()
def story(db):
    entries = []
    for date_text, content in STORY:
        entry = Entry(
            entry_date=date.fromisoformat(date_text),
            content=content,
            content_hash=hash_content(content),
        )
        db.add(entry)
        entries.append(entry)
    db.commit()
    return entries
