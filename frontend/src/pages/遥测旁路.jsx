import React, { useEffect, useState } from "react";
import { get, post } from "../api.js";

// 遥测账只含遥测通道；正式上报走影子台另一条路由，其信道行见「旁路信道监视」页。
const 通道全 = ["", "遥测", "心跳", "边缘"];

export default function 遥测旁路() {
  const [rows, setRows] = useState([]);
  const [总, set总] = useState(null);
  const [通道, set通道] = useState("");
  const [msg, setMsg] = useState("");
  const [对照, set对照] = useState(null);

  const 刷 = () => {
    const q = 通道 ? `?通道=${encodeURIComponent(通道)}` : "";
    return Promise.all([get("/遥测/账" + q), get("/遥测/总览")]).then(([a, b]) => {
      setRows(a);
      set总(b);
    });
  };

  useEffect(() => {
    刷().catch((e) => setMsg(String(e)));
  }, [通道]);

  return (
    <div>
      <h2 className="题">遥测旁路</h2>
      <p className="述">
        纯旁路口径：遥测只写信道账，不改在线态、不动期望/上报对齐。遥测与正式上报分路由、分表；通道可筛。
        正式上报不落本账，其信道行请到「旁路信道监视」页核对。
      </p>

      <div className="行">
        <label className="淡">通道</label>
        <select value={通道} onChange={(e) => set通道(e.target.value)}>
          {通道全.map((c) => (
            <option key={c} value={c}>
              {c || "全部"}
            </option>
          ))}
        </select>
        <button
          className="主钮"
          onClick={() =>
            post("/演示/遥测对照")
              .then((x) => {
                set对照(x);
                setMsg("离线仅遥测对照已跑：旁路不动在线/影子，正式上报才对齐");
                return 刷();
              })
              .catch((e) => setMsg(String(e)))
          }
        >
          跑离线仅遥测对照
        </button>
        <button className="铜钮" onClick={() => 刷().catch((e) => setMsg(String(e)))}>
          刷新
        </button>
        {msg && <span className="讯">{msg}</span>}
      </div>

      {总 && (
        <div className="带条">
          <div className="带项">
            <b>{总.总账}</b>
            <span>信道账</span>
          </div>
          <div className="带项">
            <b>{总.影响在线}</b>
            <span>影响在线</span>
          </div>
          <div className="带项">
            <b>{总.影子变更}</b>
            <span>影子变更</span>
          </div>
          <div className="带项">
            <b>{总.口径}</b>
            <span>口径</span>
          </div>
          {总.按通道.map((x) => (
            <div className="带项" key={x.通道}>
              <b>{x.n}</b>
              <span>{x.通道}</span>
            </div>
          ))}
        </div>
      )}

      {对照 && (
        <div className="旁证">
          {Object.entries(对照.断言).map(([k, v]) => (
            <div className={v ? "好" : "坏"} key={k}>
              {v ? "✓" : "✗"} {k}
            </div>
          ))}
        </div>
      )}

      <table>
        <thead>
          <tr>
            <th>账号</th>
            <th>设备</th>
            <th>通道</th>
            <th>序</th>
            <th>观测在线</th>
            <th>影响在线</th>
            <th>影子变更</th>
            <th>valid</th>
            <th>来源路由</th>
            <th>入账时</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.账号}>
              <td>{r.账号}</td>
              <td>
                {r.设备键}
                <div className="淡">{r.观测对齐}</div>
              </td>
              <td className="好">{r.通道}</td>
              <td>{r.序号}</td>
              <td className={r.观测在线 === "在线" ? "好" : "淡"}>{r.观测在线}</td>
              <td className={r.是否影响在线 ? "坏" : "好"}>{r.是否影响在线 ? "是" : "否"}</td>
              <td className={r.影子是否变更 ? "坏" : "好"}>{r.影子是否变更 ? "是" : "否"}</td>
              <td className={r.valid ? "好" : "坏"}>{r.valid ? "真" : "假"}</td>
              <td className="淡">{r.来源路由}</td>
              <td className="淡">{r.入账时}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length === 0 && <p className="淡">该通道暂无账。</p>}
    </div>
  );
}
