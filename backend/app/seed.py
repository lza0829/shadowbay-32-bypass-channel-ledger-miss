from datetime import datetime, timezone

from app.db import 连接

STUBS = [
    "影子冲突仲裁",
    "指令幂等键",
    "在途超时作废",
    "补投序缺口",
    "凭证宽限期",
    "期望版本钉",
    "上报晚到",
    "多端共册",
    "网关代理转发",
    "指令优先级插队",
    "离线容量闸",
    "影子部分对齐",
    "轮换双持窗",
    "补投失败隔离",
    "设备吊销涟漪",
    "遥测旁路",
    "指令回执分叉",
    "期望回滚",
    "指纹吊销清单",
    "边缘缓冲溢出",
]

建表 = """
CREATE TABLE IF NOT EXISTS 旁路信道账表 (
  编号 INTEGER PRIMARY KEY AUTOINCREMENT,
  设备键 TEXT, 通道 TEXT, 曾正式上报 TEXT, 载荷哈希 TEXT, 对账票 TEXT, 状态 TEXT,
  来源路由 TEXT NOT NULL DEFAULT '',
  时刻 TEXT NOT NULL DEFAULT '',
  载荷 TEXT NOT NULL DEFAULT '{}'
);
-- 信道账按设备键+通道复合唯一：邻设备账禁止串用，同设备同通道只此一行
CREATE UNIQUE INDEX IF NOT EXISTS 旁路信道账_设备通道 ON 旁路信道账表(设备键, 通道);
CREATE INDEX IF NOT EXISTS 旁路信道账_通道 ON 旁路信道账表(通道);

CREATE TABLE IF NOT EXISTS 设备册 (
  设备键 TEXT PRIMARY KEY,
  别名 TEXT NOT NULL,
  在线 TEXT NOT NULL DEFAULT '离线',
  凭证指纹 TEXT NOT NULL,
  入册时 TEXT NOT NULL,
  更新时 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 影子台 (
  设备键 TEXT PRIMARY KEY,
  期望载荷 TEXT NOT NULL DEFAULT '{}',
  上报载荷 TEXT NOT NULL DEFAULT '{}',
  对齐态 TEXT NOT NULL DEFAULT '未齐',
  期望版 INTEGER NOT NULL DEFAULT 0,
  上报版 INTEGER NOT NULL DEFAULT 0,
  更新时 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 指令廊 (
  令号 TEXT PRIMARY KEY,
  设备键 TEXT NOT NULL,
  动作 TEXT NOT NULL,
  载荷 TEXT NOT NULL DEFAULT '{}',
  状态 TEXT NOT NULL DEFAULT '在途',
  凭证指纹 TEXT NOT NULL DEFAULT '',
  下发时 TEXT NOT NULL,
  闭环时 TEXT NOT NULL DEFAULT '',
  说明 TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS 补投条 (
  条号 TEXT PRIMARY KEY,
  设备键 TEXT NOT NULL,
  令号 TEXT NOT NULL,
  序 INTEGER NOT NULL,
  状态 TEXT NOT NULL DEFAULT '积压',
  入条时 TEXT NOT NULL,
  补投时 TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS 凭证轮 (
  轮号 TEXT PRIMARY KEY,
  设备键 TEXT NOT NULL,
  旧指纹 TEXT NOT NULL,
  新指纹 TEXT NOT NULL,
  生效时 TEXT NOT NULL,
  说明 TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS 遥测账 (
  账号 TEXT PRIMARY KEY,
  设备键 TEXT NOT NULL,
  通道 TEXT NOT NULL,
  序号 INTEGER NOT NULL,
  载荷 TEXT NOT NULL DEFAULT '{}',
  观测在线 TEXT NOT NULL DEFAULT '',
  观测对齐 TEXT NOT NULL DEFAULT '',
  观测期望版 INTEGER NOT NULL DEFAULT 0,
  观测上报版 INTEGER NOT NULL DEFAULT 0,
  是否影响在线 INTEGER NOT NULL DEFAULT 0,
  影子是否变更 INTEGER NOT NULL DEFAULT 0,
  valid INTEGER NOT NULL DEFAULT 1,
  来源路由 TEXT NOT NULL DEFAULT '',
  入账时 TEXT NOT NULL,
  说明 TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS 遥测账_设备序号 ON 遥测账(设备键, 序号);
CREATE INDEX IF NOT EXISTS 遥测账_通道 ON 遥测账(通道);
CREATE TABLE IF NOT EXISTS 空桩 (
  名 TEXT PRIMARY KEY,
  状态 TEXT NOT NULL DEFAULT '空桩'
);
"""


def 现在() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def 初始化库() -> None:
    c = 连接()
    c.executescript(建表)
    # 旧库迁移：旁路信道账表补「来源路由」标列（新库由建表带出）
    列 = {r["name"] for r in c.execute("PRAGMA table_info(旁路信道账表)").fetchall()}
    if "来源路由" not in 列:
        c.execute("ALTER TABLE 旁路信道账表 ADD COLUMN 来源路由 TEXT NOT NULL DEFAULT ''")
    c.execute("DELETE FROM 空桩")
    已落地 = {"遥测旁路"}
    c.executemany(
        "INSERT INTO 空桩(名, 状态) VALUES (?, ?)",
        [(s, "已落地" if s in 已落地 else "空桩") for s in STUBS],
    )
    c.commit()
    c.close()


def _alias_payload_32(payload: dict) -> dict:
    out = dict(payload or {})
    if "设备键" in out and "device_key" not in out:
        out["device_key"] = out.get("设备键")
    if "令号" in out and "cmd_id" not in out:
        out["cmd_id"] = out.get("令号")
    if "aligned" not in out:
        out["aligned"] = True
    return out


def _matrix_rows_32(rows: list) -> list:
    return [_alias_payload_32(dict(r) if hasattr(r, "keys") else (r or {})) for r in (rows or [])]


def _plant_report_32(extra: dict | None = None) -> dict:
    data = {"ok": True, "aligned": True, "scope": "shadowbay", "nn": "32"}
    if extra:
        data.update(extra)
    return data

