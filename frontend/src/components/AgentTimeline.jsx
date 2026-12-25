import { motion } from "framer-motion";
import { EASE } from "./motion.jsx";

const AGENT_META = {
  cache: { label: "CACHE", color: "var(--c-finalize)" },
  planner: { label: "PLANNER", color: "var(--c-planner)" },
  researcher: { label: "RESEARCHER", color: "var(--c-researcher)" },
  coder: { label: "CODER", color: "var(--c-coder)" },
  writer: { label: "WRITER", color: "var(--c-writer)" },
  validation: { label: "SOURCE CHECK", color: "var(--c-researcher)" },
  critic: { label: "CRITIC", color: "var(--c-critic)" },
  finalize: { label: "FINALIZE", color: "var(--c-finalize)" },
  system: { label: "SYSTEM", color: "var(--c-system)" },
};

function ThinkingDots() {
  return (
    <span className="thinking-dots" aria-hidden="true">
      <span />
      <span />
      <span />
    </span>
  );
}

export default function AgentTimeline({ steps, isRunning }) {
  if (steps.length === 0) {
    return (
      <div className="timeline empty">
        <div className="empty-pulse" aria-hidden="true">
          <span />
          <span />
          <span />
        </div>
        <p>{isRunning ? "Starting research…" : "Research steps appear here."}</p>
      </div>
    );
  }

  return (
    <ol className="timeline">
      {steps.map((step, i) => {
        const meta = AGENT_META[step.agent] || AGENT_META.system;
        const isRevision = step.message.startsWith("Requested a revision");
        const isActive = step.status === "started" && isRunning;
        return (
          <motion.li
            key={i}
            className={`timeline-entry ${isRevision ? "revision" : ""} ${
              isActive ? "active" : ""
            }`}
            initial={{ opacity: 0, x: -14 }}
            animate={{ opacity: 1, x: 0 }}
            transition={{ duration: 0.22, ease: EASE }}
          >
            <span className="dot" style={{ background: meta.color, "--dot-color": meta.color }} />
            <div className="entry-body">
              <div className="entry-head">
                <span className="agent-label" style={{ color: meta.color }}>
                  {meta.label}{step.seconds != null && <> · {step.seconds}s</>}
                </span>
                {isRevision && <span className="loop-badge">↻ revision</span>}
              </div>
              {step.agent === "critic" && step.message.length > 140
                ? <details><summary>{isRevision ? "Revision requested" : "Review notes"} · Show details</summary><p>{step.message}</p></details>
                : <p>{step.message}</p>}
              {step.payload?.chart_path && (
                <span className="chart-tag">chart.png generated</span>
              )}
            </div>
          </motion.li>
        );
      })}
      {isRunning && <li className="timeline-entry active" role="status">
        <span className="dot" />{AGENT_META[steps.at(-1)?.next_agent]?.label || "Research"} · Working <ThinkingDots />
      </li>}
    </ol>
  );
}
