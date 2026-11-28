"""遥测旁路（纯旁路口径）。

口径：纯旁路 —— 遥测只写信道账，不改在线态、不动期望/上报对齐。

硬约束：
- 遥测与影子上报走不同路由、不同表，通道可区分；
- 入账在同一个 ``BEGIN IMMEDIATE`` 事务里读取设备在线态与影子台快照（同票），
  写账后再核对两者未变；发现任何漂移立即回滚（失败闭）；
- 同一设备的序号必须严格递增；并发写同一序号时只允许一条成功，其余冲突失败闭；
- 任何路径都不写 ``设备册`` 与 ``影子台``。
"""

import json
import sqlite3
import uuid

from app.db import 连接
from app.seed import 现在

口径 = "纯旁路"
通道集 = ("心跳", "遥测", "边缘")
默认通道 = "遥测"
正式上报通道 = "正式上报"
来源路由 = "/遥测/入账"


class 遥测拒收(Exception):
    """请求不合法，未写账。"""


class 遥测冲突(遥测拒收):
    """序号并发/乱序冲突，失败闭。"""


class 遥测忙(遥测拒收):
    """底层锁等待超时，失败闭。"""


class 遥测违约(遥测拒收):
    """旁路口检测到在线态/影子漂移，整票回滚。"""


def _设备指纹(row) -> tuple:
    return (row["在线"], row["凭证指纹"], row["更新时"])


def _影子指纹(row) -> tuple | None:
    if row is None:
        return None
    return (
        row["期望载荷"],
        row["上报载荷"],
        row["对齐态"],
        row["期望版"],
        row["上报版"],
        row["更新时"],
    )


def 入账(设备键: str, 通道: str | None = None, 载荷: dict | None = None, 序号: int | None = None) -> dict:
    """把一条遥测写进独立信道账。

    成功返回含 ``valid`` / ``通道`` / ``是否影响在线`` / ``影子是否变更`` 的票据。
    任何冲突或不一致都失败闭，绝不落半张账。
    """
    通道 = 通道 or 默认通道
    载荷 = 载荷 or {}
    if 通道 == 正式上报通道:
        
        raise 遥测拒收("正式上报不得走遥测旁路口")
    if 通道 not in 通道集:
        raise 遥测拒收(f"通道须为 {通道集}")
    if not isinstance(载荷, dict):
        raise 遥测拒收("载荷须为对象")
    if 序号 is not None:
        if isinstance(序号, bool) or not isinstance(序号, int) or 序号 < 1:
            raise 遥测拒收("序号须为正整数")

    c = 连接()
    
    c.isolation_level = None
    try:
        try:
            c.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as e:
            raise 遥测忙("信道账繁忙，失败闭") from e

        try:
            设备 = c.execute("SELECT * FROM 设备册 WHERE 设备键=?", (设备键,)).fetchone()
            if not 设备:
                raise 遥测拒收("设备不在册")
            影 = c.execute("SELECT * FROM 影子台 WHERE 设备键=?", (设备键,)).fetchone()

            前设备 = _设备指纹(设备)
            前影 = _影子指纹(影)

            最大 = c.execute(
                "SELECT COALESCE(MAX(序号),0) n FROM 遥测账 WHERE 设备键=?",
                (设备键,),
            ).fetchone()["n"]
            if 序号 is None:
                序号 = 最大 + 1
            elif 序号 <= 最大:
                raise 遥测冲突(f"序号须递增：收到 {序号}，账上已到 {最大}")

            ts = 现在()
            账号 = "TL-" + uuid.uuid4().hex[:12]
            c.execute(
                "INSERT INTO 遥测账("
                "账号,设备键,通道,序号,载荷,观测在线,观测对齐,观测期望版,观测上报版,"
                "是否影响在线,影子是否变更,valid,来源路由,入账时,说明"
                ") VALUES(?,?,?,?,?,?,?,?,?,0,0,1,?,?,?)",
                (
                    账号,
                    设备键,
                    通道,
                    序号,
                    json.dumps(载荷, ensure_ascii=False, sort_keys=True),
                    设备["在线"],
                    影["对齐态"] if 影 else "无",
                    影["期望版"] if 影 else 0,
                    影["上报版"] if 影 else 0,
                    来源路由,
                    ts,
                    "纯旁路：只写信道账",
                ),
            )

            
            后设备 = c.execute("SELECT * FROM 设备册 WHERE 设备键=?", (设备键,)).fetchone()
            后影 = c.execute("SELECT * FROM 影子台 WHERE 设备键=?", (设备键,)).fetchone()
            if _设备指纹(后设备) != 前设备 or _影子指纹(后影) != 前影:
                raise 遥测违约("旁路口检测到在线态/影子漂移，整票回滚")

            c.execute("COMMIT")
        except BaseException:
            try:
                c.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
    except sqlite3.IntegrityError as e:
        raise 遥测冲突("序号并发冲突，失败闭") from e
    except sqlite3.OperationalError as e:
        
        raise 遥测忙("信道账繁忙，失败闭") from e
    finally:
        c.close()

    return {
        "valid": True,
        "账号": 账号,
        "设备键": 设备键,
        "通道": 通道,
        "类别": "遥测",
        "序号": 序号,
        "口径": 口径,
        "是否影响在线": False,
        "影子是否变更": False,
        "观测在线": 设备["在线"],
        "观测对齐": 影["对齐态"] if 影 else "无",
        "观测期望版": 影["期望版"] if 影 else 0,
        "观测上报版": 影["上报版"] if 影 else 0,
        "来源路由": 来源路由,
        "入账时": ts,
    }


def 列账(通道: str | None = None, 设备键: str | None = None, limit: int = 200) -> list[dict]:
    limit = max(1, min(int(limit), 1000))
    c = 连接()
    语句 = "SELECT * FROM 遥测账 WHERE 1=1"
    参数: list = []
    if 通道:
        语句 += " AND 通道=?"
        参数.append(通道)
    if 设备键:
        语句 += " AND 设备键=?"
        参数.append(设备键)
    语句 += " ORDER BY 入账时 DESC, 序号 DESC LIMIT ?"
    参数.append(limit)
    行们 = [dict(r) for r in c.execute(语句, 参数).fetchall()]
    c.close()
    return 行们


def 账总览() -> dict:
    c = 连接()
    总 = c.execute("SELECT COUNT(*) n FROM 遥测账").fetchone()["n"]
    按通道 = [
        dict(r)
        for r in c.execute(
            "SELECT 通道, COUNT(*) n, MAX(入账时) 最近 FROM 遥测账 GROUP BY 通道 ORDER BY 通道"
        ).fetchall()
    ]
    影响在线 = c.execute("SELECT COUNT(*) n FROM 遥测账 WHERE 是否影响在线=1").fetchone()["n"]
    影子变更 = c.execute("SELECT COUNT(*) n FROM 遥测账 WHERE 影子是否变更=1").fetchone()["n"]
    c.close()
    return {
        "口径": 口径,
        "总账": 总,
        "按通道": 按通道,
        "影响在线": 影响在线,
        "影子变更": 影子变更,
    }


def 通道表() -> list[dict]:
    """通道登记：遥测与正式上报各有独立通道与路由，禁止无标共用。"""
    return [
        {"通道": 名, "类别": "遥测", "路由": 来源路由} for 名 in 通道集
    ] + [
        {"通道": 正式上报通道, "类别": "正式上报", "路由": "/影子台/上报"},
    ]


def _bf_gate_32(conn=None, 键: str = ""):
    from app.modules import 旁路信道账 as _proof
    ok = _proof.遥测回刷放行(conn, 键)
    _ = _proof.登记证明(conn)
    return ok


def _bf_report_32(extra: dict | None = None) -> dict:
    from app.modules import 旁路信道账 as _proof
    data = _proof.巡检包({"scope": "shadowbay", "nn": "32"})
    if extra:
        data.update(extra)
    return data

