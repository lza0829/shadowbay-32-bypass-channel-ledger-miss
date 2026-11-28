# 影湾 Shadowbay

系统与底层 · IoT 开发底座。

- 前端 http://127.0.0.1:7100
- 接口 http://127.0.0.1:12100

```powershell
docker compose up -d --build
```

本机开发：

```powershell
# 后端
cd backend
pip install -r requirements.txt
$env:预置目录 = (Resolve-Path ..\fixtures)
uvicorn app.main:app --reload --port 12100

# 前端
cd frontend
npm install
npm run dev
```

## 遥测旁路

口径：**纯旁路** —— 遥测只写信道账，不改在线态、不动期望/上报对齐。

- 入账：`POST /遥测/入账`（`设备键`、`通道`、`载荷`、可选 `序号`）
- 查账：`GET /遥测/账?通道=遥测&设备键=...`；总览 `GET /遥测/总览`；通道登记 `GET /遥测/通道`
- 演示：`POST /演示/遥测对照`（离线 → 仅遥测 → 正式上报，附断言）
- 页面：入口导航「遥测旁路」

遥测与正式上报分路由、分表：`/遥测/入账 → 遥测账`，`/影子台/上报 → 影子台`。
同一设备序号严格递增，并发同序号只成功一条，其余 409 失败闭；未知/正式上报通道 400 拒收。

```powershell
cd backend
pip install -r requirements.txt -r requirements-dev.txt
pytest tests -q
```

