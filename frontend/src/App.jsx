import { useState, useRef, useEffect } from "react";
import { motion, AnimatePresence, MotionConfig } from "framer-motion";
import { EASE, DUR, staggerParent, riseChild, viewMotion, Rise } from "./components/motion.jsx";
import Composer from "./components/Composer.jsx";
import AgentTimeline from "./components/AgentTimeline.jsx";
import ReportView from "./components/ReportView.jsx";
import HistorySidebar from "./components/HistorySidebar.jsx";
import { lazy, Suspense } from "react";
import { useTheme } from "./hooks/useTheme";
import { CompareReport } from "./components/CompareReport";
const ToolsPanel = lazy(() => import("./components/ToolsPanel.jsx"));
import ReactMarkdown from "react-markdown";
import { startResearch, streamResearch, cancelResearch, fetchMe, loginUrl, fetchReport, askFollowUp } from "./api";

import { Mark as BrandMark, Preview, Suggestions, Icon } from "./components/Workspace";


function PlusIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" aria-hidden="true">
      <line x1="12" y1="5" x2="12" y2="19" />
      <line x1="5" y1="12" x2="19" y2="12" />
    </svg>
  );
}

function CollapseIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
      aria-hidden="true">
      <rect x="3" y="3" width="18" height="18" rx="2" />
      <polyline points="14 9 9 12 14 15" />
    </svg>
  );
}

function ExpandIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
      aria-hidden="true">
      <rect x="3" y="3" width="18" height="18" rx="2" />
      <polyline points="10 9 15 12 10 15" />
    </svg>
  );
}

function SunIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
      <circle cx="12" cy="12" r="4" />
      <line x1="12" y1="2" x2="12" y2="5" />
      <line x1="12" y1="19" x2="12" y2="22" />
      <line x1="2" y1="12" x2="5" y2="12" />
      <line x1="19" y1="12" x2="22" y2="12" />
      <line x1="4.9" y1="4.9" x2="7" y2="7" />
      <line x1="17" y1="17" x2="19.1" y2="19.1" />
      <line x1="4.9" y1="19.1" x2="7" y2="17" />
      <line x1="17" y1="7" x2="19.1" y2="4.9" />
    </svg>
  );
}

function MoonIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
      aria-hidden="true">
      <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />
    </svg>
  );
}

function SignOutIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
      aria-hidden="true">
      <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
      <polyline points="16 17 21 12 16 7" />
      <line x1="21" y1="12" x2="9" y2="12" />
    </svg>
  );
}

function ChevronUpIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"
      aria-hidden="true">
      <polyline points="18 15 12 9 6 15" />
    </svg>
  );
}

const NAV_ITEMS = [
  { key: "research",   label: "Research",        icon: (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>
    </svg>
  )},
  { key: "paraphrase", label: "Paraphrase",       icon: (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/>
    </svg>
  )},
  { key: "plagiarism", label: "Plagiarism Check",  icon: (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>
    </svg>
  )},
  { key: "ai-detect",  label: "Writing Style",     icon: (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <rect x="3" y="3" width="18" height="18" rx="2"/><path d="M9 9h.01M15 9h.01M9 15h6"/>
    </svg>
  )},
  { key: "pdf-chat",   label: "PDF Chat",          icon: (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/>
    </svg>
  )},
  { key: "summarize",  label: "Summarize",         icon: (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/>
      <line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/>
    </svg>
  )},
  { key: "gaps",       label: "Research Gaps",     icon: (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>
    </svg>
  )},
];

const TOOL_META = {
  paraphrase: { title: "Paraphrase",        subtitle: "Rewrite text in an academic, casual, or concise style." },
  plagiarism: { title: "Plagiarism Check",  subtitle: "Check up to six long sentences for verbatim matches on the public web." },
  "ai-detect":{ title: "Writing Style",      subtitle: "Explore sentence variation, common phrases and transitions in English." },
  "pdf-chat": { title: "PDF Chat",          subtitle: "Upload a PDF and ask questions about its contents." },
  summarize:  { title: "Summarize",         subtitle: "Condense long text into clear key points." },
  gaps:       { title: "Research Gaps",     subtitle: "Surface open questions and future research directions." },
};

const DEFAULTS = {mode: "deep", scope: "all", format: "report"};

export default function App() {
  const [session, setSession] = useState(0);
  return <Workspace key={session} reset={() => setSession(n => n + 1)} />;
}

function Elapsed({ started }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);
  const seconds = Math.max(0, Math.floor((now - started) / 1000));
  return <span title="Elapsed since submission" style={{fontVariantNumeric:"tabular-nums"}}>
    {Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")}
  </span>;
}

function Workspace({ reset }) {
  const [started, setStarted] = useState(Date.now);
  const [user, setUser] = useState(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [backendSlow, setBackendSlow] = useState(false);
  const [preview, setPreview] = useState(null);
  const [options, setOptions] = useState(DEFAULTS);
  function saveDraft() {
    sessionStorage.setItem("guest-draft", JSON.stringify({query, options, activePage, time: Date.now()}));
  }
  const pdfPicker = useRef(null);
  const [pendingPdf, setPendingPdf] = useState(null);
  function attach() {
    if (user) return pdfPicker.current.click();
    goToPage("pdf-chat");
    if (!user) setPreview("login");
  }
  const [activePage, setActivePage] = useState("research");
  const [sidebarOpen, setSidebarOpen] = useState(false);       // mobile drawer
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false); // desktop collapse

  const [query, setQuery] = useState("");
  const [submittedQuery, setSubmittedQuery] = useState(""); // shown as the user bubble
  const [steps, setSteps] = useState([]);
  const [report, setReport] = useState("");
  const [metadata, setMetadata] = useState({});
  const jobRef = useRef(null);
  const generation = useRef(0);
  const [chartPath, setChartPath] = useState(null);
  const [isRunning, setIsRunning] = useState(false);
  const [hasStarted, setHasStarted] = useState(false);
  const [activityOpen, setActivityOpen] = useState(false); // agent activity collapsed by default
  const [error, setError] = useState(null);
  const [errorRetryable, setErrorRetryable] = useState(false);
  const showError = (message, retryable = false) => {
    setError(message);
    setErrorRetryable(retryable);
  };
  const clearError = () => {
    setError(null);
    setErrorRetryable(false);
  };
  const [historyRefreshKey, setHistoryRefreshKey] = useState(0);
  const [activeReportId, setActiveReportId] = useState(null);
  const [followUps, setFollowUps] = useState([]); // [{role, content}]
  const [followUpLoading, setFollowUpLoading] = useState(false);
  const { isLight, toggleTheme } = useTheme();
  const [compareId, setCompareId] = useState("");
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const userMenuRef = useRef(null);
  const closeStreamRef = useRef(null);
  const messagesRef = useRef(null);

  useEffect(() => {
    const pane = messagesRef.current;
    if (!pane) return;
    pane.scrollTop = followUps.length ? pane.scrollHeight : 0;
  }, [followUps, submittedQuery]);



  /* Account popover: close on outside tap or Escape */
  useEffect(() => {
    if (!userMenuOpen) return;
    function onPointerDown(e) {
      if (userMenuRef.current && !userMenuRef.current.contains(e.target))
        setUserMenuOpen(false);
    }
    function onKeyDown(e) {
      if (e.key === "Escape") setUserMenuOpen(false);
    }
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [userMenuOpen]);

  useEffect(() => {
    const token = new URLSearchParams(window.location.hash.slice(1)).get("token");
    localStorage.removeItem("token");
    if (token) {
      sessionStorage.setItem("token", token);
      window.history.replaceState({}, "", window.location.pathname);
    }
    let active = true;
    const timer = setTimeout(() => setBackendSlow(true), 3000);
    fetchMe().then(account => {
      if (!active) return;
      setUser(account);
      setAuthChecked(true);
      if (account) {
        const draft = sessionStorage.getItem("guest-draft");
        sessionStorage.removeItem("guest-draft");
        if (draft) {
          const saved = JSON.parse(draft);
          if (Date.now() - saved.time < 1800000) {
            setQuery(saved.query);
            setOptions(saved.options);
            setActivePage(saved.activePage);
          }
        }
        const pending = sessionStorage.getItem("job-" + account.id);
        if (pending) {
          const { jobId, question, started } = JSON.parse(pending);
          setStarted(started || Date.now());
          setSubmittedQuery(question);
          setHasStarted(true);
          connect(jobId, account.id);
        }
      }
    });
    return () => {
      active = false;
      clearTimeout(timer);
      stopStream();
    };
  }, []);

  function handleLogout() {
    if (jobRef.current) cancelResearch(jobRef.current);
    stopStream();
    sessionStorage.removeItem("job-" + user.id);
    sessionStorage.removeItem("token");
    reset();
  }

  function stopStream() {
    generation.current++;
    closeStreamRef.current?.();
    closeStreamRef.current = null;
  }

  function handleNewChat() {
    stopStream();
    setQuery("");
    setSubmittedQuery("");
    setSteps([]);
    setReport("");
    setMetadata({});
    setFollowUpLoading(false);
    setChartPath(null);
    setIsRunning(false);
    setHasStarted(false);
    clearError();
    setActiveReportId(null);
    setFollowUps([]); setCompareId("");
    setActivePage("research");
    setOptions(DEFAULTS);
    setSidebarOpen(false);
  }

  function goToPage(key) {
    if (key !== activePage) clearError();
    setActivePage(key);
    setSidebarOpen(false);
  }

  function connect(jobId, userId) {
    stopStream();
    const run = generation.current;
    jobRef.current = jobId;
    setSteps([]);
    setIsRunning(true);
    clearError();
    function finish() {
      setIsRunning(false);
      jobRef.current = null;
      sessionStorage.removeItem("job-" + userId);
    }
    closeStreamRef.current = streamResearch(jobId, {
      onReset: () => setSteps([]),
      onStep: step => {
        if (run === generation.current) setSteps(prev => [...prev, step]);
      },
      onFinal: final => {
        if (run !== generation.current) return;
        finish();
        setReport(final.report);
        setChartPath(final.chart_path);
        setMetadata(final.metadata || {});
        setActiveReportId(final.report_id);
        setHistoryRefreshKey(k => k + 1);
      },
      onError: (message, retryable = false) => {
        if (run !== generation.current) return;
        if (!retryable) finish();
        setIsRunning(false);
        showError(message, retryable);
      },
    });
  }

  function handleSubmit() {
    return runResearch(query.trim(), options);
  }

  async function runResearch(question, requestOptions) {
    if (!question) return;
    if (!user) return setPreview("login");
    stopStream();
    const run = generation.current;
    setSubmittedQuery(question);
    setQuery("");
    setSteps([]); setReport(""); setChartPath(null); setMetadata({});
    jobRef.current = null;
    const started = Date.now();
    setStarted(started);
    clearError(); setIsRunning(true); setHasStarted(true);
    setActivityOpen(false); setActiveReportId(null); setFollowUps([]); setCompareId("");
    try {
      const jobId = await startResearch(question, requestOptions);
      if (run !== generation.current) {
        cancelResearch(jobId);
        return;
      }
      sessionStorage.setItem("job-" + user.id, JSON.stringify({ jobId, question, started }));
      connect(jobId, user.id);
    } catch (err) {
      if (run !== generation.current) return;
      showError(err.message === "UNAUTHENTICATED" ? "Please sign in again." : err.message);
      setIsRunning(false);
      setQuery(question);
    }
  }

  const [stopping, setStopping] = useState(false);
  async function handleStop() {
    if (stopping) return;
    if (isRunning) {
      const id = jobRef.current;
      if (!id) {
        showError("Waiting for the job ID. Try Stop again when connected.");
        return;
      }
      const run = generation.current;
      setStopping(true);
      const cancelled = await cancelResearch(id);
      setStopping(false);
      if (run !== generation.current || jobRef.current !== id) return;
      if (!cancelled) {
        showError("Stop was not confirmed. Check progress and try Stop again.");
        return;
      }
      clearError();
      jobRef.current = null;
      sessionStorage.removeItem("job-" + user.id);
    }
    stopStream();
    setIsRunning(false);
    setFollowUpLoading(false);
    setSteps(prev => [...prev, { agent: "system", status: "completed", message: "Stopped by you." }]);
  }

  async function handleFollowUp() {
    const question = query.trim();
    if (!question || !activeReportId || followUpLoading) return;
    clearError();
    const run = generation.current;
    const history = followUps;
    setFollowUps((prev) => [...prev, { role: "user", content: question }]);
    setQuery("");
    setFollowUpLoading(true);
    try {
      const answer = await askFollowUp(activeReportId, question, history, compareId);
      if (run !== generation.current) return;
      setFollowUps((prev) => [...prev, { role: "assistant", content: answer }]);
    } catch (err) {
      if (run !== generation.current) return;
      showError(err.message === "UNAUTHENTICATED"
        ? "Please sign in to ask follow-up questions."
        : err.message);
    } finally {
      if (run === generation.current) setFollowUpLoading(false);
    }
  }

  async function handleSelectHistoryReport(reportId) {
    stopStream();
    const run = generation.current;
    setReport(""); setMetadata({}); setChartPath(null);
    setFollowUpLoading(false); setIsRunning(false);
    clearError(); setSteps([]); setHasStarted(true);
    setActiveReportId(reportId);
    setFollowUps([]); setCompareId("");
    setActivePage("research");
    try {
      const r = await fetchReport(reportId);
      if (run !== generation.current) return;
      setMetadata(r.metadata || {});
      setSubmittedQuery(r.query); setQuery(""); setReport(r.report_markdown); setChartPath(r.chart_path);
    } catch (err) { if (run === generation.current) showError(err.message); }
  }

  if (!authChecked) {
    return (
      <div className="loading-screen">
        <BrandMark size={40} />
        <div className="loading-logo">Research Assistant</div>
        <div className="loading-bar-wrap"><div className="loading-bar" /></div>
        {backendSlow && <p className="loading-hint">Backend waking up, please wait…</p>}
      </div>
    );
  }


  return (
    <MotionConfig reducedMotion="user">
    <input hidden type="file" accept="application/pdf,.pdf" ref={pdfPicker} onChange={e => {
      const file = e.target.files?.[0];
      if (!file) return;
      e.target.value = "";
      setPendingPdf(file);
      goToPage("pdf-chat");
    }}/>
    {preview && <Preview kind={preview} close={() => setPreview(null)} signIn={saveDraft} url={loginUrl()}/>}
    <div className={`shell ${sidebarCollapsed ? "shell--collapsed" : ""}`}>
      {/* ── Mobile header ── */}
      <header className="mobile-header">
        <button className="mobile-menu-btn" onClick={() => setSidebarOpen(v => !v)} aria-label="Menu">
          <span /><span /><span />
        </button>
        <span className="mobile-logo"><BrandMark size={24}/> Research Assistant</span>
        <button
          className="theme-icon-btn"
          onClick={toggleTheme}
          aria-label={isLight ? "Switch to dark theme" : "Switch to light theme"}
          aria-pressed={isLight}
          title={isLight ? "Switch to dark theme" : "Switch to light theme"}
        >
          {isLight ? <MoonIcon /> : <SunIcon />}
        </button>
      </header>

      {/* ── Sidebar overlay on mobile ── */}
      {sidebarOpen && (
        <div className="sidebar-overlay" onClick={() => setSidebarOpen(false)} />
      )}

      {/* ── Left sidebar ── */}
      <aside className={`sidebar ${sidebarOpen ? "sidebar--open" : ""}`}>
        <div className="sidebar-top">
          <button className="brand" onClick={handleNewChat} title="New chat">
            <BrandMark size={26} />
            <span className="brand-text">Research Assistant</span>
          </button>
          <button
            className="icon-btn collapse-btn"
            onClick={() => setSidebarCollapsed(true)}
            aria-label="Collapse sidebar"
            title="Collapse sidebar"
          >
            <CollapseIcon />
          </button>
        </div>

        <button className="new-chat-btn" onClick={handleNewChat}>
          <PlusIcon />
          New chat
        </button>

        <nav className="sidebar-nav" aria-label="Workspace">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.key}
              aria-current={activePage === item.key ? "page" : undefined}
              className={`sidebar-nav-item ${activePage === item.key ? "sidebar-nav-item--active" : ""}`}
              onClick={() => goToPage(item.key)}
            >
              <span className="sidebar-nav-icon">{item.icon}</span>
              {item.label}
            </button>
          ))}
        </nav>

        {/* History lives INSIDE the sidebar */}
        {user && <HistorySidebar
          onSelect={handleSelectHistoryReport}
          refreshKey={historyRefreshKey}
          activeId={activeReportId}
          onNavigate={() => setSidebarOpen(false)}
        />}

        <div className="sidebar-bottom">
          <button
            className="theme-toggle"
            onClick={toggleTheme}
            aria-pressed={isLight}
            aria-label={isLight ? "Switch to dark theme" : "Switch to light theme"}
            title={isLight ? "Switch to dark theme" : "Switch to light theme"}
          >
            {isLight ? <MoonIcon /> : <SunIcon />}
            <span className="theme-toggle-label">{isLight ? "Light" : "Dark"} theme</span>
            <span className="theme-switch" aria-hidden="true">
              <span className="theme-knob" />
            </span>
          </button>
          {user ? (
            <div className="user-menu-wrap" ref={userMenuRef}>
              <button
                className="sidebar-user"
                onClick={() => setUserMenuOpen((v) => !v)}
                aria-haspopup="menu"
                aria-expanded={userMenuOpen}
                aria-label="Account menu"
                title="Account"
              >
                {user.picture
                  ? <img src={user.picture} alt="" className="sidebar-avatar" referrerPolicy="no-referrer" />
                  : <span className="sidebar-avatar-placeholder">{(user.name || user.email)[0].toUpperCase()}</span>
                }
                <div className="sidebar-user-info">
                  <span className="sidebar-user-name">{user.name || user.email}</span>
                </div>
                <span className={`sidebar-user-chevron ${userMenuOpen ? "open" : ""}`} aria-hidden="true">
                  <ChevronUpIcon />
                </span>
              </button>
              <AnimatePresence>
                {userMenuOpen && (
                  <motion.div
                    className="user-menu"
                    role="menu"
                    aria-label="Account"
                    initial={{ opacity: 0, y: 10, scale: 0.98 }}
                    animate={{ opacity: 1, y: 0, scale: 1 }}
                    exit={{ opacity: 0, y: 8, scale: 0.98 }}
                    transition={{ duration: 0.18, ease: EASE }}
                  >
                    <div className="user-menu-head">
                      {user.picture
                        ? <img src={user.picture} alt="" className="user-menu-avatar" referrerPolicy="no-referrer" />
                        : <span className="user-menu-avatar user-menu-avatar-placeholder">{(user.name || user.email)[0].toUpperCase()}</span>
                      }
                      <div className="user-menu-id">
                        <span className="user-menu-name">{user.name || user.email}</span>
                        {user.email && user.name && (
                          <span className="user-menu-email">{user.email}</span>
                        )}
                      </div>
                    </div>
                    <div className="user-menu-divider" aria-hidden="true" />
                    <button
                      className="user-menu-item user-menu-signout"
                      role="menuitem"
                      onClick={handleLogout}
                    >
                      <SignOutIcon />
                      Sign out
                    </button>
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
          ) : (
            <a className="sidebar-login-btn" onClick={saveDraft} href={loginUrl()}>
              Sign in with Google
            </a>
          )}
        </div>
      </aside>

      {/* ── Main content ── */}
      <div className="main-content">
        <button
          className="reopen-btn"
          onClick={() => setSidebarCollapsed(false)}
          aria-label="Open sidebar"
          title="Open sidebar"
        >
          <ExpandIcon />
        </button>

        {error && activePage === "research" && (
          <div className="error-bar" role="alert">
            <span className="error-text">{error}</span>
            {errorRetryable && (
              <button
                type="button"
                className="error-retry"
                onClick={() => connect(jobRef.current, user.id)}
              >
                Reconnect
              </button>
            )}
          </div>
        )}

        <AnimatePresence mode="wait" initial={false}>
        {activePage === "research" ? (
          hasStarted ? (
            /* ── Active conversation ── */
            <motion.div key="convo" className="convo" {...viewMotion}>
              <div className="convo-messages" ref={messagesRef}>
                <Rise className="convo-query-card">{submittedQuery}</Rise>

                <Rise className="convo-block activity-block" delay={0.05}>
                  <button
                    type="button"
                    className="activity-toggle"
                    onClick={() => setActivityOpen((o) => !o)}
                    aria-expanded={activityOpen}
                    aria-label={activityOpen ? "Collapse agent activity" : "Expand agent activity"}
                  >
                    <span className="activity-toggle-label">Agent activity</span>
                    {stopping ? <span role="status">Stopping…</span> : isRunning && <Elapsed started={started} />}
                    <span className="activity-summary">
                      {steps.length === 0 ? (
                        isRunning ? "Starting…" : "No activity yet"
                      ) : isRunning ? (
                        <>
                          <span className="live-dot" aria-hidden="true" />
                          {steps[steps.length - 1].message}
                        </>
                      ) : (
                        `${steps.length} step${steps.length === 1 ? "" : "s"}`
                      )}
                    </span>
                    <span
                      className={`activity-chevron${activityOpen ? " open" : ""}`}
                      aria-hidden="true"
                    >
                      <ChevronUpIcon />
                    </span>
                  </button>
                  <AnimatePresence initial={false}>
                    {activityOpen && (
                      <motion.div
                        key="activity-body"
                        className="activity-body"
                        initial={{ height: 0, opacity: 0 }}
                        animate={{ height: "auto", opacity: 1 }}
                        exit={{ height: 0, opacity: 0 }}
                        transition={{ duration: 0.22, ease: EASE }}
                      >
                        <AgentTimeline steps={steps} isRunning={isRunning} />
                      </motion.div>
                    )}
                  </AnimatePresence>
                </Rise>

                {report && (
                  <Rise className="convo-block" delay={0.1}>
                    <ReportView title={submittedQuery} onPaper={file => {
                      if (file) setPendingPdf(file);
                      goToPage("pdf-chat");
                    }} onRefresh={() => runResearch(submittedQuery, {...metadata.options, force_refresh:true})} key={activeReportId} reportId={activeReportId} report={report} metadata={metadata} chartPath={chartPath} />
                  </Rise>
                )}

                {report && activeReportId && <CompareReport key={activeReportId} reportId={activeReportId}
                  value={compareId} select={id => { setCompareId(id); setFollowUps([]); }} />}
                {followUps.length > 0 && (
                  <Rise className="convo-block" delay={0.12}>
                    <div className="eyebrow">Follow-up</div>
                    {followUps.map((turn, i) => (
                      <div key={i} className={turn.role === "user" ? "followup-q" : "followup-a markdown-body"}>
                        {turn.role === "user" ? turn.content : <ReactMarkdown skipHtml components={{img: () => null}}>{turn.content}</ReactMarkdown>}
                      </div>
                    ))}
                    {followUpLoading && <div className="followup-a">Thinking…</div>}
                  </Rise>
                )}
              </div>

              <Rise className="convo-composer" delay={0.15}>
                <Composer
                  query={query}
                  setQuery={setQuery}
                  options={options} setOptions={setOptions} attach={attach}
                  followUp={!!(report && activeReportId)}
                  onSubmit={report && activeReportId ? handleFollowUp : handleSubmit}
                  onStop={handleStop}
                  isRunning={isRunning || followUpLoading}
                  placeholder={report && activeReportId
                    ? "Ask a follow-up about this report…"
                    : "Ask a research question…"}
                />
              </Rise>
            </motion.div>
          ) : (
            /* ── Idle hero: staggered entrance ── */
            <motion.div
              key="hero"
              className="hero"
              variants={staggerParent}
              initial="hidden"
              animate="show"
              exit={{ opacity: 0, y: -10, transition: { duration: DUR, ease: EASE } }}
            >
              <motion.div className="hero-mark" variants={riseChild}><BrandMark size={54}/></motion.div>
              <motion.h1 className="hero-greeting" variants={riseChild}>
                What are we <em>exploring?</em>
              </motion.h1>
              <motion.p className="intro" variants={riseChild}>Ask a question. Get a report with sources you can check.</motion.p>
              <motion.div className="hero-composer" variants={riseChild}>
                <Composer query={query} setQuery={setQuery} onSubmit={handleSubmit}
                  options={options} setOptions={setOptions} attach={attach}
                  onStop={handleStop} isRunning={isRunning}
                  placeholder="Ask a research question…" />
              </motion.div>
              <Suggestions choose={question => {
                setQuery(question);
                document.querySelector(".hero textarea")?.focus();
              }}/>
              <div className="hero-links">
                <button onClick={() => setPreview("sample")}><Icon name="book"/> View sample report</button>
                {!user && <button className="guest-login" onClick={() => setPreview("login")}>Sign in to research <Icon name="arrow"/></button>}
              </div>
            </motion.div>
          )
        ) : (
          /* ── Tool page ── */
          <motion.div key={`tool-${activePage}`} className="tool-page" {...viewMotion}>
            <Rise className="tool-page-head">
              <h1 className="tool-page-title">{TOOL_META[activePage].title}</h1>
              <p className="tool-page-subtitle">{TOOL_META[activePage].subtitle}</p>
            </Rise>
            {user ? <Suspense fallback={<p role="status">Loading tools…</p>}><ToolsPanel activeTool={activePage} pendingPdf={pendingPdf} setPendingPdf={setPendingPdf} /></Suspense>
              : <section className="guest-tool">
                <BrandMark size={42}/>
                <h2>{activePage === "pdf-chat" ? "Ask your document a question" : "Start with your own text"}</h2>
                <p>{activePage === "pdf-chat" ? "Upload a text-based PDF up to 20 MB and find answers with page references." : "Paste text or upload a PDF or image. You can review extracted text before you run the tool."}</p>
                <a className="guest-login login-action" onClick={saveDraft} href={loginUrl()}>Continue with Google <Icon name="arrow"/></a>
              </section> }
          </motion.div>
        )}
        </AnimatePresence>
      </div>
    </div>
    </MotionConfig>
  );
}
