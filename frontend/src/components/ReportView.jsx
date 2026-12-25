import RelatedPapers from "./RelatedPapers";
import { accessSummary, linkLabels, reportExport } from "../reportExport";
import { EvidenceOverview, ClaimReview } from "./EvidenceReview";
import { references } from "../references";
import { saveNotes } from "../api";
import { useMemo, useState, useRef, useEffect } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

function extractText(children) {
  const list = Array.isArray(children) ? children : [children];
  return list
    .map((child) => {
      if (typeof child === "string" || typeof child === "number") return String(child);
      if (child?.props?.children) return extractText(child.props.children);
      return "";
    })
    .join("");
}

function slugify(text, seen) {
  let base = text
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9\s-]/g, "")
    .replace(/\s+/g, "-")
    .replace(/-+/g, "-");
  if (!base) base = "section";
  let slug = base;
  let n = 2;
  while (seen.has(slug)) {
    slug = `${base}-${n++}`;
  }
  seen.add(slug);
  return slug;
}

export default function ReportView({ onPaper, onRefresh, reportId, report, metadata = {}, chartPath }) {
  const [edits, setEdits] = useState({});
  const [notes, setNotes] = useState(metadata.notes || []);
  const [quote, setQuote] = useState("");
  const [comment, setComment] = useState("");
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");
  const [focus, setFocus] = useState(false);
  const [zoom, setZoom] = useState(false);
  const body = useRef(null);
  const start = useRef(0);
  const sample = metadata.review_status === "sample";
  const options = metadata.options || {};
  useEffect(() => {
    function escape(e) { if (e.key === "Escape") setFocus(false); }
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, []);
  async function persist(next) {
    setSaving(true);
    try {
      await saveNotes(reportId, next);
      setNotes(next); setQuote(""); setComment(""); setMessage("Notes saved");
    } catch (err) { setMessage(err.message); }
    finally { setSaving(false); }
  }
  function captureSelection() {
    const selection = window.getSelection();
    if (!selection?.rangeCount) return;
    const range = selection.getRangeAt(0);
    const selected = range.toString().trim();
    if (!selected || !body.current.contains(selection.anchorNode) || !body.current.contains(selection.focusNode)) return;
    if (selected.length > 500) { setMessage("Select up to 500 characters."); return; }
    const prefix = document.createRange();
    prefix.selectNodeContents(body.current);
    prefix.setEnd(range.startContainer, range.startOffset);
    start.current = prefix.toString().length + range.toString().indexOf(selected);
    setMessage(""); setQuote(selected);
  }
  async function copyReport() {
    try {
      await navigator.clipboard.writeText(exported.markdown);
      setMessage("Report copied");
    } catch { setMessage("Copy unavailable. Select the report text to copy it."); }
  }
  const markNotes = useMemo(() => () => tree => {
    if (!notes.length) return;
    // DOM Range and the Markdown tree both count UTF-16 text units.
    let offset = 0;
    const sorted = notes.filter(n => !n.note.startsWith("[Review ")).sort((a,b) => a.start - b.start);
    function walk(node) {
      if (!node.children) return;
      node.children = node.children.flatMap(child => {
        if (child.type !== "text") { walk(child); return [child]; }
        const from = offset;
        offset += child.value.length;
        const parts = [];
        let cursor = from;
        for (const n of sorted) {
          const left = Math.max(cursor, n.start);
          const right = Math.min(offset, n.start + n.quote.length);
          if (right <= left) continue;
          if (left > cursor) parts.push({type:"text", value:child.value.slice(cursor-from, left-from)});
          parts.push({type:"element", tagName:"mark", properties:{}, children:[
            {type:"text", value:child.value.slice(left-from, right-from)}
          ]});
          cursor = right;
        }
        if (cursor < offset) parts.push({type:"text", value:child.value.slice(cursor-from)});
        return parts;
      });
    }
    walk(tree);
  }, [notes]);
  // Build a jump-nav from the report's own H1/H2 lines. Recomputed
  // whenever the report text changes; the heading renderers below use
  // the same slugify sequence so the ids line up with these hrefs.
  const toc = useMemo(() => {
    if (!report) return [];
    const seen = new Set();
    const items = [];
    for (const raw of report.split("\n")) {
      const match = /^(#{1,2})\s+(.*)/.exec(raw.trim());
      if (match) {
        const level = match[1].length;
        const text = match[2].replace(/[*_`]/g, "").trim();
        if (text) items.push({ level, text, slug: slugify(text, seen) });
      }
    }
    return items;
  }, [report]);

  // Fresh seen-set per render so heading ids match the toc above exactly.
  const headingSeen = new Set();
  const headingComponent = (Tag) =>
    function Heading({ children }) {
      const slug = slugify(extractText(children), headingSeen);
      return <Tag id={slug}>{children}</Tag>;
    };
  const { review_status: status, critic_feedback: feedback, evidence = [], cited = [], usage, retrieval_metrics: metrics, coverage, quality } = metadata;
  const exported = useMemo(() => reportExport(report, metadata), [report, metadata]);
  const matched = status === "source_matched" && !exported.incomplete;
  const approved = status === "approved" && !exported.incomplete;
  const pending = quality?.repair?.pending?.length || 0;
  function openSource(id) {
    const node = document.getElementById("passage-" + id);
    if (node) { node.open = true; node.querySelector("summary").focus(); node.scrollIntoView({block:"center"}); }
  }
  const destinations = new Set(evidence.map(s => s.url));
  const components = {
    img: () => null,
    a: ({ href, children }) => {
      if (!href || !destinations.has(href)) return <span>{children}</span>;
      const source = evidence.find(s => s.url === href);
      return <a className="source-ref" href={href} title={source.title + " — " + source.passage}
        onClick={e => {
          if (e.ctrlKey || e.metaKey) return;
          e.preventDefault();
          openSource(source.id);
        }}>{children}</a>;
    },
    h1: headingComponent("h1"),
    h2: headingComponent("h2"),
  };

  return (
    <div className={focus ? "report-panel reader-focus" : "report-panel"} id="report-print-area">
      <div className="report-panel-head">
        <p className="eyebrow">{sample ? "Sample report · illustrative data" : matched ? "Source match · AI review skipped" : approved ? "Reviewed report" : "Research draft"}</p>
        {!sample && <div className="reader-actions no-print">
          <button onClick={() => setFocus(!focus)}>{focus ? "Exit focus" : "Focus"}</button>
          <button onClick={copyReport}>Copy</button>
          <a download="research-report.md" href={"data:text/markdown;charset=utf-8," + encodeURIComponent(exported.markdown)}>Markdown</a>
          {evidence.some(s => cited.includes(s.id) && s.link_status !== "missing") && ["bib","ris"].map(format => <a key={format} download={"sources." + format}
            href={"data:text/plain;charset=utf-8," + encodeURIComponent(references(evidence,cited,format))}>
            {format === "bib" ? "BibTeX" : "RIS"}</a>)}
          <button onClick={() => window.print()}>Print / PDF</button>
        </div>}
      </div>
      {metadata.delivery_type === "cached" && <aside className="cache-info">
        <div><strong>Saved research · Cache hit</strong>
          <div>Originally generated {new Date(metadata.original_generated_at * 1000).toLocaleString()}</div>
          <small>Sources and review were reused. No new model calls.</small>
        </div>
        {onRefresh && <button className="copy-btn no-print" onClick={onRefresh}>Generate fresh report</button>}
      </aside>}
      <div className="reading-info">{Math.max(1, Math.ceil(report.split(/\s+/).length / 220))} min read · {evidence.length} source{evidence.length === 1 ? "" : "s"}</div>
      {message && <p role="status">{message}</p>}
      {!approved && !matched && !sample && (
        <div className="review-warning" role="status">
          <strong>{exported.incomplete ? "Incomplete draft" : status === "insufficient_evidence" ? "Insufficient evidence" : status ? "Needs review" : "Review status unavailable"}</strong>
          {exported.summary && <p>{exported.summary}</p>}
          {exported.omitted.length > 0 && <p>Missing sections · {exported.omitted.join(", ")}. Run a new search for the missing evidence.</p>}
          {!status && <p>This report predates saved review results. Check its sources before relying on it.</p>}
          {(feedback || pending > 0) && <details open={!exported.summary || undefined}>
            <summary>Review details{pending > 0 && " · " + pending + " unresolved"}</summary>
            {feedback && <p>{feedback}</p>}
            {pending > 0 && <ul>{quality.repair.reasons.filter(r => !feedback?.includes(r)).map((r, i) => <li key={i}>{r}</li>)}</ul>}
          </details>}
        </div>
      )}
      {exported.links.length > 0 && <details className="source-access" open={exported.incomplete || undefined}>
        <summary>Source access · {accessSummary(exported.links)}</summary>
        <p>These checks measure page availability at generation time. A restricted page may still open in your browser.</p>
        {exported.links.map(s => <p key={s.id}><button className="copy-btn" onClick={() => openSource(s.id)}>{s.id}</button> {linkLabels[s.link_status]}</p>)}
      </details>}
      <EvidenceOverview rows={quality?.verification} />
      {quality?.claim_bindings?.length > 0 && <details className="claim-map">
        <summary>Inspect claims and cited excerpts · {quality.claim_bindings.length}</summary>
        <p>Closest matching sentences are navigation aids. Check full passages for context.</p>
        {quality.claim_bindings.map(c => <details key={c.claim_id}>
          <summary>{c.claim_id} · {c.text}</summary>
          <ClaimReview row={quality.verification?.find(r => r.id === c.claim_id)}
            check={quality.independent_checks?.find(r => r.claim_id === c.claim_id)} />
          {quality.causal_checks?.filter(r => r.claim_id === c.claim_id).map(r =>
            <p key={r.source}>Causal claim · {r.source} · {r.verdict === "supported" ? "Model found a supporting quote" :
              r.verdict === "unsupported" ? "Direct support missing" : "Unconfirmed"}</p>)}
          <div className="evidence-pair">
            <div><strong>Cited evidence</strong>
              {c.sources.map((s, i) => <blockquote key={i}><button className="copy-btn" onClick={() => openSource(s.id)}>Open {s.id}</button> {s.excerpt}
                {s.scope.length > 0 && <small>Scope · {s.scope.join(" · ")}</small>}</blockquote>)}
            </div>
            {c.conflicts.length > 0 && <div><strong>Potential conflicts</strong>
              {c.conflicts.map(id => <blockquote key={id}><button className="copy-btn" onClick={() => openSource(id)}>Open {id}</button> {evidence.find(s => s.id === id)?.passage}</blockquote>)}
            </div>}
          </div>
          {reportId && <div className="claim-review no-print">
            {notes.filter(n => n.note.startsWith("[Review " + c.claim_id + "]")).map((n,i) => <p key={i}>{n.note}</p>)}
            <textarea aria-label={"Proposed edit for " + c.claim_id} placeholder="Suggest corrected wording and source IDs" maxLength={900}
              value={edits[c.claim_id] ?? c.text.slice(0,900)} onChange={e => setEdits({...edits,[c.claim_id]: e.target.value})}/>
            {["Flag claim", "Save proposed edit"].map((label,i) => <button className="copy-btn" key={label}
              disabled={saving || notes.length >= 40 || Boolean(i && (!edits[c.claim_id]?.trim() || edits[c.claim_id].trim() === c.text))}
              onClick={() => persist([...notes, {start:0, quote:c.text.slice(0,500), note:"[Review " + c.claim_id + "] " + (i ? "Proposed edit · " + edits[c.claim_id].trim() : "Flagged")}])}>{label}</button>)}
            <small>Saved in your notes. Proposals do not change the report or its review status.</small>
            {message && <p role="status">{message}</p>}
          </div>}
        </details>)}
      </details>}
      {toc.length > 1 && (
        <nav className="report-toc no-print" aria-label="Report sections">
          {toc.map((item) => (
            <a
              key={item.slug}
              href={`#${item.slug}`}
              className={`toc-pill toc-level-${item.level}`}
              onClick={(e) => {
                e.preventDefault();
                document
                  .getElementById(item.slug)
                  ?.scrollIntoView({ behavior: "smooth", block: "start" });
              }}
            >
              {item.text}
            </a>
          ))}
        </nav>
      )}
      {chartPath && (
        <div className="chart-view">
          <button onClick={() => setZoom(!zoom)} aria-label="Toggle chart zoom" aria-pressed={zoom}>
            <img className="report-chart" src={chartPath} alt="Generated data chart" />
          </button>
          {metadata.chart_summary && <details><summary>Chart values and sources</summary><p>{metadata.chart_summary}</p></details>}
        </div>
      )}
      <div className="markdown-body" ref={body} onMouseUp={captureSelection} onKeyUp={captureSelection} onTouchEnd={captureSelection}>
        <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[markNotes]} components={components}>
          {report}
        </ReactMarkdown>
      </div>
      {reportId && <section className="annotations no-print">
        <h3>Highlights & notes</h3>
        {!quote && <p>Select text in the report to highlight it and add a note.</p>}
        {quote && <div className="note-editor">
          <blockquote>{quote}</blockquote>
          <textarea aria-label="Note" maxLength={1000} placeholder="Add a note (optional)" value={comment} onChange={e => setComment(e.target.value)}/>
          <button disabled={saving || notes.length >= 40} onClick={() => persist([...notes, {quote,note:comment,start:start.current}])}>Save highlight</button>
          <button onClick={() => {setQuote(""); setComment("");}}>Cancel</button>
        </div>}
        {notes.map((n,i) => <div key={i}><blockquote>{n.quote}</blockquote><p>{n.note}</p>
          <button disabled={saving} onClick={() => persist(notes.filter((_,j) => j !== i))}>Remove</button></div>)}
      </section>}
      {!sample && options.mode && <details className="method">
        <summary>Research method</summary>
        <p>Mode · {options.mode} · {options.format}</p>
        <p>Sources · {{all:"Web and research papers",papers:"Research papers only",web:"Web only"}[options.scope]}</p>
        {matched ? <p>Quoted definitions matched passages on multiple websites. This check does not establish accuracy or agreement.</p>
          : <p>Review passes · {(metadata.revision_count || 0) + (status === "repair_failed" ? 0 : 1)}</p>}
        {metrics && <p>Evidence · {metrics.accepted ?? evidence.length} accepted · {metrics.rejected_irrelevant ?? 0} irrelevant rejected · {metrics.duplicates_removed ?? 0} duplicates removed · {metrics.domains ?? new Set(evidence.map(s => s.domain).filter(Boolean)).size} domains</p>}
        {coverage?.overall_coverage && <p>Coverage · {coverage.overall_coverage}{coverage.missing_angles?.length ? ` · Missing: ${coverage.missing_angles.join("; ")}` : ""}</p>}
        {quality?.claims != null && <p>Claims identified · {quality.claims} · Automated draft flags · {quality.citation_issues ?? 0}</p>}
        {quality?.repair?.requested && <details open={quality.repair.pending.length > 0}>
          <summary>Revision · {quality.repair.applied.length} of {quality.repair.requested.length} edits applied · {quality.repair.pending.length} unresolved</summary>
          <p>Attempts · {quality.repair.attempts} · Deleted lines · {quality.repair.deleted.length} · Rejected edits · {quality.repair.rejected.length}</p>
          {quality.repair.reasons.map((reason, i) => <p key={i}>{reason}</p>)}
        </details>}
        {quality?.removed_duplicates > 0 && <p>Exact repeats removed · {quality.removed_duplicates}</p>}
        {quality?.draft_flags?.length > 0 && <details>
          <summary>Automated checks requiring attention</summary>
          <ul>{quality.draft_flags.map((flag, i) => <li key={i}>{flag}</li>)}</ul>
        </details>}
        {quality && <p>Evidence review · {approved ? "Reviewer approved" : matched ? "Passage match only" : "Unconfirmed"} · Automated checks cannot establish factual accuracy.</p>}
        {quality?.strong_source_count != null && <p>Cited sources with a high authority score · {quality.strong_source_count} of {quality.cited_sources} (estimated)</p>}
        {!approved && quality?.review_actions?.some(a => a.reason) && <details>
          <summary>Remaining review concerns</summary>
          <ul>{quality.review_actions.map((a, i) => a.reason && <li key={i}>{a.claim_id || "Report"} · {a.reason}</li>)}</ul>
        </details>}
        {usage?.stages?.length > 0 && <details>
          <summary>Processing time by step</summary>
          {usage.retries != null && <p>Model retries · {usage.retries} · Retry delays · {usage.backoff}s</p>}
          {usage.stages.map((step, index) => <p key={index}>
            {step.agent} · {step.seconds}s
            {(step.retries > 0 || step.backoff > 0) && <small> · {step.retries} {step.retries === 1 ? "retry" : "retries"} · {step.backoff}s delay</small>}
            {step.attempts?.map((attempt, i) => <small key={i} style={{display:"block"}}>
              {attempt.provider}{attempt.model && " · " + attempt.model} · {attempt.result} · {attempt.seconds}s
            </small>)}
          </p>)}
        </details>}
        <p>Check the original sources before using important claims.</p>
      </details>}
      <RelatedPapers papers={metadata.related_papers ?? evidence.filter(s => s.source_type === "paper" || s.pdf_url)} onPaper={onPaper} />
      {evidence.length > 0 && <section className="sources">
        <h3>Source passages</h3>
        {evidence.map(s => <details id={"passage-" + s.id} key={s.id}>
          <summary><span>{s.id}</span> {s.title} {cited.includes(s.id) && <small> · cited</small>}</summary>
          <p>{s.passage}</p>
          {s.link_status && <small>{linkLabels[s.link_status]} · </small>}
          {!sample && s.link_status !== "missing" && <a href={s.url} target="_blank" rel="noopener noreferrer">Open source ↗</a>}
          {s.pdf_url && <a href={s.pdf_url} target="_blank" rel="noopener noreferrer">Open PDF ↗</a>}
        </details>)}
      </section>}
      {usage && <div className="run-usage">
        {usage.seconds}s · {usage.calls} model calls
        {usage.tokens != null && <> · {usage.tokens.toLocaleString()} tokens</>}
        {usage.reserved_usd != null && <> · Reserved ceiling ${usage.reserved_usd.toFixed(5)}</>}
        {usage.estimated_usd != null && <> · Estimated model cost ${usage.estimated_usd.toFixed(5)}</>}
      </div>}
    </div>
  );
}
