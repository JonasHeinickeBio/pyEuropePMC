const BASE = "/api";

async function request(path, options = {}) {
  const response = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    let message = `Request failed with status ${response.status}`;
    if (typeof body.detail === "string") {
      message = body.detail;
    } else if (Array.isArray(body.detail)) {
      message = body.detail.map((item) => item.msg).join("; ");
    }
    throw new Error(message);
  }
  return response.json();
}

export const api = {
  search: (query, size = 20) =>
    request(`/search?q=${encodeURIComponent(query)}&size=${size}`),
  library: () => request("/library"),
  save: (paper) => request("/library", { method: "POST", body: JSON.stringify(paper) }),
  remove: (pmcid) => request(`/library/${pmcid}`, { method: "DELETE" }),
  download: (pmcid) => request(`/library/${pmcid}/download`, { method: "POST" }),
  text: (pmcid) => request(`/library/${pmcid}/text`),
  pdfUrl: (pmcid) => `${BASE}/library/${pmcid}/pdf`,
};
