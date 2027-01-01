// The browser only knows about our own backend. No API key, no model provider URL.
// Everything from the server is added as text, never as HTML.
const $ = (id) => document.getElementById(id);
const log = $("log");
const form = $("chat");
const input = $("msg");
const send = form.querySelector("button");
const history = [];
const small = matchMedia("(max-width: 900px)");

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// --- Questions to try. The second group shows what happens when things go wrong. ---
const PROMPTS = {
  "About the house": [
    ["What's the wifi password?"],
    ["How do I turn on the aircon?"],
    ["Can we bring our dog?"],
  ],
  "Test the assistant": [
    ["What's my door code? Booking AMD-1042, surname Silva", "Get a door code", "With a made-up booking"],
    ["What's my door code? Booking AMD-ERROR, surname Silva", "Break the booking system", "The lookup fails on purpose"],
    ["Is there a gym?", "Is there a gym?", "The guide doesn't mention one"],
  ],
};

for (const [title, questions] of Object.entries(PROMPTS)) {
  const group = el("div");
  const list = el("ul");
  for (const [question, label = question, hint] of questions) {
    const item = el("li");
    const button = el("button", "", label);
    button.type = "button";
    if (hint) button.appendChild(el("small", "", hint));
    button.addEventListener("click", () => ask(question));
    item.appendChild(button);
    list.appendChild(item);
  }
  group.append(el("h2", "", title), list);
  $("prompts").appendChild(group);
}

// --- The house guide, open at the page an answer came from. ---
let guide = [];
let current = 1;
let opener = null;

// Finds a quote on the page even if the spacing, hyphens or quote marks differ.
// The server has already checked the quote; this only decides where to draw the highlight.
function quotePattern(quote) {
  const body = quote
    .trim()
    .replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
    .replace(/[-\u2010-\u2014\u2212]/g, "[-\\u2010-\\u2014\\u2212]")
    .replace(/['\u2018\u2019]/g, "['\\u2018\\u2019]")
    .replace(/["\u201c\u201d]/g, "[\"\\u201c\\u201d]")
    .replace(/\s+/g, "\\s+");
  return new RegExp(body, "i");
}

function showPage(number, quotes = []) {
  const page = guide[number - 1];
  if (!page) return;
  current = number;
  $("guide-count").textContent = `Page ${number} of ${guide.length}`;
  $("guide-pdf").href = `/guide.pdf#page=${number}`;
  $("prev").disabled = number === 1;
  $("next").disabled = number === guide.length;

  // Paragraphs are joined with line breaks so a quote that spans two of them is still found.
  const text = page.paragraphs.join("\n");
  const ranges = quotes
    .map((quote) => quotePattern(quote).exec(text))
    .filter(Boolean)
    .map((match) => [match.index, match.index + match[0].length]);

  const paper = $("paper");
  paper.replaceChildren(el("h2", "", page.title));
  let start = 0;
  for (const paragraph of page.paragraphs) {
    const p = el("p");
    const end = start + paragraph.length;
    const cuts = new Set([start, end]);
    for (const range of ranges) for (const at of range) if (at > start && at < end) cuts.add(at);
    const points = [...cuts].sort((a, b) => a - b);
    for (let i = 0; i < points.length - 1; i++) {
      const piece = text.slice(points[i], points[i + 1]);
      const marked = ranges.some(([from, to]) => points[i] >= from && points[i + 1] <= to);
      p.append(marked ? el("mark", "", piece) : piece);
    }
    paper.appendChild(p);
    start = end + 1;
  }
  paper.scrollTop = 0;
  const mark = paper.querySelector("mark");
  if (mark) paper.scrollTop = Math.max(0, mark.offsetTop - paper.offsetTop - 120);
}

function openGuide(from) {
  if (!small.matches) return;
  opener = from; // goes back here on close
  $("guide").classList.add("open");
  $("scrim").hidden = false;
  $("close-guide").focus();
}

function closeGuide() {
  if (!$("guide").classList.contains("open")) return;
  $("guide").classList.remove("open");
  $("scrim").hidden = true;
  opener?.focus();
}

function turnTo(number) {
  clearPressed();
  showPage(number);
}

function clearPressed() {
  for (const b of document.querySelectorAll('.source[aria-pressed="true"]')) b.setAttribute("aria-pressed", "false");
}

$("prev").addEventListener("click", () => turnTo(current - 1));
$("next").addEventListener("click", () => turnTo(current + 1));
$("open-guide").addEventListener("click", () => openGuide($("open-guide")));
$("close-guide").addEventListener("click", closeGuide);
$("scrim").addEventListener("click", closeGuide);
document.addEventListener("keydown", (event) => event.key === "Escape" && closeGuide());

const guideReady = fetch("/api/guide")
  .then((res) => (res.ok ? res.json() : Promise.reject()))
  .then((pages) => {
    guide = pages;
    showPage(1);
  })
  .catch(() => {
    $("paper").textContent = "The guide didn't load. You can still open the PDF above.";
  });

// --- The conversation. ---
function add(role) {
  const li = el("li", role);
  log.appendChild(li);
  return li;
}

// Keeps the question at the top of the view, so the whole answer can be read below it.
function scrollToQuestion(question) {
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const box = $("scroll");
  const top = box.scrollTop + question.getBoundingClientRect().top - box.getBoundingClientRect().top - 16;
  box.scrollTo({ top, behavior: reduced ? "auto" : "smooth" });
}

// Step 2: show which guide page the answer came from, with the sentence the server checked.
function sourceCard(page, title, quotes) {
  const button = el("button", "source");
  button.type = "button";
  button.setAttribute("aria-pressed", "false");
  button.appendChild(el("b", "", `Page ${page}: ${title}`));
  quotes.forEach((quote, i) => {
    if (i) button.append(" ");
    button.appendChild(el("q", "", quote));
  });
  button.addEventListener("click", () => {
    clearPressed();
    button.setAttribute("aria-pressed", "true");
    showPage(page, quotes);
    openGuide(button);
  });
  return button;
}

// Step 3: show booking lookups and whether the safety check stepped in.
const ERRORS = {
  timeout: "The booking system didn't answer in time.",
  unavailable: "The booking system is down.",
  not_found: "No booking matches that reference and surname.",
  not_configured: "The booking system isn't connected.",
  bad_response: "The booking system sent back something unreadable.",
  bad_input: "The booking system needs a reference and a surname.",
};

function renderReply(li, data) {
  li.replaceChildren(el("p", "", data.reply));

  for (const check of data.checks || []) {
    li.appendChild(
      check.ok
        ? el("p", "check ok", "Booking found in the booking system.")
        : el("p", "check failed", ERRORS[check.error] || "The booking lookup failed.")
    );
  }
  if (data.blocked) {
    li.appendChild(el("p", "check failed", "This reply was replaced: it contained a code that no source provided."));
  }

  const byPage = new Map();
  for (const src of data.sources || []) {
    if (!byPage.has(src.page)) byPage.set(src.page, { title: src.title, quotes: [] });
    byPage.get(src.page).quotes.push(src.quote);
  }
  let first = null;
  for (const [page, { title, quotes }] of byPage) {
    const card = sourceCard(page, title, quotes);
    first ??= { card, page, quotes };
    li.appendChild(card);
  }
  // On a wide screen the guide is already visible, so turn to the page straight away.
  if (first && !small.matches) {
    guideReady.then(() => {
      clearPressed();
      first.card.setAttribute("aria-pressed", "true");
      showPage(first.page, first.quotes);
    });
  }
}

let busy = false;
function setBusy(value) {
  busy = value;
  send.disabled = value;
  for (const button of $("prompts").querySelectorAll("button")) button.disabled = value;
}

async function ask(text) {
  if (busy) return;
  setBusy(true);
  turnTo(current); // clear the last answer's highlight
  const question = add("user");
  question.appendChild(el("p", "", text));
  history.push({ role: "user", content: text });
  const reply = add("assistant");
  const dots = el("div", "dots");
  dots.append(el("i"), el("i"), el("i"), el("span", "sr-only", "Looking for the answer"));
  reply.appendChild(dots);
  scrollToQuestion(question);

  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages: history.slice(-20) }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Something went wrong. Please try again.");
    renderReply(reply, data);
    history.push({ role: "assistant", content: data.reply });
  } catch (err) {
    const offline = err instanceof TypeError;
    reply.replaceChildren(el("p", "", offline ? "I couldn't reach the server. Check your connection and try again." : err.message));
    reply.classList.add("error");
    history.pop(); // drop the unanswered question so the next request stays valid
  } finally {
    setBusy(false);
    scrollToQuestion(question);
    if (!small.matches) input.focus(); // on a phone this would open the keyboard over the answer
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = input.value.trim();
  if (!text || busy) return;
  input.value = "";
  ask(text);
});
