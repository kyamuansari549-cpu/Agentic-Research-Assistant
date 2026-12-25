import { useEffect, useRef, useState } from "react";

async function readPdf(paper, signal) {
  const response = await fetch(paper.pdf_url, {signal, credentials:"omit", referrerPolicy:"no-referrer"});
  if (!response.ok || !response.body) throw new Error();
  const reader = response.body.getReader();
  const chunks = [];
  let size = 0;
  while (true) {
    const {done, value} = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > 20 * 1024 * 1024) {
      await reader.cancel();
      throw new Error("size");
    }
    chunks.push(value);
  }
  const file = new File(chunks, paper.title.slice(0, 100) + ".pdf", {type:"application/pdf"});
  if (!(await file.slice(0, 5).text()).startsWith("%PDF-")) throw new Error();
  return file;
}

export default function RelatedPapers({papers, onPaper}) {
  const active = useRef(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => () => active.current?.abort(), []);
  if (!papers.length) return null;

  async function open(paper) {
    const controller = new AbortController();
    active.current = controller;
    setBusy(paper.url);
    setError(null);
    const timer = setTimeout(() => controller.abort("timeout"), 30000);
    try {
      const file = await readPdf(paper, controller.signal);
      if (!controller.signal.aborted) onPaper(file);
    } catch (e) {
      if (!controller.signal.aborted || controller.signal.reason === "timeout")
        setError({url:paper.url, large:e.message === "size"});
    } finally {
      clearTimeout(timer);
      active.current = null;
      setBusy(null);
    }
  }

  return <section className="papers">
    <h3>Related Research Papers · {papers.length}</h3>
    <p>Further reading. Some papers may not be cited in this report.</p>
    {papers.slice(0,10).map(p => <article key={p.url}>
      <strong>{p.title}</strong>
      <small>{[p.authors?.join(", "), p.year, p.citations > 0 && p.citations + " citations"].filter(Boolean).join(" · ")}</small>
      {p.excerpt && <p>{p.excerpt}{p.excerpt.length === 340 && "…"}</p>}
      <div className="paper-links">
        <a href={p.url} target="_blank" rel="noreferrer">View paper ↗</a>
        {p.pdf_url ? <>
          <a href={p.pdf_url} target="_blank" rel="noreferrer">Open PDF ↗</a>
          {onPaper && <button className="copy-btn no-print" disabled={busy && busy !== p.url}
            onClick={() => busy ? active.current?.abort() : open(p)}>
            {busy === p.url ? "Cancel PDF import" : "Chat with paper"}
          </button>}
        </> : <span>No direct PDF available</span>}
      </div>
      {error?.url === p.url && <p role="alert">{error.large ? "This PDF exceeds the 20 MB upload limit." :
        <>Direct import failed. Download the PDF from the publisher, then <button className="copy-btn" onClick={() => onPaper(null)}>upload in PDF Chat</button>.</>}</p>}
    </article>)}
  </section>;
}
