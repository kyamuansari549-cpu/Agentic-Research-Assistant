import { useEffect, useState } from "react";
import { LibraryEditor } from "./LibraryEditor";
import { fetchReports, deleteReport } from "../api";

function TrashIcon() {
  return (
    <svg
      width="13"
      height="13"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <polyline points="3 6 5 6 21 6" />
      <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" />
      <path d="M10 11v6" />
      <path d="M14 11v6" />
      <path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2" />
    </svg>
  );
}

function ChevronDown() {
  return (
    <svg className="chev" width="14" height="14" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
      aria-hidden="true">
      <polyline points="6 9 12 15 18 9" />
    </svg>
  );
}

/**
 * HistorySidebar — renders as a collapsible "Chats and tasks" section
 * INSIDE the left sidebar, Claude-style.
 */
export default function HistorySidebar({ onSelect, refreshKey, activeId, onNavigate }) {
  const [reports, setReports] = useState([]);
  const [deletingId, setDeletingId] = useState(null);
  const [open, setOpen] = useState(true);

  const [starred, setStarred] = useState(false);
  const [search, setSearch] = useState("");
  const [cursor, setCursor] = useState("");
  const [retry, setRetry] = useState(0);
  const [status, setStatus] = useState("loading");
  const [more, setMore] = useState(false);
  useEffect(() => { setCursor(""); }, [refreshKey]);
  useEffect(() => {
    let current = true;
    setStatus("loading");
    if (!cursor) setReports([]);
    const timer = setTimeout(() => {
      fetchReports(search, cursor, starred).then(rows => {
        if (!current) return;
        setReports(prev => cursor ? [...prev, ...rows] : rows);
        setMore(rows.length === 50);
        setStatus("ready");
      }).catch(() => { if (current) setStatus("error"); });
    }, search ? 250 : 0);
    return () => { current = false; clearTimeout(timer); };
  }, [search, cursor, refreshKey, retry, starred]);

  async function handleDelete(e, reportId) {
    // Stop the click from bubbling up to the parent history-item
    // button, which would otherwise also fire onSelect() and open
    // the report we're about to delete.
    e.stopPropagation();

    const confirmed = window.confirm("Delete this report? This can't be undone.");
    if (!confirmed) return;

    setDeletingId(reportId);
    try {
      await deleteReport(reportId);
      setReports((prev) => prev.filter((r) => r.id !== reportId));
    } catch (err) {
      window.alert("Couldn't delete this report. Please try again.");
    } finally {
      setDeletingId(null);
    }
  }

  function handleSelect(id) {
    onSelect(id);
    if (onNavigate) onNavigate();
  }

  return (
    <section className={`history-section ${open ? "" : "history-section--closed"}`}>
      <button
        className="history-section-head"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
      >
        Chats and tasks
        <ChevronDown />
      </button>
      <div className="history-scroll">
        <input type="search" aria-label="Search reports" placeholder="Search reports" maxLength={300}
          className="history-filter" value={search} onChange={e => { setSearch(e.target.value); setCursor(""); }} />
        <label className="history-empty"><input type="checkbox" checked={starred} onChange={e => {setStarred(e.target.checked);setCursor("");}} /> Favourites only</label>
        {reports.length === 0 && status === "ready" ? (
          <p className="history-empty">{search || starred ? "No matching reports." : "No reports yet — run a query to see it here."}</p>
        ) : (
          <ul className="history-list">
            {reports.map((r) => (
              <li key={r.id} className="history-row">
                <button
                  className={`history-item ${activeId === r.id ? "history-item--active" : ""}`}
                  onClick={() => handleSelect(r.id)}
                  title={r.query}
                >
                  <span className="history-query">{r.starred ? "★ " : ""}{r.folder && r.folder + " / "}{r.title || r.query}</span>
                </button>
                <LibraryEditor row={r} reload={() => { setCursor(""); setRetry(n => n + 1); }} />
                <button
                  className="history-delete-btn"
                  onClick={(e) => handleDelete(e, r.id)}
                  disabled={deletingId === r.id}
                  aria-label={`Delete report: ${r.query}`}
                  title="Delete this report"
                >
                  <TrashIcon />
                </button>
              </li>
            ))}
          </ul>
        )}
        {status === "loading" && <p role="status" className="history-empty">Loading…</p>}
        {status === "error" && <button className="history-item" onClick={() => setRetry(n => n+1)}>History unavailable · Retry</button>}
        {status === "ready" && more && reports.length > 0 && <button className="history-item" onClick={() => {
          const last = reports.at(-1);
          setCursor(last.created_at + ":" + last.id);
        }}>Load older reports</button>}
      </div>
    </section>
  );
}
