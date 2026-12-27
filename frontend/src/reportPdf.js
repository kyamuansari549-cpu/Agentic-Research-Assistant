import pdfMake from "pdfmake/build/pdfmake";
import fonts from "pdfmake/build/vfs_fonts";
import {saveFile} from "./exportFiles";

pdfMake.addVirtualFileSystem(fonts);
const teal="#14665F", ink="#192F39", muted="#506872";
const link=(text,url)=>/^https?:\/\/[^\s]+$/i.test(url)
  ? {text,link:url,color:teal,decoration:"underline"} : {text};
const heading=text=>({text,tocItem:true,headlineLevel:1,fontSize:17,bold:true,color:ink,margin:[0,14,0,9]});
const line={canvas:[{type:"line",x1:0,x2:487,y1:0,y2:0,lineWidth:1,lineColor:"#BCD5D2"}]};
const date=ms=>new Date(ms).toLocaleDateString("en-GB",{year:"numeric",month:"short",day:"numeric"});

export function reportPdf(title,rows,meta,chart){
  const papers=meta.related_papers || [];
  const sources=(meta.evidence||[]).filter(s=>meta.cited?.includes(s.id));
  const urls=new Map(sources.map(s=>[s.id,s.url]));
  const inline=text=>text.split(/(\[S\d+\])/g).map(part=>{
    const url=urls.get(part.slice(1,-1));
    return url ? link(part,url) : part;
  });
  const sections=rows.slice();
  const warnings=[];
  while(sections[0]?.kind==="warning"){
    const {text}=sections.shift();
    if(text.trim()) warnings.push(text);
  }
  // Move only a reviewed-in-context summary from the report, never generate
  // new claims or promote arbitrary opening sentences during export.
  const highlights=[];
  if(sections[0]?.kind==="heading" && /^executive summary$/i.test(sections[0].text)){
    const end=sections.findIndex((row,i)=>i>0 && row.kind==="heading");
    const summary=sections.slice(1,end);
    if(end>1 && summary.every(r=>r.kind==="body" && /\[S\d+\]/.test(r.text))
        && summary.map(r=>r.text).join(" ").length<=650){
      highlights.push(...summary);
      sections.splice(0,end);
    }
  }
  const checks=meta.quality?.independent_checks || [];
  const bindings=meta.quality?.claim_bindings || [];
  const concerns=bindings.filter(b=>checks.some(c=>c.claim_id===b.claim_id && c.verdict!=="supported"));
  const status=warnings[0]||"Research draft";
  const generated=meta.original_generated_at || meta.generated_at;
  const content=[
    {text:"ARA     /     RESEARCH ASSISTANT",bold:true,color:teal,characterSpacing:1.3,margin:[0,16,0,18]},
    line,
    {text:title.trim().replace(/^[a-z]/,c=>c.toUpperCase()),fontSize:28,bold:true,lineHeight:1.12,margin:[0,22,0,8]},
    {text:status,color:status==="Reviewed report"?teal:"#93470B",bold:true,margin:[0,0,0,18]},
    {text:[generated?"Generated "+date(generated*1000):"Exported "+date(Date.now()),
      meta.options?.mode, sources.length+" cited sources",papers.length+" related papers"].filter(Boolean).join("    /    "),
      color:muted,fontSize:10,margin:[0,0,0,24]},
    ...(highlights.length ? [{text:"Executive summary",bold:true,fontSize:14,color:teal,margin:[0,0,0,9]}] : []),
    ...highlights.map(r=>({text:inline(r.text),margin:[0,0,0,9]})),
    ...(concerns.length ? [{text:concerns.length+" findings need independent confirmation. See the review appendix.",
      color:"#93470B",margin:[0,4,0,10]}] : []),
    {toc:{title:{text:"Contents",fontSize:14,color:teal,bold:true,margin:[0,14,0,10]},
      textStyle:{fontSize:10,color:ink},numberStyle:{color:teal,bold:true}},margin:[0,6,0,0]},
    {text:"",pageBreak:"after"}
  ];
  if(warnings.length>1 || status!=="Reviewed report"){
    const ids=new Set((meta.critic_feedback||"").match(/\bC\d+\b/g)||[]);
    content.push({text:"Review limitations",color:"#93470B",bold:true,margin:[0,0,0,6]},
      {text:(ids.size ? ids.size+" claim IDs appear in the review notes. " : "")+
        "Check the original sources before quoting the findings. See the review appendix for details.",
        margin:[0,0,0,12]});
  }
  for(const row of sections){
    if(row.kind==="heading") content.push(heading(row.text));
    else content.push({text:inline(row.text),margin:[0,0,0,9]});
  }
  if(chart?.startsWith("data:image/png;base64,")) content.push({image:chart,fit:[480,350]});
  if(papers.length) content.push(heading("Related research papers"));
  papers.forEach((p,i)=>content.push({unbreakable:true,margin:[0,0,0,13],stack:[
    {text:(i+1)+". "+p.title,bold:true},
    {text:[p.authors?.join(", "),p.year].filter(Boolean).join(" · "),fontSize:9,color:muted},
    {text:[link("View publication",p.url),...(p.pdf_url && p.pdf_url!==p.url?["     ",link("Open PDF",p.pdf_url)]:[])]}
  ]}));
  if(sources.length) content.push(heading("References"));
  for(const s of sources) content.push({unbreakable:true,margin:[0,0,0,12],stack:[
    {text:["["+s.id+"]  ",link(s.title||s.url,s.url)],bold:true},
    {text:[s.authors?.join(", "),s.venue,s.year].filter(Boolean).join(" · "),fontSize:9,color:muted}
  ]});
  if(warnings.length>1 || concerns.length || status!=="Reviewed report"){
    content.push(heading("Review appendix"),...warnings.slice(1).map(text=>({text,margin:[0,0,0,7]})));
    if(!concerns.length && warnings.length<=1) content.push({text:status});
    for(const claim of concerns){
      const check=checks.find(c=>c.claim_id===claim.claim_id);
      content.push({margin:[0,7,0,6],stack:[
        {text:[claim.claim_id+"   ",claim.text,...claim.sources.map(s=>link(" ["+s.id+"]",urls.get(s.id)))],bold:true},
        {text:check.reason || "Independent support was inconclusive.",fontSize:10,color:muted}
      ]});
    }
  }
  const doc={info:{title,author:"ARA"},pageSize:"A4",pageMargins:[54,60,54,58],content,
    defaultStyle:{fontSize:11,lineHeight:1.32,color:ink},
    header:n=>n===1?null:{text:"ARA     /     RESEARCH REPORT",fontSize:9,bold:true,color:teal,margin:[54,25]},
    footer:(n,total)=>({margin:[54,12],columns:[{text:"Agentic Research Assistant"},{text:n+" / "+total,alignment:"right"}],color:muted,fontSize:9}),
    pageBreakBefore:(node,following)=>node.headlineLevel===1 && !following.length};
  return new Promise((resolve,reject)=>{
    pdfMake.createPdf(doc).getBlob(blob=>{try{saveFile(blob,"research-report.pdf");resolve();}catch(e){reject(e);}});
  });
}
