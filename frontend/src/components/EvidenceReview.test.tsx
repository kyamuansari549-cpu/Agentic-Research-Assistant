import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { ClaimReview, EvidenceOverview } from "./EvidenceReview";
import { references } from "../references";

const row = {id:"C1", verdict:"unchecked" as const, uncited:true, publishers:[], potential_conflicts:0};
test("legacy reports have no invented checks", () => {
  expect(renderToStaticMarkup(<EvidenceOverview />)).toBe("");
  expect(renderToStaticMarkup(<EvidenceOverview rows={[row]} />)).toContain("1</b> No independent check");
  expect(renderToStaticMarkup(<ClaimReview row={row}/>)).toContain("No registered citation");
});
test("only cited sources exported", () => {
  const sources = [{id:"S1",title:"Solar & Wind",url:"https://example.org"}];
  expect(references(sources, [], "ris")).toBe("");
  expect(references(sources, ["S1"], "ris")).toContain("TI  - Solar & Wind");
  expect(references(sources, ["S1"], "bib")).toContain("Solar \\& Wind");
});

test("confirmed missing pages are excluded from bibliography exports", () => {
  const missing = [{id:"S1", title:"Removed", url:"https://example.test/missing", link_status:"missing"}];
  expect(references(missing, ["S1"], "bib")).toBe("");
  expect(references(missing, ["S1"], "ris")).toBe("");
});
