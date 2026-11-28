"""遥测旁路自动化：口径、通道可区分、并发失败闭、可查账。

夹具覆盖题面要求的「设备离线 → 推遥测 → 再对照正式上报」，
并在最后对在线态变化按纯旁路口径做断言。
"""

import threading

from fastapi.testclient import TestClient

from app.db import 连接

设备键 = "dev-bay-01"


def 快照():
    c = 连接()
    d = c.execute("SELECT * FROM 设备册 WHERE 设备键=?", (设备键,)).fetchone()
    影 = c.execute("SELECT * FROM 影子台 WHERE 设备键=?", (设备键,)).fetchone()
    c.close()
    return {
        "在线": d["在线"] if d else None,
        "凭证指纹": d["凭证指纹"] if d else None,
        "更新时": d["更新时"] if d else None,
        "影子": dict(影) if 影 else None,
    }


def 备离线(客):
    客.post("/演示/入册")
    客.post("/设备册/断线", json={"设备键": 设备键})
    assert 快照()["在线"] == "离线"


def test_离线只打遥测不改在线与影子(客):
    备离线(客)
    前 = 快照()

    r = 客.post("/遥测/入账", json={"设备键": 设备键, "通道": "遥测", "载荷": {"rssi": -70}})
    assert r.status_code == 200
    票 = r.json()
    assert 票["valid"] is True
    assert 票["通道"] == "遥测"
    assert 票["是否影响在线"] is False
    assert 票["影子是否变更"] is False
    assert 票["来源路由"] == "/遥测/入账"

    assert 快照() == 前, "纯旁路：遥测不得改在线态，也不得动影子台任何字段"


def test_再走正式上报才在线且对齐(客):
    备离线(客)
    客.post("/遥测/入账", json={"设备键": 设备键, "载荷": {"rssi": -70}})
    assert 快照()["在线"] == "离线"

    期望 = {"mode": "edge", "interval_sec": 30, "relay": "on"}
    assert 客.post("/影子台/期望", json={"设备键": 设备键, "期望载荷": 期望}).status_code == 200
    客.post("/遥测/入账", json={"设备键": 设备键, "载荷": {"rssi": -68}})
    assert 快照()["在线"] == "离线"

    r = 客.post("/影子台/上报", json={"设备键": 设备键, "上报载荷": 期望})
    assert r.status_code == 200
    assert r.json()["对齐态"] == "已齐"
    after = 快照()
    assert after["在线"] == "在线"
    assert after["影子"]["对齐态"] == "已齐"


def test_真正式上报不落遥测账(客):
    备离线(客)
    客.post("/演示/上报")
    assert 客.get("/遥测/账").json() == [], "正式上报须与遥测账分表"
    rows = 客.get("/遥测/账").json()
    assert all(x["来源路由"] != "/影子台/上报" for x in rows)


def test_禁走遥测口替正式上报(客):
    备离线(客)
    r = 客.post("/遥测/入账", json={"设备键": 设备键, "通道": "正式上报"})
    assert r.status_code == 400
    assert 客.get("/遥测/账").json() == []


def test_通道过滤(客):
    备离线(客)
    客.post("/遥测/入账", json={"设备键": 设备键, "通道": "遥测", "载荷": {"a": 1}})
    客.post("/遥测/入账", json={"设备键": 设备键, "通道": "心跳"})
    客.post("/遥测/入账", json={"设备键": 设备键, "通道": "边缘"})

    遥 = 客.get("/遥测/账", params={"通道": "遥测"}).json()
    assert [x["通道"] for x in 遥] == ["遥测"]
    合 = 客.get("/遥测/账").json()
    assert len(合) == 3
    总 = 客.get("/遥测/总览").json()
    assert 总["总账"] == 3
    assert 总["影响在线"] == 0 and 总["影子变更"] == 0


def test_未知通道拒收(客):
    备离线(客)
    r = 客.post("/遥测/入账", json={"设备键": 设备键, "通道": "私线"})
    assert r.status_code == 400


def test_序号乱序失败闭(客):
    备离线(客)
    assert 客.post("/遥测/入账", json={"设备键": 设备键, "序号": 5}).status_code == 200
    r = 客.post("/遥测/入账", json={"设备键": 设备键, "序号": 5})
    assert r.status_code == 409
    r = 客.post("/遥测/入账", json={"设备键": 设备键, "序号": 3})
    assert r.status_code == 409
    assert len(客.get("/遥测/账").json()) == 1


def test_并发同序号只成功一条(客):
    备离线(客)
    结果 = []

    def 打():
        结果.append(
            客.post("/遥测/入账", json={"设备键": 设备键, "序号": 1, "载荷": {"x": 1}}).status_code
        )

    线程 = [threading.Thread(target=打) for _ in range(8)]
    for t in 线程:
        t.start()
    for t in 线程:
        t.join()

    assert 结果.count(200) == 1, f"同序号并发须只成功一条，实际 {结果}"
    assert 结果.count(409) == 7
    assert len(客.get("/遥测/账").json()) == 1


def test_高峰压测不改写期望也不落线上在线态(客):
    备离线(客)
    客.post("/影子台/期望", json={"设备键": 设备键, "期望载荷": {"mode": "edge"}})
    前 = 快照()

    码 = []

    def 打(i):
        码.append(客.post("/遥测/入账", json={"设备键": 设备键, "载荷": {"i": i}}).status_code)

    线程 = [threading.Thread(target=打, args=(i,)) for i in range(20)]
    for t in 线程:
        t.start()
    for t in 线程:
        t.join()

    assert all(x == 200 for x in 码), 码
    after = 快照()
    assert after["在线"] == "离线"
    assert after["影子"]["期望载荷"] == 前["影子"]["期望载荷"]
    assert after["影子"]["期望版"] == 前["影子"]["期望版"]
    assert after["影子"]["上报载荷"] == 前["影子"]["上报载荷"]
    assert after["影子"]["上报版"] == 前["影子"]["上报版"]
    assert after["影子"]["对齐态"] == 前["影子"]["对齐态"]
    assert len(客.get("/遥测/账").json()) == 20


def test_不在册拒收(客):
    r = 客.post("/遥测/入账", json={"设备键": "ghost"})
    assert r.status_code == 400
    assert 客.get("/遥测/账").json() == []


def test_跨连接真并发同序号只成功一条(客):
    """绕开 TestClient 串行：多线程各自开连接直接打模块，验证 DB 层失败闭。"""
    import threading

    from app.modules import 遥测旁路

    备离线(客)
    栅 = threading.Barrier(8)
    码 = []
    锁 = threading.Lock()

    def 打():
        栅.wait()
        try:
            遥测旁路.入账(设备键, 通道="遥测", 序号=1)
            r = 200
        except 遥测旁路.遥测冲突:
            r = 409
        except 遥测旁路.遥测忙:
            r = 503
        with 锁:
            码.append(r)

    线程 = [threading.Thread(target=打) for _ in range(8)]
    for t in 线程:
        t.start()
    for t in 线程:
        t.join()

    assert 码.count(200) == 1, f"同序号并发须只成功一条，实际 {码}"
    assert 码.count(409) + 码.count(503) == 7
    行们 = 客.get("/遥测/账").json()
    assert len(行们) == 1 and 行们[0]["序号"] == 1


def test_遥测高峰不打穿指令鉴权(客):
    """遥测洪峰期间：错误指纹仍拒令，正确指纹仍可下发，凭证指纹不被改写。"""
    备离线(客)
    前指纹 = 快照()["凭证指纹"]

    def 灌(i):
        客.post("/遥测/入账", json={"设备键": 设备键, "载荷": {"seq": i}})

    线程 = [threading.Thread(target=灌, args=(i,)) for i in range(30)]
    for t in 线程:
        t.start()

    拒 = 客.post(
        "/指令廊/下发",
        json={"设备键": 设备键, "动作": "重启模组", "凭证指纹": "fp-forged"},
    ).json()
    过 = 客.post(
        "/指令廊/下发",
        json={"设备键": 设备键, "动作": "读配置", "凭证指纹": 前指纹},
    ).json()

    for t in 线程:
        t.join()

    assert 拒["状态"] == "拒令"
    assert 过["状态"] in {"送达", "在途"}
    assert 快照()["凭证指纹"] == 前指纹, "遥测不得改写凭证指纹"
    assert 快照()["影子"]["期望版"] == 0, "遥测不得偷写期望"
    assert len(客.get("/遥测/账").json()) == 30


def test_演示对照断言全真(客):
    x = 客.post("/演示/遥测对照").json()
    assert x["遥测票"]["是否影响在线"] is False
    assert x["遥测票"]["影子是否变更"] is False
    assert all(x["断言"].values()), x["断言"]


def test_通道表遥测与正式上报分路由(客):
    表 = 客.get("/遥测/通道").json()
    遥测路由 = {x["路由"] for x in 表 if x["类别"] == "遥测"}
    正式路由 = {x["路由"] for x in 表 if x["类别"] == "正式上报"}
    assert 遥测路由 == {"/遥测/入账"}
    assert 正式路由 == {"/影子台/上报"}
    assert not (遥测路由 & 正式路由)
