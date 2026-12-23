import { useMemo } from "react";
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

export default function ReportView({ report, metadata = {}, chartPath }) {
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
  const { review_status: status, critic_feedback: feedback, evidence = [], cited = [], usage } = metadata;
  const approved = status === "approved";
  const destinations = new Set(evidence.map(s => s.url));
  const components = {
    img: () => null,
    a: ({ href, children }) => {
      if (!href || (status && !destinations.has(href))) return <span>{children}</span>;
      return <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>;
    },
    h1: headingComponent("h1"),
    h2: headingComponent("h2"),
  };

  return (
    <div className="report-panel" id="report-print-area">
      <div className="report-panel-head">
        <p className="eyebrow">{approved ? "Reviewed report" : "Research draft"}</p>
        <button className="pdf-button no-print" onClick={() => window.print()}>
          Print / Save PDF
        </button>
      </div>
      {!approved && (
        <div className="review-warning" role="status">
          <strong>{status ? "Needs review" : "Review status unavailable"}</strong>
          <p>{feedback || "This report predates saved review results. Check its sources before relying on it."}</p>
          {status === "revision_limit_reached" && <small>Revision limit reached</small>}
        </div>
      )}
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
        <img className="report-chart" src={chartPath} alt="Generated data chart" />
      )}
      <div className="markdown-body">
        <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
          {report}
        </ReactMarkdown>
      </div>
      {evidence.length > 0 && <section className="sources">
        <h3>Source passages</h3>
        {evidence.map(s => <details key={s.id}>
          <summary><span>{s.id}</span> {s.title} {cited.includes(s.id) && <small> · cited</small>}</summary>
          <p>{s.passage}</p>
          <a href={s.url} target="_blank" rel="noopener noreferrer">Open source ↗</a>
          {s.pdf_url && <a href={s.pdf_url} target="_blank" rel="noopener noreferrer">Open PDF ↗</a>}
        </details>)}
      </section>}
      {usage && <div className="run-usage">
        {usage.seconds}s · {usage.calls} model calls
        {usage.tokens != null && <> · {usage.tokens.toLocaleString()} tokens</>}
        {usage.estimated_usd != null && <> · Estimated model cost ${usage.estimated_usd.toFixed(5)}</>}
      </div>}
    </div>
  );
}
