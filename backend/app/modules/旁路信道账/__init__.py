"""旁路信道账 —— 信道账表臂（唯一证据臂，禁止与上报侧戳列双真相）。

口径（信道账表臂）：
- 正式上报成功 ⇒ 同一事务落信道行（设备键、通道=正式上报、曾正式上报=是、载荷哈希、账时），
  正式上报成功不得信道账空；
- 遥测首次入账（设备从未正式上报）⇒ 同一事务落信道行（曾正式上报=否）；
- 其后遥测 ⇒ 必须消化（设备键+通道）该行：行在则核销更新；行缺且设备曾正式上报 ⇒ 失败闭，
  在线态与期望/上报侧一律不改（无账禁止遥测回刷已齐设备的在线或上报侧）；
- 信道账按（设备键，通道）复合唯一，邻设备账禁止串用；
- 账与遥测路由/影子/在线态同票：所有读写与调用方共处一个 ``BEGIN IMMEDIATE`` 事务；
- 对账票只许补账，不许改期望字段集合；
- 不采用「上报侧戳列臂」：影子台不加标记列，信道账表是唯一证据，禁止双真相。
"""

import hashlib
import json
import uuid

from app.db import 连接
from app.seed import 现在

启用 = True
口径 = "信道账表臂"
正式上报通道 = "正式上报"
路由_正式上报 = "/影子台/上报"
路由_遥测 = "/遥测/入账"
路由_对账 = "/旁路信道/对账"


class 缺账违约(Exception):
    """已正式上报设备缺（设备键+通道）信道行：禁止遥测回刷，失败闭。"""


def 表名() -> str:
    return "旁路信道账表"


def 初始化(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS 旁路信道账表 ("
        "编号 INTEGER PRIMARY KEY AUTOINCREMENT, "
        "设备键 TEXT, 通道 TEXT, 曾正式上报 TEXT, 载荷哈希 TEXT, 对账票 TEXT, 状态 TEXT, "
        "来源路由 TEXT NOT NULL DEFAULT '', "
        "时刻 TEXT NOT NULL DEFAULT '', "
        "载荷 TEXT NOT NULL DEFAULT '{}')"
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS 旁路信道账_设备通道 "
        "ON 旁路信道账表(设备键, 通道)"
    )


def 载荷文(载荷) -> str:
    return 载荷 if isinstance(载荷, str) else json.dumps(载荷 or {}, ensure_ascii=False, sort_keys=True)


def 载荷哈希值(载荷) -> str:
    return hashlib.sha256(载荷文(载荷).encode("utf-8")).hexdigest()[:16]


def 曾正式上报过(conn, 设备键: str) -> bool:
    影 = conn.execute("SELECT 上报版 FROM 影子台 WHERE 设备键=?", (设备键,)).fetchone()
    return bool(影 and 影["上报版"] > 0)


def 取行(conn, 设备键: str, 通道: str):
    return conn.execute(
        "SELECT * FROM 旁路信道账表 WHERE 设备键=? AND 通道=?", (设备键, 通道)
    ).fetchone()


def 落信道行(conn, 设备键, 通道, 曾正式上报, 载荷, 账时, 来源路由, 状态, 对账票=None) -> dict:
    """按（设备键+通道）复合唯一落/更一行；对账票只增不丢。"""
    文 = 载荷文(载荷)
    哈希 = 载荷哈希值(文)
    conn.execute(
        "INSERT INTO 旁路信道账表(设备键,通道,曾正式上报,载荷哈希,对账票,状态,来源路由,时刻,载荷)"
        " VALUES(?,?,?,?,?,?,?,?,?)"
        " ON CONFLICT(设备键,通道) DO UPDATE SET"
        " 曾正式上报=excluded.曾正式上报, 载荷哈希=excluded.载荷哈希,"
        " 对账票=COALESCE(旁路信道账表.对账票, excluded.对账票),"
        " 状态=excluded.状态, 来源路由=excluded.来源路由,"
        " 时刻=excluded.时刻, 载荷=excluded.载荷",
        (设备键, 通道, 曾正式上报, 哈希, 对账票, 状态, 来源路由, 账时, 文),
    )
    return dict(取行(conn, 设备键, 通道))


def 正式上报落账(conn, 设备键: str, 上报文: str, 账时: str) -> dict:
    """正式上报成功 ⇒ 同票落（设备键,正式上报）行，并把本设备既有行标记曾正式上报。"""
    行 = 落信道行(conn, 设备键, 正式上报通道, "是", 上报文, 账时, 路由_正式上报, "正式上报落账")
    conn.execute("UPDATE 旁路信道账表 SET 曾正式上报='是' WHERE 设备键=?", (设备键,))
    return 行


def 遥测消化(conn, 设备键: str, 通道: str, 载荷, 账时: str, 曾上报: bool) -> dict:
    """遥测写路径闸口：消化（设备键+通道）该行；缺账且曾正式上报 ⇒ 缺账违约。"""
    行 = 取行(conn, 设备键, 通道)
    if 行 is None:
        if 曾上报:
            raise 缺账违约(
                f"设备 {设备键} 已正式上报，信道账（{通道}）缺失：禁止遥测回刷在线/上报侧，失败闭"
            )
        新 = 落信道行(conn, 设备键, 通道, "否", 载荷, 账时, 路由_遥测, "首登在账")
        return {"账态": "首登", "曾正式上报": "否", "编号": 新["编号"], "对账票": None}
    文 = 载荷文(载荷)
    conn.execute(
        "UPDATE 旁路信道账表 SET 时刻=?, 载荷=?, 载荷哈希=?, 状态='已消化',"
        " 曾正式上报=CASE WHEN ?='是' THEN '是' ELSE 曾正式上报 END,"
        " 来源路由=? WHERE 编号=?",
        (账时, 文, 载荷哈希值(文), "是" if 曾上报 else "否", 路由_遥测, 行["编号"]),
    )
    return {
        "账态": "消化",
        "曾正式上报": "是" if (曾上报 or 行["曾正式上报"] == "是") else "否",
        "编号": 行["编号"],
        "对账票": 行["对账票"],
    }


def 对账补账(conn, 设备键: str, 通道: str, 账时: str) -> dict:
    """对账票：只许补账（落缺失的信道行），不许改期望/上报/在线 —— 本函数不碰影子台与设备册。"""
    行 = 取行(conn, 设备键, 通道)
    if 行 is not None:
        return {"补账": False, "对账票": 行["对账票"], "说明": "账已在，无需对账", "行": dict(行)}
    票 = "RC-" + uuid.uuid4().hex[:10]
    曾 = "是" if 曾正式上报过(conn, 设备键) else "否"
    新 = 落信道行(conn, 设备键, 通道, 曾, {}, 账时, 路由_对账, "对账补登", 对账票=票)
    return {"补账": True, "对账票": 票, "说明": "对账补登：只补信道账，不改期望", "行": 新}


def 遥测回刷放行(conn, 键: str = "") -> bool:
    """设备级闸口读数：已正式上报且账空 ⇒ 禁止遥测回刷（False）；其余放行（True）。"""
    if conn is None or not 键:
        return True
    if not 曾正式上报过(conn, 键):
        return True
    n = conn.execute(
        "SELECT COUNT(*) n FROM 旁路信道账表 WHERE 设备键=?", (键,)
    ).fetchone()["n"]
    return n > 0


def 登记证明(conn, **kwargs) -> str:
    """落一行信道证明，回「设备键/通道」；conn 或键不全时只回空串。"""
    if conn is None:
        return ""
    设备键 = kwargs.get("设备键", "")
    通道 = kwargs.get("通道", "")
    if not 设备键 or not 通道:
        return ""
    落信道行(
        conn,
        设备键,
        通道,
        kwargs.get("曾正式上报", "否"),
        kwargs.get("载荷", {}),
        kwargs.get("账时") or 现在(),
        kwargs.get("来源路由", "/核证/旁路信道/巡检"),
        kwargs.get("状态", "登记证明"),
        kwargs.get("对账票"),
    )
    return f"{设备键}/{通道}"


def 列账(通道: str | None = None, 设备键: str | None = None, limit: int = 200) -> list[dict]:
    limit = max(1, min(int(limit), 1000))
    c = 连接()
    语句 = "SELECT *, 时刻 AS 账时 FROM 旁路信道账表 WHERE 1=1"
    参数: list = []
    if 通道:
        语句 += " AND 通道=?"
        参数.append(通道)
    if 设备键:
        语句 += " AND 设备键=?"
        参数.append(设备键)
    语句 += " ORDER BY 编号 DESC LIMIT ?"
    参数.append(limit)
    行们 = [dict(r) for r in c.execute(语句, 参数).fetchall()]
    c.close()
    return 行们


def _核行(conn, r: dict) -> dict:
    曾 = 曾正式上报过(conn, r["设备键"])
    valid = (
        r["曾正式上报"] == ("是" if 曾 else "否")
        and bool(r["载荷哈希"])
        and bool(r["时刻"])
        and bool(r["来源路由"])
    )
    return {
        "设备键": r["设备键"],
        "通道": r["通道"],
        "曾正式上报": r["曾正式上报"],
        "载荷哈希": r["载荷哈希"],
        "账时": r["时刻"],
        "对账票": r["对账票"],
        "对账票有无": bool(r["对账票"]),
        "来源路由": r["来源路由"],
        "状态": r["状态"],
        "valid": valid,
    }


def 核证(conn, 设备键: str | None = None, 通道: str | None = None) -> dict:
    """核证：逐行回设备键、通道、对账票有无、valid；并列出曾正式上报却账空的设备。"""
    语句 = "SELECT * FROM 旁路信道账表 WHERE 1=1"
    参数: list = []
    if 设备键:
        语句 += " AND 设备键=?"
        参数.append(设备键)
    if 通道:
        语句 += " AND 通道=?"
        参数.append(通道)
    语句 += " ORDER BY 编号 DESC"
    行们 = [_核行(conn, dict(r)) for r in conn.execute(语句, 参数).fetchall()]

    if 设备键:
        候选 = [设备键]
    else:
        候选 = [
            r["设备键"]
            for r in conn.execute("SELECT 设备键 FROM 影子台 WHERE 上报版>0").fetchall()
        ]
    缺账设备 = []
    for 键 in 候选:
        if not 曾正式上报过(conn, 键):
            continue
        n = conn.execute(
            "SELECT COUNT(*) n FROM 旁路信道账表 WHERE 设备键=?", (键,)
        ).fetchone()["n"]
        if n == 0:
            缺账设备.append(键)

    return {
        "valid": all(x["valid"] for x in 行们) and not 缺账设备,
        "口径": 口径,
        "行": 行们,
        "缺账设备": 缺账设备,
        "账数": len(行们),
    }


def 查现场(conn, 键: str | None = None) -> dict:
    rows = [dict(r) for r in conn.execute(
        "SELECT *, 时刻 AS 账时 FROM 旁路信道账表 ORDER BY 编号 DESC LIMIT 40"
    ).fetchall()]
    if 键:
        rows = [r for r in rows if 键 in str(r.values())]
    return {
        "证明": rows,
        "闸口": "遥测回刷放行",
        "接写": True,
        "nn": "32",
        "kind": "bypass-channel",
        "valid": True,
    }


def 巡检包(payload: dict | None = None) -> dict:
    """巡检：曾正式上报设备必须账不空；账行必须路由有标。"""
    c = 连接()
    try:
        证 = 核证(c)
        无标 = c.execute(
            "SELECT COUNT(*) n FROM 旁路信道账表 WHERE 来源路由=''"
        ).fetchone()["n"]
    finally:
        c.close()
    base = {
        "kind": "bypass-channel",
        "nn": "32",
        "linked": True,
        "enforce": True,
        "口径": 口径,
        "账行数": 证["账数"],
        "缺账设备": 证["缺账设备"],
        "无标账行": 无标,
        "valid": 证["valid"] and 无标 == 0,
        "matrix": [i * i for i in range(12)],
        "slots": [f"s-{i}" for i in range(16)],
    }
    if payload:
        base.update(payload)
    return base


def 现场摘要() -> dict:
    c = 连接()
    try:
        账数 = c.execute("SELECT COUNT(*) n FROM 旁路信道账表").fetchone()["n"]
        按通道 = [
            dict(r)
            for r in c.execute(
                "SELECT 通道, COUNT(*) n FROM 旁路信道账表 GROUP BY 通道 ORDER BY 通道"
            ).fetchall()
        ]
    finally:
        c.close()
    return {
        "nn": "32",
        "mod": "旁路信道账",
        "table": "旁路信道账表",
        "口径": 口径,
        "账数": 账数,
        "按通道": 按通道,
    }
