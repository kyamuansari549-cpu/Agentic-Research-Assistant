import { expect, test } from "vitest";
import { accessSummary, reportExport } from "./reportExport";

test("warning distinguishes missing pages from blocked and unconfirmed links", () => {
  const links = ["restricted","unconfirmed","restricted","missing","redirect","unchecked"]
    .map((link_status,i) => ({id:"S" + i, link_status}));
  expect(accessSummary(links)).toBe("2 restricted · 1 missing · 3 unconfirmed");
  expect(accessSummary(links.slice(0,1))).toBe("1 restricted");
});

test("explain uncited and removed claims without hiding the review record", () => {
  const feedback = "Claim C1 lacks direct causal support from S1.";
  const result = reportExport("A finding.", {review_status:"revision_limit_reached",
    critic_feedback:feedback, quality:{omitted_claim_count:2,
      verification:[{uncited:true,verdict:"unchecked"}]}});
  expect(result.summary).toContain("2 claims were removed");
  expect(result.summary).toContain("One claim has no citation");
  expect(result.summary).toContain("cause and effect");
  expect(result.summary).not.toContain("C1");
  expect(result.incomplete).toBe(true);
  expect(result.markdown).toContain(feedback);
});

test("incomplete legacy reports cannot be exported as reviewed", () => {
  const result = reportExport("# Ozone\n## Chemistry\nFinding [S1](https://source.test)\n## Effects\n## Synthesis",
    {review_status:"approved", critic_feedback:"Evidence gap"});
  expect(result.omitted).toEqual(["Effects","Synthesis"]);
  expect(result.markdown).toContain("Incomplete draft");
  expect(result.markdown).toContain("Evidence gap");
  expect(result.markdown).toContain("# Ozone\n## Chemistry");
  expect(result.markdown).not.toContain("## Synthesis");
});

test("exports distinguish missing links, restrictions and uncited pages", () => {
  const metadata = {review_status:"approved", cited:["S1"], evidence:[
    {id:"S1",link_status:"restricted"},{id:"S2",link_status:"missing"}]};
  const first = reportExport("Finding [S1].",metadata);
  expect(first.markdown).toContain("Access restricted");
  expect(first.incomplete).toBe(false);
  expect(first.markdown).not.toContain("S2");
  const second = reportExport("Finding [S2].",{...metadata,cited:["S2"]});
  expect(second.incomplete).toBe(true);
  expect(second.markdown).toContain("404");
});

test("related reading includes public PDF links and excludes unsafe URLs", () => {
  const result = reportExport("Report", {related_papers: [
    {title:"Study", url:"https://example.org/study", pdf_url:"https://example.org/study.pdf"},
    {title:"Other", url:"https://example.org/other", pdf_url:"javascript:bad"},
  ]});
  expect(result.markdown).toContain("[PDF](https://example.org/study.pdf)");
  expect(result.markdown).not.toContain("javascript:");
});
