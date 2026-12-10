// The browser only knows about our own backend. No API key, no model provider URL.
const log = document.getElementById("log");
const form = document.getElementById("chat");
const input = document.getElementById("msg");
const button = form.querySelector("button");
const history = [];

function add(role, text) {
  const li = document.createElement("li");
  li.className = role;
  li.textContent = text;
  log.appendChild(li);
  li.scrollIntoView({ block: "end" });
  return li;
}

// Step 2: show which guide page each part of the answer came from.
function pageLink(page) {
  const a = document.createElement("a");
  a.href = `/guide.pdf#page=${page}`;
  a.target = "_blank";
  a.rel = "noopener";
  a.className = "cite";
  a.textContent = `p. ${page}`;
  return a;
}

function renderReply(li, data) {
  li.textContent = "";
  const parts = data.parts && data.parts.length ? data.parts : [{ text: data.reply, pages: [] }];
  const body = document.createElement("p");
  for (const part of parts) {
    body.appendChild(document.createTextNode(part.text));
    for (const page of part.pages) body.appendChild(pageLink(page));
  }
  li.appendChild(body);

  // Step 3: show booking lookups and whether the safety check stepped in.
  const ERRORS = {
    timeout: "didn't answer in time",
    unavailable: "is down",
    not_found: "found no matching booking",
    not_configured: "isn't connected",
    bad_response: "sent back something unreadable",
    bad_input: "needs a reference and surname",
  };
  for (const check of data.checks || []) {
    const note = document.createElement("p");
    note.className = check.ok ? "check ok" : "check failed";
    note.textContent = check.ok
      ? "✓ Checked the booking system"
      : `✗ Booking system ${ERRORS[check.error] || "failed"}`;
    li.appendChild(note);
  }
  if (data.blocked) {
    const note = document.createElement("p");
    note.className = "check failed";
    note.textContent = "Safety check: the reply contained a code nobody provided, so it was blocked.";
    li.appendChild(note);
  }

  if (data.sources && data.sources.length) {
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    const pages = [...new Set(data.sources.map((s) => s.page))];
    summary.textContent = `Sources: guest guide, ${pages.map((p) => "p. " + p).join(", ")}`;
    details.appendChild(summary);
    for (const src of data.sources) {
      const q = document.createElement("blockquote");
      q.textContent = `“${src.quote}”`;
      const cite = document.createElement("cite");
      cite.appendChild(pageLink(src.page));
      cite.appendChild(document.createTextNode(` ${src.title}`));
      q.appendChild(cite);
      details.appendChild(q);
    }
    li.appendChild(details);
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  add("user", text);
  history.push({ role: "user", content: text });
  button.disabled = true;
  const pending = add("assistant pending", "…");

  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages: history.slice(-20) }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Something went wrong.");
    renderReply(pending, data);
    pending.className = "assistant";
    history.push({ role: "assistant", content: data.reply });
  } catch (err) {
    pending.textContent = typeof err.message === "string" ? err.message : "Something went wrong.";
    pending.className = "assistant error";
    history.pop(); // drop the unanswered question so the next request stays valid
  } finally {
    button.disabled = false;
    input.focus();
  }
});
