(() => {
  const messagesEl = document.getElementById("messages");
  const chatForm = document.getElementById("chatForm");
  const messageInput = document.getElementById("messageInput");
  const sendBtn = document.getElementById("sendBtn");
  const micBtn = document.getElementById("micBtn");
  const voiceDemoBtn = document.getElementById("voiceDemoBtn");
  const voiceStatus = document.getElementById("voiceStatus");
  const voiceStatusText = document.getElementById("voiceStatusText");
  const speechSupportHint = document.getElementById("speechSupportHint");
  const employeeSelect = document.getElementById("employeeSelect");
  const ttsToggle = document.getElementById("ttsToggle");
  const ttsLabel = document.getElementById("ttsLabel");
  const newSessionBtn = document.getElementById("newSessionBtn");
  const traceEmpty = document.getElementById("traceEmpty");
  const traceDetails = document.getElementById("traceDetails");
  const ticketsList = document.getElementById("ticketsList");
  const ticketCount = document.getElementById("ticketCount");
  const refreshTicketsBtn = document.getElementById("refreshTicketsBtn");

  let sessionId = `session-${Date.now()}`;
  let ttsEnabled = true;
  let isRecording = false;
  let recognition = null;

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderMarkdown(text) {
    let html = escapeHtml(text);
    html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
    html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    html = html.replace(/\*([^*]+)\*/g, "<em>$1</em>");
    const lines = html.split("\n");
    let out = [];
    let inList = false;
    for (const line of lines) {
      if (line.startsWith("- ")) {
        if (!inList) {
          out.push("<ul>");
          inList = true;
        }
        out.push(`<li>${line.slice(2)}</li>`);
      } else {
        if (inList) {
          out.push("</ul>");
          inList = false;
        }
        if (line.startsWith("&gt; ")) {
          out.push(`<blockquote>${line.slice(5)}</blockquote>`);
        } else if (line.trim() === "") {
          continue;
        } else {
          out.push(`<p>${line}</p>`);
        }
      }
    }
    if (inList) out.push("</ul>");
    return out.join("");
  }

  function domainPillClass(domain) {
    const d = (domain || "").toUpperCase();
    if (d === "HR") return "pill-hr";
    if (d === "IT") return "pill-it";
    if (d === "SECURITY") return "pill-security";
    return "pill-general";
  }

  function priorityPillClass(priority) {
    const p = (priority || "").toLowerCase();
    if (p === "urgent") return "pill-urgent";
    if (p === "high") return "pill-high";
    if (p === "low") return "pill-low";
    return "pill-medium";
  }

  function speak(text) {
    if (!ttsEnabled || !("speechSynthesis" in window) || !text) return;
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.rate = 1.02;
    utter.pitch = 1.0;
    utter.onstart = () => {
      voiceStatus.hidden = false;
      voiceStatusText.textContent = "Speaking agent reply…";
    };
    utter.onend = () => {
      if (!isRecording) voiceStatus.hidden = true;
    };
    utter.onerror = () => {
      if (!isRecording) voiceStatus.hidden = true;
    };
    window.speechSynthesis.speak(utter);
  }

  function appendMessage(role, content, opts = {}) {
    const el = document.createElement("div");
    el.className = `msg ${role}`;
    const metaParts = [`<span>${role === "user" ? "You" : "Helpdesk Agent"}</span>`];
    if (opts.channel === "voice") {
      metaParts.push('<span class="pill pill-voice">Voice</span>');
    }
    if (role === "assistant" && opts.domain) {
      metaParts.push(`<span class="pill ${domainPillClass(opts.domain)}">${escapeHtml(opts.domain)}</span>`);
    }
    if (role === "assistant" && typeof opts.confidence === "number") {
      metaParts.push(`<span>${Math.round(opts.confidence * 100)}% conf.</span>`);
    }

    let bodyHtml = `<div class="msg-body">${renderMarkdown(content)}</div>`;
    let actionsHtml = "";
    if (role === "assistant" && opts.voice_summary) {
      actionsHtml = `
        <div class="msg-actions">
          <button type="button" class="mini-btn play-voice-btn">Play voice reply</button>
          ${opts.ticket ? `<span class="pill pill-voice">Ticket ${escapeHtml(opts.ticket.id)}</span>` : ""}
        </div>
      `;
    }

    el.innerHTML = `<div class="msg-meta">${metaParts.join("")}</div>${bodyHtml}${actionsHtml}`;
    if (role === "assistant" && opts.voice_summary) {
      el.querySelector(".play-voice-btn").addEventListener("click", () => {
        const prev = ttsEnabled;
        ttsEnabled = true;
        speak(opts.voice_summary);
        ttsEnabled = prev;
      });
    }
    messagesEl.appendChild(el);
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function renderTrace(data) {
    traceEmpty.hidden = true;
    traceDetails.hidden = false;
    const pct = Math.round((data.confidence || 0) * 100);
    const citationsHtml = (data.citations || []).length
      ? data.citations
          .map((c) => `<li><strong>${escapeHtml(c.citation)}</strong> — ${escapeHtml(c.title)}</li>`)
          .join("")
      : "<span class='muted'>None</span>";

    const toolsHtml = (data.tool_calls || []).length
      ? data.tool_calls
          .map(
            (tc) => `
          <div class="trace-card">
            <h3>Tool · ${escapeHtml(tc.tool)} (${tc.latency_ms} ms)</h3>
            <div class="muted" style="font-size:11px;">Args</div>
            <pre class="json-box">${escapeHtml(JSON.stringify(tc.args, null, 2))}</pre>
            <div class="muted" style="font-size:11px;margin-top:6px;">Result</div>
            <pre class="json-box">${escapeHtml(JSON.stringify(tc.result, null, 2))}</pre>
          </div>
        `
          )
          .join("")
      : "<div class='trace-card'><h3>Tools</h3><span class='muted'>No tools called.</span></div>";

    traceDetails.innerHTML = `
      <div class="trace-card">
        <h3>Routing Summary</h3>
        <div class="kv-grid">
          <span class="k">Intent</span><span class="v">${escapeHtml(data.intent)}</span>
          <span class="k">Domain</span><span class="v">${escapeHtml(data.domain)}</span>
          <span class="k">Channel</span><span class="v">${escapeHtml(data.channel)}</span>
          <span class="k">Confidence</span><span class="v">${pct}%</span>
          <span class="k">Escalated</span><span class="v">${data.escalated ? "YES" : "NO"}</span>
          <span class="k">PII Redacted</span><span class="v">${data.pii_redacted ? "YES" : "NO"}</span>
        </div>
        <div class="conf-bar"><div class="conf-fill" style="width:${pct}%"></div></div>
      </div>
      <div class="trace-card">
        <h3>Policy Citations</h3>
        <ul style="margin:0;padding-left:16px;font-size:12px;">${citationsHtml}</ul>
      </div>
      ${toolsHtml}
    `;
  }

  async function loadTickets() {
    const res = await fetch("/api/tickets");
    const data = await res.json();
    const list = data.tickets || [];
    ticketCount.textContent = list.length;
    if (!list.length) {
      ticketsList.innerHTML = '<div class="empty-state">No tickets yet.</div>';
      return;
    }
    ticketsList.innerHTML = list
      .map(
        (t) => `
      <div class="ticket-card">
        <div class="ticket-top">
          <span class="ticket-id">${escapeHtml(t.id)}</span>
          <div>
            <span class="pill ${domainPillClass(t.domain)}">${escapeHtml(t.domain)}</span>
            <span class="pill ${priorityPillClass(t.priority)}">${escapeHtml(t.priority)}</span>
          </div>
        </div>
        <div class="ticket-summary">${escapeHtml(t.summary)}</div>
        <div class="ticket-meta">
          <span>Status: <strong>${escapeHtml(t.status)}</strong> · SLA ${t.sla_hours}h</span>
          ${
            t.status !== "Escalated" && t.status !== "Resolved"
              ? `<button type="button" class="mini-btn esc-btn" data-id="${escapeHtml(t.id)}">Escalate</button>`
              : ""
          }
        </div>
      </div>
    `
      )
      .join("");

    ticketsList.querySelectorAll(".esc-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = btn.dataset.id;
        await fetch(`/api/tickets/${encodeURIComponent(id)}/escalate`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ reason: "Escalated manually from helpdesk console" }),
        });
        loadTickets();
      });
    });
  }

  async function sendMessage(text, channel = "text") {
    const trimmed = text.trim();
    if (!trimmed) return;
    appendMessage("user", trimmed, { channel });
    messageInput.value = "";
    sendBtn.disabled = true;

    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: trimmed,
          session_id: sessionId,
          employee_id: employeeSelect.value,
          channel,
        }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      appendMessage("assistant", data.reply, data);
      renderTrace(data);
      if (data.ticket || data.intent === "escalate_to_human" || data.intent === "low_confidence_escalation") {
        loadTickets();
      }
      if (channel === "voice" || ttsEnabled) {
        if (channel === "voice") speak(data.voice_summary);
      }
    } catch (err) {
      appendMessage("assistant", `Sorry, I hit an error contacting the backend: ${err.message}`, {
        domain: "SECURITY",
      });
    } finally {
      sendBtn.disabled = false;
      messageInput.focus();
    }
  }

  function setupSpeechRecognition() {
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      micBtn.title = "SpeechRecognition not supported in this browser; use Chrome/Edge or Voice Demo.";
      speechSupportHint.textContent =
        "This browser does not expose SpeechRecognition — use Chrome/Edge for live mic input, or click Voice Demo.";
      return;
    }

    recognition = new SpeechRec();
    recognition.lang = "en-US";
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;

    let finalTranscript = "";

    recognition.onstart = () => {
      isRecording = true;
      finalTranscript = "";
      micBtn.classList.add("recording");
      voiceStatus.hidden = false;
      voiceStatusText.textContent = "Listening… speak your HR or IT question";
    };

    recognition.onresult = (event) => {
      let interim = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const transcript = event.results[i][0].transcript;
        if (event.results[i].isFinal) {
          finalTranscript += transcript;
        } else {
          interim += transcript;
        }
      }
      messageInput.value = (finalTranscript + interim).trim();
      voiceStatusText.textContent = `Heard: "${messageInput.value}"`;
    };

    recognition.onerror = (event) => {
      isRecording = false;
      micBtn.classList.remove("recording");
      voiceStatus.hidden = true;
      speechSupportHint.textContent = `Voice input error: ${event.error}. You can still type or use Voice Demo.`;
    };

    recognition.onend = () => {
      isRecording = false;
      micBtn.classList.remove("recording");
      const toSend = (finalTranscript || messageInput.value).trim();
      if (toSend) {
        voiceStatusText.textContent = "Processing voice request…";
        sendMessage(toSend, "voice");
      } else {
        voiceStatus.hidden = true;
      }
    };
  }

  micBtn.addEventListener("click", () => {
    if (!recognition) {
      voiceStatus.hidden = false;
      voiceStatusText.textContent = "Live mic needs Chrome/Edge. Running Voice Demo instead…";
      setTimeout(() => {
        sendMessage("My VPN keeps timing out when I try to connect", "voice");
      }, 600);
      return;
    }
    if (isRecording) {
      recognition.stop();
    } else {
      window.speechSynthesis && window.speechSynthesis.cancel();
      recognition.start();
    }
  });

  voiceDemoBtn.addEventListener("click", () => {
    const sampleQueries = [
      "How many PTO and sick days do I have remaining?",
      "My VPN keeps timing out when connecting from home",
      "I got a new phone and need an MFA reset",
    ];
    const query = sampleQueries[Math.floor(Math.random() * sampleQueries.length)];
    sendMessage(query, "voice");
  });

  chatForm.addEventListener("submit", (e) => {
    e.preventDefault();
    sendMessage(messageInput.value, "text");
  });

  document.querySelectorAll(".chip").forEach((chip) => {
    chip.addEventListener("click", () => sendMessage(chip.dataset.prompt, "text"));
  });

  ttsToggle.addEventListener("click", () => {
    ttsEnabled = !ttsEnabled;
    ttsToggle.classList.toggle("active", ttsEnabled);
    ttsLabel.textContent = `Voice Reply: ${ttsEnabled ? "ON" : "OFF"}`;
    if (!ttsEnabled && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
  });

  newSessionBtn.addEventListener("click", () => {
    sessionId = `session-${Date.now()}`;
    messagesEl.innerHTML = "";
    traceDetails.hidden = true;
    traceEmpty.hidden = false;
    greet();
  });

  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      const target = tab.dataset.tab;
      document.getElementById("tab-trace").hidden = target !== "trace";
      document.getElementById("tab-tickets").hidden = target !== "tickets";
      if (target === "tickets") loadTickets();
    });
  });

  refreshTicketsBtn.addEventListener("click", loadTickets);

  function greet() {
    appendMessage(
      "assistant",
      "Hi! I'm your **HR & IT Helpdesk Agent**. Ask me about **PTO, payroll, expenses, benefits, WFH, VPN, passwords, MFA, laptops, Wi-Fi, or software licenses**.\n\nI can also check your leave balance, inspect your laptop warranty, create/escalate **SQLite tickets**, and talk back via the **Voice** button.",
      {
        domain: "GENERAL",
        voice_summary: "Hi! I am your HR and IT Helpdesk Agent. Tap the mic or type a question.",
      }
    );
  }

  setupSpeechRecognition();
  greet();
  loadTickets();
})();
