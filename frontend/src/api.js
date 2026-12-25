const API_BASE = import.meta.env.VITE_API_BASE || "http://localhost:8000";

function authHeaders() {
  const token = sessionStorage.getItem("token");
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export function loginUrl() {
  return `${API_BASE}/auth/login`;
}

export async function fetchMe() {
  if (!sessionStorage.getItem("token")) return null;
  // 8-second timeout so a sleeping Render backend doesn't freeze the app
  // on the "Loading..." screen forever. If the request times out or fails,
  // we treat the user as logged out and let them interact normally.
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 8000);
  try {
    const res = await fetch(`${API_BASE}/auth/me`, {
      headers: authHeaders(),
      signal: controller.signal,
    });
    if (!res.ok) return null;
    return res.json();
  } catch {
    return null; // timeout or network error → treat as unauthenticated
  } finally {
    clearTimeout(timer);
  }
}

export async function fetchReports(search = "", before = "", starred = false) {
  const params = new URLSearchParams({ search, before, starred });
  const res = await fetch(`${API_BASE}/api/reports?${params}`, { headers: authHeaders() });
  if (!res.ok) throw new Error("Failed to load history");
  return res.json();
}

export async function fetchReport(reportId) {
  const res = await fetch(`${API_BASE}/api/reports/${reportId}`, {
    headers: authHeaders(),
  });
  if (!res.ok) throw new Error("Failed to load report");
  return res.json();
}

export async function deleteReport(reportId) {
  const res = await fetch(`${API_BASE}/api/reports/${reportId}`, {
    method: "DELETE",
    headers: authHeaders(),
  });
  if (!res.ok) throw new Error("Failed to delete report");
  return res.json();
}

export async function askFollowUp(reportId, question, history, compareId) {
  const res = await fetch(`${API_BASE}/api/reports/${reportId}/follow-up`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify({ question, history: history.slice(-10), compare_id: compareId || null }),
  });
  if (res.status === 401) throw new Error("UNAUTHENTICATED");
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Follow-up failed");
  }
  const data = await res.json();
  return data.answer;
}

export async function startResearch(query, options) {
  const res = await fetch(`${API_BASE}/api/research`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify({ query, ...options }),
  });
  if (res.status === 401) throw new Error("UNAUTHENTICATED");
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail || "Failed to start research job");
  }
  const data = await res.json();
  return data.job_id;
}

export function cancelResearch(id) {
  return fetch(`${API_BASE}/api/research/${encodeURIComponent(id)}`, {
    method: "DELETE", headers: authHeaders(),
  }).then(async res => res.ok && (await res.json()).cancelled === true).catch(() => false);
}

// The API only writes one JSON data line per event. Use authenticated fetch
// so credentials never travel in a stream URL. Reopening replays the same job.
export function streamResearch(jobId, { onStep, onFinal, onError, onReset }) {
  const controller = new AbortController();
  async function read() {
    try {
      const res = await fetch(`${API_BASE}/api/research/${encodeURIComponent(jobId)}/stream`, {
        headers: authHeaders(), signal: controller.signal,
      });
      if (res.status === 401) return onError("Your session expired. Sign in again.");
      if (res.status === 404) return onError("This report job expired. Start a new search.");
      if (!res.ok) throw new Error();
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
      let buffer = "";
      while (!controller.signal.aborted) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += value;
        const events = buffer.split(/\r?\n\r?\n/);
        buffer = events.pop();
        for (const block of events) {
          const event = /^event: (.+)$/m.exec(block)?.[1];
          const raw = /^data: (.+)$/m.exec(block)?.[1];
          if (!raw || controller.signal.aborted) continue;
          const data = JSON.parse(raw);
          if (event === "reset") onReset();
          if (event === "agent_step") onStep(data);
          if (event === "failed") return onError(data.message);
          if (event === "final_report") return onFinal(data);
        }
      }
    } catch {
      // A closed connection leaves the durable job intact.
    }
    if (!controller.signal.aborted) onError("Connection interrupted. Reconnect to this report.", true);
  }
  read();
  return () => controller.abort();
}


// ─────────────────────────────────────────────────────────────────────────────
// Tools API — Paraphrase, Plagiarism, Writing Style, PDF, Summarize, Gaps
// ─────────────────────────────────────────────────────────────────────────────

export async function paraphraseText(text, style = "academic") {
  const res = await fetch(`${API_BASE}/api/paraphrase`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify({ text, style }),
  });
  if (res.status === 401) throw new Error("UNAUTHENTICATED");
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Paraphrase failed");
  }
  return res.json();
}

export async function checkPlagiarism(text) {
  const res = await fetch(`${API_BASE}/api/plagiarism-check`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify({ text }),
  });
  if (res.status === 401) throw new Error("UNAUTHENTICATED");
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Plagiarism check failed");
  }
  return res.json();
}

export async function detectAIContent(text) {
  const res = await fetch(`${API_BASE}/api/ai-detect`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify({ text }),
  });
  if (res.status === 401) throw new Error("UNAUTHENTICATED");
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Style analysis failed");
  }
  return res.json();
}

export async function extractTextFromFile(file) {
  const formData = new FormData();
  formData.append("file", file);
  const res = await fetch(`${API_BASE}/api/extract-text`, {
    method: "POST",
    headers: authHeaders(),
    body: formData,
  });
  if (res.status === 401) throw new Error("UNAUTHENTICATED");
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Could not extract text from that file");
  }
  return res.json(); // { text, filename, kind, char_count, truncated }
}

export async function uploadPDF(file) {
  const formData = new FormData();
  formData.append("file", file);
  const res = await fetch(`${API_BASE}/api/pdf-upload`, {
    method: "POST",
    headers: authHeaders(),   // no Content-Type — browser sets multipart boundary
    body: formData,
  });
  if (res.status === 401) throw new Error("UNAUTHENTICATED");
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "PDF upload failed");
  }
  return res.json();
}

export async function chatWithPDF(sessionId, question) {
  const res = await fetch(`${API_BASE}/api/pdf-chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify({ session_id: sessionId, question }),
  });
  if (res.status === 401) throw new Error("UNAUTHENTICATED");
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "PDF chat failed");
  }
  return res.json();
}

export async function deletePDFSession(sessionId) {
  const res = await fetch(`${API_BASE}/api/pdf-session/${encodeURIComponent(sessionId)}`, {
    method: "DELETE",
    headers: authHeaders(),
  });
  if (res.status === 401) throw new Error("UNAUTHENTICATED");
  if (!res.ok) throw new Error("Failed to remove PDF");
  return res.json();
}

export async function summarizeText(text, mode = "brief") {
  const res = await fetch(`${API_BASE}/api/summarize`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify({ text, mode }),
  });
  if (res.status === 401) throw new Error("UNAUTHENTICATED");
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Summarization failed");
  }
  return res.json();
}

export async function findResearchGaps(text, signal) {
  const res = await fetch(`${API_BASE}/api/research-gaps`, {
    signal,
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify({ text }),
  });
  if (res.status === 401) throw new Error("UNAUTHENTICATED");
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Research gap analysis failed");
  }
  return res.json();
}

export async function saveNotes(reportId, notes) {
  const res = await fetch(API_BASE + "/api/reports/" + encodeURIComponent(reportId) + "/notes", {
    method: "PUT", headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify({ notes }),
  });
  if (!res.ok) throw new Error("Could not save notes. Retry or sign in again.");
}

export async function organiseReport(id, fields) {
  const response = await fetch(`${API_BASE}/api/reports/${encodeURIComponent(id)}/library`, {
    method: "PUT", headers: { ...authHeaders(), "Content-Type": "application/json" },
    body: JSON.stringify(fields),
  });
  if (!response.ok) throw new Error("Could not save changes.");
}
