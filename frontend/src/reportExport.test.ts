import { expect, test } from "vitest";
import { reportExport } from "./reportExport";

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
