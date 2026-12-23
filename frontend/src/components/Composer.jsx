import { Icon } from "./Workspace";
import { useRef, useEffect, useState } from "react";
import { motion } from "framer-motion";
import { EASE } from "./motion.jsx";

function LaunchIcon() {
  return <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 20V4m-7 7 7-7 7 7"/></svg>;
}

function StopIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <rect x="5" y="5" width="14" height="14" rx="2.5" />
    </svg>
  );
}

function Spinner() {
  return (
    <span className="spinner" aria-label="Working">
      <span /><span /><span />
    </span>
  );
}

export default function Composer({
  query,
  setQuery,
  onSubmit,
  onStop,
  isRunning,
  options, setOptions, attach, followUp = false,
  autoFocus = false,
  placeholder = "Ask a research question…",
}) {
  const taRef = useRef(null);
  const settings = useRef(null);
  const [open, setOpen] = useState(false);
  const limit = followUp ? 2000 : 500;
  useEffect(() => {
    if (!open) return;
    const outside = e => { if (!settings.current?.contains(e.target)) setOpen(false); };
    const escape = e => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);
  const update = patch => setOptions(prev => ({...prev, ...patch}));

  // Auto-grow the textarea as the user types.
  useEffect(() => {
    const ta = taRef.current;
    if (ta) {
      ta.style.height = "auto";
      ta.style.height = Math.min(ta.scrollHeight, 200) + "px";
    }
  }, [query]);

  function submit() {
    if (!isRunning && query.trim() && query.length <= limit) {setOpen(false); onSubmit();}
  }

  return (
    <form
      className="composer"
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      <textarea
        ref={taRef}
        rows={1}
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder={isRunning ? "Agents are working… type your next question" : placeholder}
        autoFocus={autoFocus}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            submit();
          }
        }}
        aria-label="Research question"
      />
      <div className="composer-footer">
        <div className="composer-meta">
          {followUp ? <span>Follow-up on this report</span> : <>
            <button className="attach-btn" type="button" title="Open a PDF in PDF Chat" aria-label="Open a PDF in PDF Chat" onClick={attach}><Icon name="attach"/></button>
            <div className="options-anchor" ref={settings}>
              <button type="button" className="mode-control" aria-expanded={open} onClick={() => setOpen(!open)}>
                <Icon name="globe"/>{{quick:"Quick",deep:"Deep research",academic:"Academic"}[options.mode]} <span>⌄</span>
              </button>
              {open && <div className="research-options">
                <label>Research mode<select value={options.mode} onChange={e => update({mode:e.target.value, scope:e.target.value === "academic" ? "papers" : "all"})}>
                  <option value="quick">Quick</option><option value="deep">Deep research</option><option value="academic">Academic</option>
                </select></label>
                <small>{{quick:"One question, no revision, under 200 words.", deep:"Multiple angles with review and revision when needed.", academic:"Focus on studies, methods and limitations."}[options.mode]}</small>
                <label>Sources<select value={options.scope} onChange={e => update({scope:e.target.value})}>
                  <option value="all">Web + papers</option><option value="papers">Papers only</option><option value="web">Web only</option>
                </select></label>
                <label>Output<select value={options.format} onChange={e => update({format:e.target.value})}>
                  <option value="report">Report</option><option value="brief">Brief</option><option value="comparison">Comparison</option>
                </select></label>
                <button type="button" onClick={() => {setOpen(false); taRef.current.focus();}}>Done</button>
              </div>}
            </div>
          </>}
        </div>
        {query.length >= limit * .8 && <small className={query.length > limit ? "over-limit" : ""}>{query.length}/{limit}</small>}
        {isRunning && onStop ? (
          <motion.button
            type="button"
            className="send-btn stop-btn"
            onClick={onStop}
            aria-label="Stop generating"
            title="Stop generating"
            whileHover={{ scale: 1.07 }}
            whileTap={{ scale: 0.92 }}
            transition={{ duration: 0.16, ease: EASE }}
          >
            <StopIcon />
          </motion.button>
        ) : (
          <motion.button
            type="submit"
            className="send-btn"
            disabled={isRunning || !query.trim() || query.length > limit}
            aria-label={isRunning ? "Agents are working" : "Send question"}
            title={isRunning ? "Agents are working" : "Send question"}
            whileHover={!isRunning && query.trim() ? { scale: 1.07 } : {}}
            whileTap={!isRunning && query.trim() ? { scale: 0.92 } : {}}
            transition={{ duration: 0.16, ease: EASE }}
          >
            {isRunning ? <Spinner /> : <LaunchIcon />}
          </motion.button>
        )}
      </div>
    </form>
  );
}
