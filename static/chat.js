// The browser only knows about our own backend. No API key, no Anthropic URL.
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
    pending.textContent = data.reply;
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
