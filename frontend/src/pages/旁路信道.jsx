import React, { useEffect, useState } from "react";
import { get, post } from "../api.js";

// 旁路监视页：监视信道账表（含正式上报落行），与正式上报页（影子台）入口分离。
const 通道项 = ["", "遥测", "心跳", "边缘", "正式上报"];

export default function 页旁路信道() {
  const [账, set账] = useState([]);
  const [证, set证] = useState(null);
  const [通道, set通道] = useState("");
  const [设备键, set设备键] = useState("");
  const [msg, setMsg] = useState("");

  const 查询串 = () => {
    const p = new URLSearchParams();
    if (通道) p.set("通道", 通道);
    if (设备键.trim()) p.set("设备键", 设备键.trim());
    const s = p.toString();
    return s ? `?${s}` : "";
  };

  const 刷 = () =>
    Promise.all([get(`/旁路信道/账${查询串()}`), get(`/核证/旁路信道${查询串()}`)])
      .then(([a, b]) => {
        set账(a);
        set证(b);
      })
      .catch((e) => setMsg(String(e.message || e)));

  useEffect(() => {
    刷();
  }, [通道]);

  return (
    <div>
      <h1 className="题">旁路信道监视</h1>
      <p className="述">
        信道账表臂：正式上报成功即落信道行，其后遥测必须消化（设备键+通道）该行；缺账则遥测失败闭，
        不改在线、不改期望。正式上报请走「影子台」页，本页只监视信道账，与正式上报入口分离。
      </p>

      <div className="行">
        <label className="淡">通道</label>
        <select value={通道} onChange={(e) => set通道(e.target.value)}>
          {通道项.map((c) => (
            <option key={c} value={c}>
              {c || "全部"}
            </option>
          ))}
        </select>
        <label className="淡">设备键</label>
        <input
          value={设备键}
          onChange={(e) => set设备键(e.target.value)}
          placeholder="如 dev-bay-01"
        />
        <button className="主钮" onClick={() => 刷()}>
          查询
        </button>
        <button
          className="铜钮"
          onClick={() =>
            post("/核证/旁路信道/巡检", {})
              .then((x) => setMsg(`巡检：valid=${x.valid}，缺账设备 ${x.缺账设备.length} 台`))
              .catch((e) => setMsg(String(e.message || e)))
          }
        >
          巡检
        </button>
        {msg && <span className="讯">{msg}</span>}
      </div>

      {证 && (
        <div className="带条">
          <div className="带项">
            <b className={证.valid ? "好" : "坏"}>{证.valid ? "真" : "假"}</b>
            <span>核证 valid</span>
          </div>
          <div className="带项">
            <b>{证.账数}</b>
            <span>信道行</span>
          </div>
          <div className="带项">
            <b className={证.缺账设备.length ? "坏" : "好"}>{证.缺账设备.length}</b>
            <span>缺账设备</span>
          </div>
          <div className="带项">
            <b>{证.口径}</b>
            <span>口径</span>
          </div>
        </div>
      )}
      {证 && 证.缺账设备.length > 0 && (
        <p className="坏">曾正式上报却账空：{证.缺账设备.join("、")}（遥测已失败闭，需对账票补账）</p>
      )}

      <table>
        <thead>
          <tr>
            <th>设备键</th>
            <th>通道</th>
            <th>曾正式上报</th>
            <th>载荷哈希</th>
            <th>对账票</th>
            <th>状态</th>
            <th>来源路由</th>
            <th>账时</th>
          </tr>
        </thead>
        <tbody>
          {账.map((r) => (
            <tr key={r.编号}>
              <td>{r.设备键}</td>
              <td className={r.通道 === "正式上报" ? "好" : ""}>{r.通道}</td>
              <td className={r.曾正式上报 === "是" ? "好" : "淡"}>{r.曾正式上报}</td>
              <td className="淡">{r.载荷哈希}</td>
              <td className={r.对账票 ? "好" : "淡"}>{r.对账票 || "无"}</td>
              <td>{r.状态}</td>
              <td className="淡">{r.来源路由}</td>
              <td className="淡">{r.账时}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {账.length === 0 && <p className="淡">该通道暂无信道行。</p>}
    </div>
  );
}
