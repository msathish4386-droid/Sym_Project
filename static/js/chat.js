// Chat page. All server text is inserted with textContent, never innerHTML.
(() => {
  "use strict";
  const config = JSON.parse(document.getElementById("chat-config").textContent);
  const initial = JSON.parse(document.getElementById("initial-messages").textContent);
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const log = document.getElementById("chat-log");
  const form = document.getElementById("chat-form");
  const input = document.getElementById("question");
  const send = document.getElementById("send");
  const emptyState = document.getElementById("empty-state");
  let sessionId = config.sessionId;
  let busy = false;

  const STATUS_TEXT = {
    suggested: "Suggested addition – not adopted policy",
    draft: "Policy not yet approved",
  };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  async function post(url, body) {
    const response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
      credentials: "same-origin",
      body: JSON.stringify(body),
    });
    let data = {};
    try { data = await response.json(); } catch (_) { /* non-JSON error page */ }
    if (!response.ok) {
      const fallback = response.status === 429 ? "You're asking too quickly. Please wait a moment and try again."
        : response.status === 403 ? "Your session has expired. Please reload the page and sign in again."
        : "Something went wrong. Please try again.";
      throw new Error(data.error || data.detail || fallback);
    }
    return data;
  }

  // Render "- item" lines as lists and "[n]" as citation markers.
  function renderAnswer(text, container) {
    let list = null;
    for (const raw of text.split("\n")) {
      const line = raw.trim().replace(/\*\*/g, "");
      if (!line) { list = null; continue; }
      const bullet = /^([-*•]|\d+\.)\s+/.test(line);
      let target;
      if (bullet) {
        if (!list) { list = el("ul", "mb-2"); container.appendChild(list); }
        target = el("li");
        list.appendChild(target);
      } else {
        list = null;
        target = el("p", "mb-2");
        container.appendChild(target);
      }
      const content = bullet ? line.replace(/^([-*•]|\d+\.)\s+/, "") : line;
      for (const part of content.split(/(\[\d+\])/)) {
        const match = part.match(/^\[(\d+)\]$/);
        if (match) {
          const ref = el("a", "cite-ref", match[1]);
          ref.href = "#";
          ref.title = "Show source " + match[1];
          ref.addEventListener("click", (event) => {
            event.preventDefault();
            const source = container.closest(".msg").querySelector(`[data-ref="${match[1]}"]`);
            if (source) { source.open = true; source.scrollIntoView({ block: "nearest", behavior: "smooth" }); }
          });
          target.appendChild(ref);
        } else if (part) {
          target.appendChild(document.createTextNode(part));
        }
      }
    }
  }

  function renderCitations(citations, container) {
    if (!citations || !citations.length) return;
    const wrap = el("div", "citations mt-2");
    wrap.appendChild(el("div", "small fw-semibold text-body-secondary mb-1", "Sources"));
    for (const c of citations) {
      const item = el("details", "citation");
      item.dataset.ref = c.ref;
      const summary = el("summary");
      summary.appendChild(el("span", "badge text-bg-secondary me-2", String(c.ref)));
      summary.appendChild(el("span", "fw-medium", c.policy_title || c.document));
      const meta = [c.policy_number, c.section, c.pages].filter(Boolean).join(" · ");
      if (meta) summary.appendChild(el("span", "text-body-secondary ms-2", meta));
      if (STATUS_TEXT[c.status]) summary.appendChild(el("span", "badge text-bg-warning ms-2", STATUS_TEXT[c.status]));
      item.appendChild(summary);
      item.appendChild(el("blockquote", "excerpt", c.excerpt));
      wrap.appendChild(item);
    }
    container.appendChild(wrap);
  }

  function renderActions(message, container) {
    const bar = el("div", "msg-actions mt-2 d-flex flex-wrap align-items-center gap-2");
    if (message.status === "answered") {
      for (const [value, label] of [["up", "Helpful"], ["down", "Not helpful"]]) {
        const button = el("button", "btn btn-sm btn-outline-secondary feedback", label);
        button.type = "button";
        button.setAttribute("aria-pressed", String(message.feedback === value));
        if (message.feedback === value) button.classList.add("active");
        button.addEventListener("click", async () => {
          const next = message.feedback === value ? "" : value;
          try {
            await post(config.feedbackUrl.replace("/0/", `/${message.id}/`), { feedback: next });
            message.feedback = next;
            bar.querySelectorAll(".feedback").forEach((b) => { b.classList.remove("active"); b.setAttribute("aria-pressed", "false"); });
            if (next) { button.classList.add("active"); button.setAttribute("aria-pressed", "true"); }
          } catch (error) { showError(error.message); }
        });
        bar.appendChild(button);
      }
    }
    if (message.id && message.status !== "rejected") {
      const ticket = el("a", "btn btn-sm btn-link", message.status === "answered" ? "Ask a staff member" : "Raise a ticket with staff");
      ticket.href = `${config.ticketUrl}?message=${encodeURIComponent(message.id)}`;
      bar.appendChild(ticket);
    }
    if (message.status === "not_found" && config.webSearchEnabled && message.question) {
      const search = el("button", "btn btn-sm btn-outline-secondary", "Search the web instead");
      search.type = "button";
      search.addEventListener("click", () => runWebSearch(message.question, container, search));
      bar.appendChild(search);
    }
    if (bar.childElementCount) container.appendChild(bar);
  }

  async function runWebSearch(query, container, button) {
    button.disabled = true;
    try {
      const data = await post(config.webSearchUrl, { query });
      const box = el("div", "web-results mt-2");
      box.appendChild(el("div", "small fw-semibold text-warning-emphasis", data.disclaimer));
      if (!data.results.length) box.appendChild(el("div", "small", "No web results found."));
      for (const r of data.results) {
        const row = el("div", "small mt-1");
        const link = el("a", "", r.title || r.url);
        link.href = r.url;
        link.target = "_blank";
        link.rel = "noopener noreferrer nofollow";
        row.appendChild(link);
        row.appendChild(el("div", "text-body-secondary", r.snippet));
        box.appendChild(row);
      }
      container.appendChild(box);
      button.remove();
    } catch (error) {
      showError(error.message);
      button.disabled = false;
    }
  }

  function addMessage(message) {
    emptyState.classList.add("d-none");
    const row = el("div", `msg msg-${message.role}`);
    const bubble = el("div", "bubble");
    if (message.role === "user") {
      bubble.textContent = message.content;
    } else {
      if (message.status === "not_found") bubble.appendChild(el("div", "badge text-bg-warning mb-2", "Not found in the policies"));
      if (message.status === "error") bubble.appendChild(el("div", "badge text-bg-danger mb-2", "Error"));
      renderAnswer(message.content, bubble);
      renderCitations(message.citations, bubble);
      renderActions(message, bubble);
    }
    row.appendChild(bubble);
    log.appendChild(row);
    row.scrollIntoView({ block: "end", behavior: "smooth" });
    return row;
  }

  function showError(text) {
    const row = el("div", "msg msg-assistant");
    row.appendChild(el("div", "bubble border-danger text-danger", text));
    log.appendChild(row);
    row.scrollIntoView({ block: "end" });
  }

  async function ask(question) {
    if (busy) return;
    busy = true;
    send.disabled = true;
    addMessage({ role: "user", content: question });
    const typing = el("div", "msg msg-assistant");
    typing.appendChild(el("div", "bubble text-body-secondary typing", "Searching the policies…"));
    log.appendChild(typing);
    try {
      const data = await post(config.askUrl, { question, session_id: sessionId });
      typing.remove();
      if (!sessionId) {
        sessionId = data.session_id;
        history.replaceState(null, "", config.sessionUrl.replace("/0/", `/${sessionId}/`));
      }
      addMessage({ ...data.message, question });
    } catch (error) {
      typing.remove();
      showError(error.message);
    } finally {
      busy = false;
      send.disabled = false;
      input.focus();
    }
  }

  // Attach each stored answer's preceding question (used by "Search the web").
  let lastQuestion = null;
  for (const message of initial) {
    if (message.role === "user") lastQuestion = message.content;
    addMessage(message.role === "assistant" ? { ...message, question: lastQuestion } : message);
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const question = input.value.trim();
    if (!question) return;
    input.value = "";
    input.style.height = "";
    ask(question);
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      form.requestSubmit();
    }
  });
  input.addEventListener("input", () => {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 200) + "px";
  });
  document.querySelectorAll(".example").forEach((button) =>
    button.addEventListener("click", () => ask(button.textContent.trim())));
})();
