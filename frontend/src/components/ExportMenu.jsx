import {useRef, useState} from "react";
import {bibliography, blocks, documentFile, saveFile} from "../exportFiles";

export default function ExportMenu({metadata, pdfMarkdown, title, markdown, evidence, cited, chart, onMessage}) {
  const menu=useRef(null);
  const trigger=useRef(null);
  const [all,setAll]=useState(false);
  const [busy,setBusy]=useState(false);
  const sources=evidence.filter(s=> (all || cited.includes(s.id)) && s.link_status!=="missing");
  function open() {
    const el=menu.current;
    if(el.matches(":popover-open")) return el.hidePopover();
    el.showPopover();
    const rect=trigger.current.getBoundingClientRect();
    el.style.left=Math.max(8, Math.min(innerWidth-el.offsetWidth-8,rect.right-el.offsetWidth))+"px";
    el.style.top=Math.max(8,Math.min(rect.bottom+6,innerHeight-el.offsetHeight-8))+"px";
    el.querySelector("button").focus();
  }
  function close(){
    menu.current.hidePopover();
    trigger.current.focus({preventScroll:true});
  }
  async function run(type){
    close();
    setBusy(true);
    try {
      if(type==="pdf"){
        const {reportPdf}=await import("../reportPdf");
        await reportPdf(title || "Research report",blocks(pdfMarkdown,[]),metadata,chart);
      } else if(["docx","tex","pptx"].includes(type)){
        await documentFile(type,title || "Research report",blocks(markdown,evidence.filter(s=>cited.includes(s.id))),chart);
      } else {
        const ext=["bib","ris"].includes(type)?type:type.toLowerCase()+".txt";
        saveFile(bibliography(sources,type),"sources."+ext);
      }
    } catch {onMessage("Export failed. Please retry or download Markdown.");}
    finally {setBusy(false);}
  }
  function item(name,type,hint,disabled=false){
    return <button type="button" disabled={disabled} onClick={()=>run(type)}>{name}<small>{hint}</small></button>;
  }
  return <>
    <button ref={trigger} onClick={open} disabled={busy} aria-haspopup="dialog">{busy?"Preparing…":"Export ▾"}</button>
    <div className="export-list" popover="auto" ref={menu} role="dialog" aria-label="Export report"
      onKeyDown={e=>{if(e.key==="Escape"){e.stopPropagation();close();}}}>
      <strong>Document</strong>
      {item("Download PDF","pdf",".pdf")}
      {item("Microsoft Word","docx",".docx")}
      <a download="research-report.md" onClick={close} href={"data:text/markdown;charset=utf-8,"+encodeURIComponent(markdown)}>Markdown<small aria-hidden="true">.md</small></a>
      {item("LaTeX","tex",".tex")}
      <strong>Presentation</strong>
      {item("PowerPoint","pptx",".pptx")}
      <strong>References · {sources.length}</strong>
      <label><input type="checkbox" checked={all} onChange={e=>setAll(e.target.checked)}/> Include uncited sources</label>
      {item("BibTeX","bib",".bib",!sources.length)}
      {item("RIS","ris",".ris",!sources.length)}
      <p>Style drafts · Check missing author and publication details before submission.</p>
      {["APA 7","IEEE","MLA","Chicago"].map(style=><div key={style}>{item(style,style,".txt",!sources.length)}</div>)}
    </div>
  </>;
}
