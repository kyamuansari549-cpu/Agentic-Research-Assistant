type Link = {id: string; link_status?: string};
type Metadata = {
  review_status?: string;
  critic_feedback?: string;
  evidence?: Link[];
  cited?: string[];
  quality?: {sections?: {omitted?: string[]}};
};

export const linkLabels: Record<string, string> = {
  reachable: "Link responded",
  missing: "Page missing (404 or 410)",
  restricted: "Access restricted or rate limited",
  redirect: "Redirect not checked",
  unconfirmed: "Link could not be confirmed",
  unchecked: "Link not checked",
};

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
  const incomplete = Boolean(omitted.length || links.some(s => s.link_status === "missing"));
  const status = metadata.review_status;
  const label = incomplete ? "Incomplete draft" : status === "approved" ? "Reviewed report"
    : status === "source_matched" ? "Source match only" : "Draft · needs review";
  const notices = [label, omitted.length ? "Missing sections · " + omitted.join(", ") : "",
    metadata.critic_feedback || "",
    ...links.map(s => s.id + " · " + linkLabels[s.link_status!])];
  const header = notices.filter(Boolean).map(value =>
    "> " + value.replace(/[\r\n]+/g, " ").replace(/[<>\[\]]/g, "")).join("\n>\n");
  const body = lines.filter((_, i) => !empty.has(i)).join("\n").trim();
  return {omitted, links, incomplete, markdown: header + "\n\n" + body};
}
