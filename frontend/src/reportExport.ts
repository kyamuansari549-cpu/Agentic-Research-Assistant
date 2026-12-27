type Link = {id: string; link_status?: string};
type Metadata = {
  related_papers?: {title:string; url:string; pdf_url?:string}[];
  review_status?: string;
  critic_feedback?: string;
  evidence?: Link[];
  cited?: string[];
  quality?: {
    sections?: {omitted?: string[]};
    omitted_claim_count?: number;
    verification?: {uncited: boolean; verdict: string}[];
  };
};

export const linkLabels: Record<string, string> = {
  reachable: "Link responded",
  missing: "Page missing (404 or 410)",
  restricted: "Access restricted or rate limited",
  redirect: "Redirect could not be confirmed",
  unconfirmed: "Link could not be confirmed",
  unchecked: "Link not checked",
};

export function accessSummary(links: Link[]) {
  const restricted = links.filter(s => s.link_status === "restricted").length;
  const missing = links.filter(s => s.link_status === "missing").length;
  const unknown = links.length - restricted - missing;
  return [restricted && restricted + " restricted", missing && missing + " missing",
    unknown && unknown + " unconfirmed"].filter(Boolean).join(" · ");
}

function reviewSummary(metadata: Metadata) {
  const rows = metadata.quality?.verification || [];
  const uncited = rows.filter(r => r.uncited).length;
  const removed = metadata.quality?.omitted_claim_count || 0;
  const messages = [];
  if (removed) messages.push(removed === 1
    ? "One claim was removed because its source could not be verified."
    : removed + " claims were removed because their sources could not be verified.");
  if (uncited) messages.push(uncited === 1
    ? "One claim has no citation." : uncited + " claims have no citation.");
  if (rows.some(r => r.verdict === "contradicted"))
    messages.push("Another source challenges a finding. Compare the passages before using it.");
  if (/direct (?:causal support|mechanism)|unconfirmed causal/i.test(metadata.critic_feedback || ""))
    messages.push("Check whether the cited passages explain the cause and effect described.");
  if (!messages.length && metadata.review_status === "verification_incomplete")
    messages.push("Some findings could not be confirmed. Check their sources before quoting them.");
  if (!messages.length && metadata.review_status === "repair_failed")
    messages.push("The suggested corrections didn’t pass review. Check the original sources before using this draft.");
  if (!messages.length && metadata.review_status === "revision_limit_reached")
    messages.push("Automatic edits left open questions. Check the review details before quoting this draft.");
  return messages.join(" ");
}

// Older reports can predate section validation. Preserve the stored text and note
// offsets, but flag blank headings and remove them from copied/downloaded text.
export function reportExport(report: string, metadata: Metadata) {
  const lines = report.split(/\r?\n/);
  const empty = new Map<number, string>();
  const pending = new Map<number, number>();
  lines.forEach((line, i) => {
    const match = /^\s*(#{1,6})(?:\s+|$)/.exec(line);
    if (match) {
      for (const depth of pending.keys()) {
        if (depth >= match[1].length) pending.delete(depth);
      }
      pending.set(match[1].length, i);
      empty.set(i, line.replace(/^\s*#+\s*/, "") || "Untitled section");
    } else if (/[\p{L}\p{N}]/u.test(line.replace(/\[S\d+\](?:\([^)]*\))?/g, ""))) {
      for (const index of pending.values()) empty.delete(index);
      pending.clear();
    }
  });
  const omitted = [...new Set([...(metadata.quality?.sections?.omitted || []), ...empty.values()])];
  const links = (metadata.evidence || []).filter(s => metadata.cited?.includes(s.id)
    && s.link_status && s.link_status !== "reachable");
  const summary = reviewSummary(metadata);
  const incomplete = Boolean(omitted.length || links.some(s => s.link_status === "missing")
    || metadata.quality?.omitted_claim_count || metadata.quality?.verification?.some(r => r.uncited));
  const status = metadata.review_status;
  const label = incomplete ? "Incomplete draft" : status === "approved" ? "Reviewed report"
    : status === "source_matched" ? "Source match only" : "Draft · needs review";
  const notices = [label, summary, omitted.length ? "Missing sections · " + omitted.join(", ") : "",
    metadata.critic_feedback || "",
    ...links.map(s => s.id + " · " + linkLabels[s.link_status!])];
  const header = notices.filter(Boolean).map(value =>
    "> " + value.replace(/[\r\n]+/g, " ").replace(/[<>\[\]]/g, "")).join("\n>\n");
  const body = lines.filter((_, i) => !empty.has(i)).join("\n").trim();
  const papers = (metadata.related_papers || []).filter(p => /^https:\/\/[^\s()<>]+$/.test(p.url))
    .map(p => {
      const title = p.title.replace(/[\r\n<>\[\]\\]/g, " ");
      const pdf = p.pdf_url && /^https:\/\/[^\s()<>]+$/.test(p.pdf_url) ? " · [PDF](" + p.pdf_url + ")" : "";
      return "- [" + title + "](" + p.url + ")" + pdf;
    });
  const appendix = papers.length ? "\n\n## Related Research Papers\n\n" + papers.join("\n") : "";
  return {omitted, links, summary, incomplete, pdfMarkdown: header + "\n\n" + body, markdown: header + "\n\n" + body + appendix};
}
