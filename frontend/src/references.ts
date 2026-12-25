type Source = {id:string; link_status?:string; title:string; url:string; authors?:string[]; year?:number|string};
const field = (value:string) => value.replace(/[{}\\\r\n]/g, " ").trim();
const bib = (text:string) => field(text).replace(/([&%$#_])/g, "\\$1");

export function references(sources:Source[], cited:string[], format:"ris"|"bib") {
  return sources.filter(s => cited.includes(s.id) && s.link_status !== "missing").map(s => {
    const authors = s.authors || [];
    if (format === "ris") return ["TY  - GEN", "TI  - " + field(s.title),
      ...authors.map(a => "AU  - " + field(a)), ...(s.year ? ["PY  - " + field(String(s.year))] : []),
      "UR  - " + field(s.url), "ER  - "].join("\r\n");
    const values = {title:s.title, author:authors.join(" and "), year:String(s.year || ""), url:s.url};
    return "@misc{" + s.id + ",\n" + Object.entries(values).filter(([,v]) => v)
      .map(([k,v]) => "  " + k + " = {" + bib(v) + "}").join(",\n") + "\n}";
  }).join("\r\n\r\n");
}
