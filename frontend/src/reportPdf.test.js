import {expect, test, vi} from "vitest";
import pdfMake from "pdfmake/build/pdfmake";
import {reportPdf} from "./reportPdf";

vi.mock("pdfmake/build/pdfmake",()=>({default:{
  addVirtualFileSystem:vi.fn(),
  createPdf:vi.fn(()=>({getBlob:cb=>cb(new Blob())}))
}}));
vi.mock("pdfmake/build/vfs_fonts",()=>({default:{}}));
vi.mock("./exportFiles",()=>({saveFile:vi.fn()}));

const rows=[
  {kind:"warning",text:"Draft · needs review"},
  {kind:"heading",text:"Executive summary"},
  {kind:"body",text:"Study A found a limited effect [S1]."},
  {kind:"heading",text:"Methods"},
  {kind:"body",text:"Investigators interviewed teachers [S1]."}
];
const metadata={
  evidence:[{id:"S1",title:"Study",url:"https://example.org/study"}],cited:["S1"],
  quality:{
    independent_checks:[{claim_id:"C2",verdict:"unclear",reason:"No independent passage."}],
    claim_bindings:[{claim_id:"C2",text:"A limited effect.",sources:[{id:"S1"}]}]
  }
};

test("cited summary appears once and review appendix maps uncertainty to a claim",async()=>{
  await reportPdf("Education",rows,metadata);
  const {content}=pdfMake.createPdf.mock.calls.at(-1)[0];
  const output=JSON.stringify(content);
  expect(output.match(/Study A found/g)).toHaveLength(1);
  expect(output.indexOf("Study A found")).toBeLessThan(output.indexOf("Contents"));
  expect(output).toContain("No independent passage.");
  expect(output).toContain("A limited effect.");
  expect(output).toContain("https://example.org/study");
});

test("legacy drafts keep their opening in the body without synthetic highlights",async()=>{
  await reportPdf("Education",rows.slice(3),{});
  const output=JSON.stringify(pdfMake.createPdf.mock.calls.at(-1)[0].content);
  expect(output).not.toContain("Executive summary");
  expect(output.match(/Investigators/g)).toHaveLength(1);
});
