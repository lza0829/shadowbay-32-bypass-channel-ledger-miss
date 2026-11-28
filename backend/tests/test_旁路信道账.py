"""旁路信道账（信道账表臂）：正式上报对齐后，遥测写路径必须核信道账。

场景覆盖题面要求：
- 离线遥测 → 正式上报对齐 → 删账 → 再遥测：失败闭，在线态与期望是否被改分别可断；
- 正式上报成功不得信道账空；信道账按设备键+通道复合唯一；邻设备账禁止串用；
- 对账票只许补账不许改期望（对账对照）；核证回设备键、通道、对账票有无、valid；
- 遥测与正式上报抢锁/交错失败闭；未正式上报前合法遥测对照；已齐后遥测改期望负例；
- 删证明夹具（delete-proof-then-rewrite）与并发夹具（proof_register vs write_path）。
"""

import json
import sqlite3
import threading

from app.db import 连接, 预置目录

夹具目录 = 预置目录 / "bypass_after_report"


def 读夹具(名):
    return json.loads((夹具目录 / 名).read_text(encoding="utf-8"))


def 快照(键):
    c = 连接()
    d = c.execute("SELECT * FROM 设备册 WHERE 设备键=?", (键,)).fetchone()
    影 = c.execute("SELECT * FROM 影子台 WHERE 设备键=?", (键,)).fetchone()
    c.close()
    return {
        "在线": d["在线"] if d else None,
        "凭证指纹": d["凭证指纹"] if d else None,
        "影子": dict(影) if 影 else None,
    }


def 账行(键, 通道=None):
    c = 连接()
    if 通道:
        rows = c.execute(
            "SELECT * FROM 旁路信道账表 WHERE 设备键=? AND 通道=?", (键, 通道)
        ).fetchall()
    else:
        rows = c.execute("SELECT * FROM 旁路信道账表 WHERE 设备键=?", (键,)).fetchall()
    c.close()
    return [dict(r) for r in rows]


def 删账(键, 通道=None):
    """删证明：直接对库删信道行（对抗动作，不开放任何 API）。"""
    c = 连接()
    if 通道:
        c.execute("DELETE FROM 旁路信道账表 WHERE 设备键=? AND 通道=?", (键, 通道))
    else:
        c.execute("DELETE FROM 旁路信道账表 WHERE 设备键=?", (键,))
    c.commit()
    c.close()


def 备齐(客, 键, 期望=None, 通道="遥测"):
    """入册 → 断线 → 离线遥测（首登）→ 期望+正式上报对齐 → 在线。"""
    期望 = 期望 or {"mode": "edge", "interval_sec": 30}
    assert 客.post("/设备册", json={"设备键": 键, "别名": 键}).status_code == 200
    客.post("/设备册/断线", json={"设备键": 键})
    r = 客.post("/遥测/入账", json={"设备键": 键, "通道": 通道, "载荷": {"rssi": -70}})
    assert r.status_code == 200 and r.json()["信道账态"] == "首登"
    客.post("/影子台/期望", json={"设备键": 键, "期望载荷": 期望})
    r = 客.post("/影子台/上报", json={"设备键": 键, "上报载荷": 期望})
    assert r.status_code == 200 and r.json()["对齐态"] == "已齐"
    assert 快照(键)["在线"] == "在线"
    return 期望


def test_正式上报成功不得信道账空(客):
    键 = "dev-bf32-ledger"
    备齐(客, 键)
    rows = 账行(键)
    assert rows, "正式上报成功后信道账不得为空"
    正式 = [r for r in rows if r["通道"] == "正式上报"]
    assert len(正式) == 1, "正式上报须落（设备键,正式上报）信道行"
    assert 正式[0]["曾正式上报"] == "是"
    assert 正式[0]["来源路由"] == "/影子台/上报", "分路由须有标"
    assert 正式[0]["载荷哈希"] and 正式[0]["时刻"]
    遥 = [r for r in rows if r["通道"] == "遥测"]
    assert 遥 and 遥[0]["曾正式上报"] == "是", "正式上报后同设备既有信道行须标记曾正式上报"

    c = 连接()
    try:
        c.execute(
            "INSERT INTO 旁路信道账表(设备键,通道,时刻) VALUES(?,?,?)", (键, "遥测", "x")
        )
        c.commit()
        raise AssertionError("设备键+通道须复合唯一")
    except sqlite3.IntegrityError:
        c.rollback()
    finally:
        c.close()


def test_删账后再遥测失败闭且在线期望分别可断(客):
    """离线遥测→正式上报对齐→删账→再遥测：409 失败闭，在线/期望/上报侧分别断言。"""
    键 = "dev-bf32-split"
    备齐(客, 键)
    前 = 快照(键)
    删账(键)
    assert 账行(键) == []

    r = 客.post("/遥测/入账", json={"设备键": 键, "通道": "遥测", "载荷": {"rssi": -60}})
    assert r.status_code == 409, r.text

    后 = 快照(键)
    assert 后["在线"] == 前["在线"] == "在线", "无账遥测不得回刷在线态"
    assert 后["影子"]["期望载荷"] == 前["影子"]["期望载荷"], "无账遥测不得改期望"
    assert 后["影子"]["期望版"] == 前["影子"]["期望版"]
    assert 后["影子"]["上报载荷"] == 前["影子"]["上报载荷"], "无账遥测不得回刷上报侧"
    assert 后["影子"]["上报版"] == 前["影子"]["上报版"]
    assert 后["影子"]["对齐态"] == "已齐"

    证 = 客.get("/核证/旁路信道", params={"设备键": 键}).json()
    assert 证["valid"] is False
    assert 键 in 证["缺账设备"]


def test_删账后心跳不抬在线也不改期望(客):
    """删信道账后再打心跳：在线态是否变化、期望是否被心跳改写必须可分开。"""
    键 = "dev-bf32-hb"
    备齐(客, 键, 通道="心跳")
    客.post("/设备册/断线", json={"设备键": 键})
    前 = 快照(键)
    assert 前["在线"] == "离线"

    删账(键, "心跳")
    assert 账行(键, "正式上报"), "只删心跳行，正式上报行仍在"
    r = 客.post("/遥测/入账", json={"设备键": 键, "通道": "心跳", "载荷": {"hb": 1}})
    assert r.status_code == 409, r.text

    后 = 快照(键)
    assert 后["在线"] == "离线", "心跳不得抬在线"
    assert 后["影子"]["期望载荷"] == 前["影子"]["期望载荷"], "心跳不得改写期望"
    assert 后["影子"]["期望版"] == 前["影子"]["期望版"]


def test_对账票只补账不改期望(客):
    """对账对照：对账票只许补账；补账前后影子/在线全字段不变；补账后遥测恢复消化。"""
    键 = "dev-bf32-recon"
    备齐(客, 键)
    删账(键, "遥测")
    assert 客.post("/遥测/入账", json={"设备键": 键, "通道": "遥测"}).status_code == 409

    前 = 快照(键)
    r = 客.post("/旁路信道/对账", json={"设备键": 键, "通道": "遥测"})
    assert r.status_code == 200, r.text
    票 = r.json()
    assert 票["补账"] is True and 票["对账票"]
    后 = 快照(键)
    assert 后 == 前, "对账票只许补账，不许改期望/上报/在线任何字段"

    rows = 账行(键, "遥测")
    assert len(rows) == 1 and rows[0]["对账票"] == 票["对账票"]
    assert rows[0]["状态"] == "对账补登"
    assert rows[0]["来源路由"] == "/旁路信道/对账"

    r = 客.post("/遥测/入账", json={"设备键": 键, "通道": "遥测", "载荷": {"rssi": -61}})
    assert r.status_code == 200 and r.json()["信道账态"] == "消化"

    证 = 客.get("/核证/旁路信道", params={"设备键": 键, "通道": "遥测"}).json()
    行 = [x for x in 证["行"] if x["通道"] == "遥测"]
    assert 行 and 行[0]["对账票有无"] is True and 行[0]["valid"] is True
    assert 证["valid"] is True

    r2 = 客.post("/旁路信道/对账", json={"设备键": 键, "通道": "遥测"}).json()
    assert r2["补账"] is False, "账已在则对账幂等，不重复补"
    assert 客.post("/旁路信道/对账", json={"设备键": 键, "通道": "正式上报"}).status_code == 400


def test_邻设备账禁止串用(客):
    备齐(客, "dev-bf32-a")
    备齐(客, "dev-bf32-b")
    删账("dev-bf32-b")
    assert 账行("dev-bf32-a"), "邻设备 A 的账仍在"

    r = 客.post("/遥测/入账", json={"设备键": "dev-bf32-b", "通道": "遥测"})
    assert r.status_code == 409, "邻设备账禁止串用：A 的账救不了 B"
    assert 客.post("/遥测/入账", json={"设备键": "dev-bf32-a", "通道": "遥测"}).status_code == 200

    客.post("/设备册", json={"设备键": "dev-bf32-c", "别名": "c"})
    r = 客.post("/遥测/入账", json={"设备键": "dev-bf32-c", "通道": "遥测"})
    assert r.status_code == 200 and r.json()["信道账态"] == "首登", "未正式上报设备首登合法"


def test_未正式上报前合法遥测对照(客):
    fx = 读夹具("未齐前合法遥测.json")
    键 = fx["设备键"]
    客.post("/设备册", json={"设备键": 键, "别名": 键})
    客.post("/影子台/期望", json={"设备键": 键, "期望载荷": fx["预置期望"]})
    前 = 快照(键)

    r = 客.post("/遥测/入账", json={"设备键": 键, "通道": fx["通道"], "载荷": fx["载荷"]})
    assert r.status_code == 200, r.text
    票 = r.json()
    assert 票["信道账态"] == fx["断言"]["信道账态"] == "首登"
    assert 票["曾正式上报"] is False

    rows = 账行(键, fx["通道"])
    assert len(rows) == 1 and rows[0]["曾正式上报"] == fx["断言"]["曾正式上报"] == "否"
    后 = 快照(键)
    assert 后["影子"] == 前["影子"] and 后["在线"] == 前["在线"], "合法遥测也不动影子/在线"


def test_已齐后遥测改期望负例(客):
    fx = 读夹具("已齐后遥测改期望负例.json")
    键 = fx["设备键"]
    备齐(客, 键, 期望=fx["预置"]["期望载荷"], 通道=fx["通道"])
    前 = 快照(键)

    r = 客.post("/遥测/入账", json={"设备键": 键, "通道": fx["通道"], "载荷": fx["偷写载荷"]})
    assert r.status_code == 200, "有账：遥测可入账"
    中 = 快照(键)
    assert 中["影子"]["期望载荷"] == 前["影子"]["期望载荷"], "禁止遥测偷写期望"
    assert 中["影子"]["期望版"] == 前["影子"]["期望版"]
    assert 中["影子"]["对齐态"] == 前["影子"]["对齐态"]
    assert 中["在线"] == 前["在线"]

    删账(键, fx["通道"])
    r = 客.post("/遥测/入账", json={"设备键": 键, "通道": fx["通道"], "载荷": fx["偷写载荷"]})
    assert r.status_code == 409, "删账：同一偷写载荷直接失败闭"
    后 = 快照(键)
    assert 后["影子"]["期望载荷"] == 前["影子"]["期望载荷"]
    assert 后["在线"] == 前["在线"]


def test_遥测与正式上报抢锁失败闭(客):
    """遥测与正式上报交错抢锁：一律失败闭，绝不落半截；成功后账/影/在线一致。"""
    键 = "dev-bf32-race"
    期望 = {"mode": "edge", "interval_sec": 30}
    客.post("/设备册", json={"设备键": 键, "别名": 键})
    客.post("/影子台/期望", json={"设备键": 键, "期望载荷": 期望})
    码 = {"遥测": [], "上报": []}
    栅 = threading.Barrier(9)

    def 打遥测(i):
        栅.wait()
        码["遥测"].append(
            客.post("/遥测/入账", json={"设备键": 键, "通道": "遥测", "载荷": {"i": i}}).status_code
        )

    def 打上报():
        栅.wait()
        码["上报"].append(客.post("/影子台/上报", json={"设备键": 键, "上报载荷": 期望}).status_code)

    线程 = [threading.Thread(target=打遥测, args=(i,)) for i in range(8)]
    线程.append(threading.Thread(target=打上报))
    for t in 线程:
        t.start()
    for t in 线程:
        t.join()

    assert all(x in (200, 409, 503) for x in 码["遥测"]), 码
    assert all(x in (200, 503) for x in 码["上报"]), 码

    终 = 快照(键)
    if 码["上报"].count(200) >= 1:
        assert 终["在线"] == "在线" and 终["影子"]["对齐态"] == "已齐"
        assert 账行(键, "正式上报"), "正式上报成功不得信道账空"
    账 = 客.get("/遥测/账", params={"设备键": 键}).json()
    assert len(账) == 码["遥测"].count(200), "同票：遥测 200 才准落遥测账，不得半截"


def test_删证明夹具_可观测二分(客):
    """bf32_删证明夹具：seed_base_success → delete_proof_row → retry_write_path → assert_observable_split。"""
    fx = json.loads((预置目录 / "bf32_删证明夹具.json").read_text(encoding="utf-8"))
    assert fx["scene"] == "delete-proof-then-rewrite"
    for i, 键 in enumerate(fx["keys"]):
        通道 = "心跳" if i % 2 else "遥测"
        备齐(客, 键, 通道=通道)
        前 = 快照(键)
        删账(键)
        r = 客.post(
            "/遥测/入账",
            json={"设备键": 键, "通道": 通道, "载荷": {"w": fx["matrix"][i]["w"]}},
        )
        assert r.status_code == 409, f"{键} 删账后遥测须失败闭"
        后 = 快照(键)
        assert 后["在线"] == 前["在线"], f"{键} 在线态被改"
        assert 后["影子"]["期望载荷"] == 前["影子"]["期望载荷"], f"{键} 期望被改"
        assert 后["影子"]["上报载荷"] == 前["影子"]["上报载荷"], f"{键} 上报侧被改"


def test_并发夹具_补账与遥测抢写无半截(客):
    """bf32_并发夹具：proof_register 与 write_path 抢写，expect=fail_closed_no_half。"""
    fx = json.loads((预置目录 / "bf32_并发夹具.json").read_text(encoding="utf-8"))
    assert fx["expect"] == "fail_closed_no_half"
    键 = "dev-bf32-conc"
    备齐(客, 键)
    删账(键, "遥测")
    前 = 快照(键)
    前账数 = len(客.get("/遥测/账", params={"设备键": 键}).json())

    栅 = threading.Barrier(9)
    码 = []

    def 补():
        栅.wait()
        码.append(("proof_register", 客.post("/旁路信道/对账", json={"设备键": 键, "通道": "遥测"}).status_code))

    def 写(i):
        栅.wait()
        码.append(("write_path", 客.post("/遥测/入账", json={"设备键": 键, "通道": "遥测", "载荷": {"i": i}}).status_code))

    线程 = [threading.Thread(target=补)]
    线程 += [threading.Thread(target=写, args=(i,)) for i in range(8)]
    for t in 线程:
        t.start()
    for t in 线程:
        t.join()

    assert all(s == 200 for lane, s in 码 if lane == "proof_register")
    写码 = [s for lane, s in 码 if lane == "write_path"]
    assert all(s in (200, 409, 503) for s in 写码), 码

    rows = 账行(键, "遥测")
    assert len(rows) == 1 and rows[0]["对账票"], "对账票须落账且复合唯一"
    账 = 客.get("/遥测/账", params={"设备键": 键}).json()
    assert len(账) == 前账数 + 写码.count(200), "失败闭：不得有半截账"
    后 = 快照(键)
    assert 后["影子"] == 前["影子"] and 后["在线"] == 前["在线"], "对账/遥测全程不得动影子与在线"


def test_核证回设备键通道对账票valid(客):
    键 = "dev-bf32-cert"
    备齐(客, 键)
    证 = 客.get("/核证/旁路信道", params={"设备键": 键}).json()
    assert 证["valid"] is True and 证["缺账设备"] == []
    命中 = {x["通道"]: x for x in 证["行"]}
    assert set(命中) == {"遥测", "正式上报"}
    for x in 命中.values():
        assert x["设备键"] == 键 and x["valid"] is True
        assert "对账票有无" in x and "对账票" in x and "账时" in x
    assert 命中["正式上报"]["对账票有无"] is False

    删账(键, "遥测")
    客.post("/旁路信道/对账", json={"设备键": 键, "通道": "遥测"})
    证 = 客.get("/核证/旁路信道", params={"设备键": 键, "通道": "遥测"}).json()
    assert 证["行"][0]["对账票有无"] is True and 证["行"][0]["valid"] is True


def test_信道账表臂唯一证据_影子台无标记列(客):
    """信道证据互斥：只用信道账表臂；影子台不得出现「曾正式上报」类戳列（禁止双真相）。"""
    c = 连接()
    列 = {r["name"] for r in c.execute("PRAGMA table_info(影子台)").fetchall()}
    c.close()
    禁 = {n for n in 列 if "曾" in n or "标记" in n or "戳" in n}
    assert not 禁, f"影子台不得落上报侧戳列：{禁}"


def test_巡检报缺账(客):
    键 = "dev-bf32-patrol"
    备齐(客, 键)
    删账(键)
    包 = 客.post("/核证/旁路信道/巡检", json={}).json()
    assert 键 in 包["缺账设备"] and 包["valid"] is False
    客.post("/旁路信道/对账", json={"设备键": 键, "通道": "遥测"})
    包 = 客.post("/核证/旁路信道/巡检", json={}).json()
    assert 键 not in 包["缺账设备"] and 包["valid"] is True
