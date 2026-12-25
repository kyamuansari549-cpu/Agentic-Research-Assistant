type Verdict = "supported" | "contradicted" | "unclear" | "unchecked";
type Review = {id:string; verdict:Verdict; publishers:string[]; potential_conflicts:number; uncited:boolean};
type Check = {claim_id:string; quote:string; reason:string; url:string};
const labels = {supported:"Corroborated", contradicted:"Contradicted", unclear:"Inconclusive", unchecked:"No independent check"};

export function EvidenceOverview({rows = []}:{rows?: Review[]}) {
  if (!rows.length) return null;
  const count = (v:Verdict) => rows.filter(r => r.verdict === v).length;
  return <section className="verification" aria-label="Independent evidence checks">
    <strong>Independent evidence checks</strong>
    <div>{(Object.keys(labels) as Verdict[]).map(v =>
      <span key={v} data-result={v}><b>{count(v)}</b> {labels[v]}</span>)}</div>
    <small>{count("unchecked") > 0 && "A citation alone does not confirm a claim. "}
      {count("unclear") > 0 && "An inconclusive check could not establish agreement or disagreement. "}
      Open a claim below to compare its sources.</small>
  </section>;
}

export function ClaimReview({row, check}:{row?: Review; check?:Check}) {
  if (!row) return null;
  return <section className="verification-detail">
    <strong data-result={row.verdict}>{labels[row.verdict]}</strong>
    <p>{row.uncited ? "No registered citation" : "Cited domains · " + (row.publishers.join(", ") || "Unavailable")}
      {row.potential_conflicts > 0 && " · Possible conflicts to inspect: " + row.potential_conflicts}</p>
    {check?.reason && <p>{check.reason}</p>}
    {check?.quote && <blockquote>{check.quote}</blockquote>}
    {check?.quote && /^https?:\/\//i.test(check.url) &&
      <a href={check.url} target="_blank" rel="noopener noreferrer">Read comparison source ↗</a>}
  </section>;
}
