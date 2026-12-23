import { useEffect, useRef, useState } from "react";
import ReportView from "./ReportView";

export function Mark({ size = 32 }) {
  return <svg width={size} height={size} viewBox="0 0 48 48" fill="currentColor" className="folio-mark" aria-hidden="true">
    <path d="M2 16 21 24 24 44 4 35Z" opacity=".56"/>
    <path d="M9 6 23 18 23 22 9 16Z" opacity=".85"/>
    <path d="M19 2 30 12 25 21 24 16 19 12Z"/>
    <path d="M26 22 35 6 42 5 36 15Z" opacity=".78"/>
    <path d="M26 24 46 15 43 35 26 44Z"/>
  </svg>;
}

const paths = {
  arrow: "M5 12h14m-6-6 6 6-6 6",
  refresh: "M20 10a8 8 0 1 0-2 8M20 4v6h-6",
  graph: "M4 4v16h16M7 14l4-5 4 3 5-7",
  book: "M12 6Q7 3 3 5v14q4-2 9 1 5-3 9-1V5q-4-2-9 1v14",
  sun: "M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1",
  close: "M6 6l12 12M18 6 6 18",
  attach: "M21 11 12 20a6 6 0 0 1-8-9l8-8a4 4 0 0 1 6 6l-8 8a2 2 0 0 1-3-3l8-8",
  globe: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M2 12h20M12 2Q4 12 12 22 20 12 12 2",
};
export function Icon({ name }) {
  return <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]}/></svg>;
}

const prompts = [
  ["How are sodium-ion batteries changing electric vehicles?", "What does research say about sleep and memory?", "How do cities keep streets cool during heat waves?"],
  ["Compare solar and wind power costs over the last decade.", "How does reading on paper affect comprehension?", "Which crops grow best in vertical farms?"],
  ["What explains the rise of smaller language models?", "How does music affect concentration while studying?", "What makes a building energy efficient?"],
];

export function Suggestions({ choose }) {
  const [group, setGroup] = useState(0);
  return <section className="ideas" aria-label="Suggested questions">
    <div className="idea-head">Try a question
      <button onClick={() => setGroup((group + 1) % prompts.length)} aria-label="Show other questions" title="Show other questions"><Icon name="refresh"/></button>
    </div>
    {prompts[group].map((text, i) => <button className="idea" key={text} onClick={() => choose(text)}>
      <Icon name={["graph","book","sun"][i]}/><span>{text}</span><Icon name="arrow"/>
    </button>)}
  </section>;
}

const sample = {
  review_status: "sample",
  cited: ["S1", "S2"],
  evidence: [
    { id: "S1", title: "East roof · trial log", passage: "Over seven days the east array generated 42 kWh. It received morning sun.", url: "#east" },
    { id: "S2", title: "West roof · trial log", passage: "The west array generated 49 kWh in the same week. It received afternoon sun.", url: "#west" },
  ],
};
const text = "# Which roof produced more solar power?\n\n## Findings\nThe east array generated 42 kWh over seven days. [S1](#east) The west array produced 49 kWh in the same period. [S2](#west)\n\n## What we can conclude\nThe west roof led by 7 kWh that week. One week of data is too short to predict annual output.";

export function Preview({ kind, close, signIn, url }) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return <dialog ref={ref} className={"preview " + kind} aria-label={kind === "login" ? "Sign in" : "Sample report"}
    onCancel={close} onClick={e => { if (e.target === ref.current) close(); }}>
    <div className="preview-body">
      <button className="close-preview" onClick={close} aria-label="Close"><Icon name="close"/></button>
      {kind === "login" ? <>
        <Mark size={42}/><h2>Keep your research together</h2>
        <p>Sign in to run searches, work with PDFs and revisit your reports. Your question will be here when you return.</p>
        <a href={url} onClick={signIn} className="login-action">Continue with Google <Icon name="arrow"/></a>
      </> : <ReportView report={text} metadata={sample}/>}
    </div>
  </dialog>;
}
