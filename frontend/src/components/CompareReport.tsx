import { useState } from "react";
import { fetchReports } from "../api";
type Row = {id:string;query:string};
export function CompareReport({reportId, value, select}:{reportId:string;value:string;select:(id:string)=>void}) {
  const [rows,setRows] = useState<Row[]>([]);
  const [status,setStatus] = useState("");
  async function load() {
    setStatus("Loading…");
    try {
      const list:Row[] = (await fetchReports()).filter((r:Row) => r.id !== reportId);
      setRows(list);
      setStatus(list.length ? "" : "No other recent reports.");
    } catch { setStatus("Could not load reports. Reopen to retry."); }
  }
  return <details className="compare-report no-print" onToggle={e => { if(e.currentTarget.open) void load(); }}>
    <summary>{value ? "Follow-ups include a second report" : "Compare with another report"}</summary>
    <label>Include evidence from a recent report in your next questions
      <select value={value} onChange={e=>select(e.target.value)}>
        <option value="">Only this report</option>
        {rows.map(r=><option key={r.id} value={r.id}>{r.query}</option>)}
      </select>
    </label>
    <small role="status">{status}</small>
  </details>;
}
