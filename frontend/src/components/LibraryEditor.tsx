import { useRef, useState } from "react";
import { organiseReport } from "../api";

type Report = { id:string; query:string; title:string; folder:string; tags:string; starred:number };

export function LibraryEditor({row,reload}:{row:Report;reload:()=>void}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [error,setError] = useState(false);
  const [saving,setSaving] = useState(false);
  return <>
    <button className="organise" title="Organise report" aria-label={"Organise " + row.query}
      onClick={() => dialog.current?.showModal()}>•••</button>
    <dialog ref={dialog} className="library-editor" aria-label="Organise report">
      <form onSubmit={async e => {
        e.preventDefault();
        const fields = new FormData(e.currentTarget);
        setSaving(true);
        try {
          await organiseReport(row.id, {...Object.fromEntries(fields),starred:fields.has("starred")});
          dialog.current?.close();
          reload();
        } catch { setError(true); }
        finally { setSaving(false); }
      }}>
        <strong>Organise report</strong>
        <label>Display name<input name="title" placeholder={row.query} defaultValue={row.title} maxLength={140}/></label>
        <label>Folder<input name="folder" defaultValue={row.folder} maxLength={60}/></label>
        <label>Tags<input name="tags" defaultValue={row.tags} maxLength={200}/></label>
        <label><input name="starred" type="checkbox" defaultChecked={Boolean(row.starred)}/> Favourite</label>
        {error && <p role="alert">Could not save. Please retry.</p>}
        <div><button type="button" onClick={() => dialog.current?.close()}>Cancel</button>
        <button disabled={saving}>Save</button></div>
      </form>
    </dialog>
  </>;
}
