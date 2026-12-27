import { references } from "./references";

export function bibliography(sources, style) {
  if (["bib","ris"].includes(style)) return references(sources, sources.map(s => s.id), style);
  const rows = sources.map((s,i) => {
    const names = (s.authors || []).filter(Boolean);
    const formatted = names.map((name,index) => {
      const parts = name.trim().split(/\s+/);
      if(parts.length < 2 || name.includes(",") || /\b(University|Institute|Agency|Organization|Council|Association)\b/i.test(name)) return name;
      const surname = parts.pop();
      const initials = parts.map(value=>value[0]+".").join(" ");
      if(style==="IEEE") return initials+" "+surname;
      if(style==="APA 7") return surname+", "+initials;
      return index ? name : surname+", "+parts.join(" ");
    });
    const author = style==="MLA" && names.length>=3 ? formatted[0]+", et al."
      : formatted.length>1 ? formatted.slice(0,-1).join(", ")+(formatted.length>2 || style==="APA 7" ? ", " : " ")+(style==="APA 7" ? "& " : "and ")+formatted.at(-1)
      : formatted[0] || "";
    const year = s.year || "n.d.";
    const title = s.title || s.url;
    const venue = s.venue ? s.venue + ". " : "";
    if (style === "IEEE") return "["+(i+1)+"] "+(author ? author+", " : "")+"“"+title+",” "+venue+year+". [Online]. Available: "+s.url;
    if (style === "MLA") return (author ? author.replace(/\.$/,"")+". " : "")+"“"+title+".” "+venue+(s.year ? year+", " : "")+s.url+".";
    if (style === "Chicago") return (author ? author.replace(/\.$/,"")+". " : "")+year+". “"+title+".” "+venue+s.url+".";
    return (author ? author.replace(/\.$/,"")+". ("+year+"). "+title+"." : title+". ("+year+").")+" "+venue+s.url;
  });
  if (style !== "IEEE") rows.sort((a,b) => a.localeCompare(b));
  return rows.join("\n\n");
}

export function saveFile(content, name) {
  const url = URL.createObjectURL(content instanceof Blob ? content : new Blob([content],{type:"text/plain;charset=utf-8"}));
  const a = document.createElement("a");
  a.href=url; a.download=name; a.click();
  setTimeout(()=>URL.revokeObjectURL(url),60000);
}

export function blocks(markdown, sources) {
  const lines = markdown.split("\n").filter(s => s.trim()).map(s => ({
    kind:s.startsWith(">") ? "warning" : /^#+ /.test(s) ? "heading" : "body",
    text:s.replace(/^(?:#+|>)\s*/, "").replace(/\*\*/g,"")
      .replace(/\[(S\d+)\]\([^)]+\)/g,"[$1]").replace(/\[([^\]]+)\]\(([^)]+)\)/g,"$1 ($2)")
  }));
  if (sources.length) lines.push({kind:"heading",text:"References"}, ...sources.map(s => ({
    kind:"body", text:"["+s.id+"] "+s.title+" — "+s.url
  })));
  return lines;
}

function escapeTex(text) {
  const special = {"\\":"\\textbackslash{}", "~":"\\textasciitilde{}", "^":"\\textasciicircum{}"};
  return text.replace(/[\\{}$%&#_^~]/g, ch => special[ch] || "\\"+ch);
}

export async function documentFile(type, title, rows, chart) {
  if (type === "tex") {
    const body = rows.map(r => r.kind === "heading" ? "\\section*{"+escapeTex(r.text)+"}" : escapeTex(r.text));
    return saveFile(["% Compile with XeLaTeX or LuaLaTeX","\\documentclass{article}","\\usepackage{fontspec}",
      "\\begin{document}","\\section*{"+escapeTex(title)+"}",...body,"\\end{document}"].join("\n\n"),"research-report.tex");
  }
  if (type === "docx") {
    const {Document, Packer, Paragraph, HeadingLevel, Footer, PageNumber, TextRun} = await import("docx");
    const file = new Document({sections:[{
      footers:{default:new Footer({children:[new Paragraph({children:[new TextRun({children:["ARA    ·    ",PageNumber.CURRENT]})]})]})},
      children:[new Paragraph({text:title,heading:HeadingLevel.TITLE}), ...rows.map(r => new Paragraph({
        heading:r.kind === "heading" ? HeadingLevel.HEADING_1 : undefined, spacing:{after:180},
        children:[new TextRun({text:r.text,italics:r.kind==="warning"})]
      }))]
    }]});
    return saveFile(await Packer.toBlob(file),"research-report.docx");
  }
  if (type === "pptx") {
    const {default:Slides} = await import("pptxgenjs");
    const deck = new Slides();
    deck.layout="LAYOUT_WIDE";
    function slide(heading,body) {
      const page=deck.addSlide();
      page.background={color:"191817"};
      page.addText("ARA     /     RESEARCH ASSISTANT",{x:.8,y:.45,w:11,h:.4,color:"69C6B4",fontSize:13,bold:true});
      page.addText(heading,{x:.8,y:1,w:11.7,h:1.4,fontSize:30,bold:true,color:"F6F3ED",fit:"shrink"});
      page.addText(body,{x:.8,y:2.65,w:11.7,h:4.1,fontSize:19,color:"DFDDD9",valign:"top",fit:"shrink"});
      page.slideNumber={x:12,y:7,color:"69C6B4",fontSize:11};
    }
    let heading=title, body="";
    function flush(){if(body) slide(heading,body); body="";}
    for(const row of rows){
      if(row.kind==="heading"){flush(); heading=row.text; continue;}
      if(body.length+row.text.length>560) flush();
      body += (body ? "\n\n" : "")+row.text;
    }
    flush();
    return deck.writeFile({fileName:"research-slides.pptx"});
  }
  const frame=document.createElement("iframe");
  frame.style.cssText="position:fixed;width:1px;height:1px;bottom:0;left:-10px;border:0";
  document.body.append(frame);
  const doc=frame.contentDocument;
  doc.title="ARA Research Report";
  function add(tag,text){
    const el=doc.createElement(tag);
    el.textContent=text;
    doc.body.append(el);
    return el;
  }
  add("style","@page{margin:20mm;@bottom-right{content:counter(page)}}body{font:12pt/1.55 Georgia;overflow-wrap:anywhere}h1,h2{color:#145c53;break-after:avoid}h1{margin-top:20vh}aside{border-left:3px solid #936718;padding-left:12px}article{break-after:page}img{max-width:100%}");
  add("h1",title);
  add("article","ARA  /  Research Assistant  ·  "+rows[0].text);
  for(const row of rows) add(row.kind==="heading"?"h2":row.kind==="warning"?"aside":"p",row.text);
  if(chart?.startsWith("data:image/png;base64,")){
    const img=add("img",""); img.src=chart; await img.decode().catch(()=>{});
  }
  frame.contentWindow.addEventListener("afterprint",()=>setTimeout(()=>frame.remove(),500),{once:true});
  frame.contentWindow.print();
}
