(function () {
  const root = document.querySelector("[data-attempt]");
  if (!root) return;
  const attemptId = root.dataset.attempt;
  const status = root.dataset.status;
  const chat = document.getElementById("chat");
  const form = document.getElementById("chat-form");
  if (!form || !chat) return;

  const input = document.getElementById("chat-input");
  const sendBtn = document.getElementById("chat-send");
  const typing = document.getElementById("typing");
  const retryBox = document.getElementById("retry");
  const retryBtn = document.getElementById("retry-btn");
  let typingMode = "";
  let lastMessageId = null;
  let busy = false;

  function showTyping(text, mode) {
    if (!typing) return;
    typing.hidden = false;
    if (mode !== typingMode) {
      typing.textContent = "";
      typingMode = mode;
    }
    typing.textContent += text;
  }

  function hideTyping() {
    if (!typing) return;
    typing.hidden = true;
    typingMode = "";
    typing.textContent = "";
  }

  async function refreshChat() {
    const response = await fetch(`/attempts/${attemptId}/messages`, { credentials: "same-origin" });
    if (!response.ok) return;
    chat.innerHTML = await response.text();
    chat.scrollTop = chat.scrollHeight;
  }

  async function send(text) {
    const body = new FormData();
    body.append("text", text);
    const response = await fetch(`/attempts/${attemptId}/messages`, {
      method: "POST",
      body,
      credentials: "same-origin",
    });
    if (response.status === 409) {
      showTyping("Предыдущий ответ ещё обрабатывается…", "status");
      return false;
    }
    if (response.status === 403) {
      const data = await response.json().catch(() => ({}));
      showTyping("🚫 " + (data.message || "Доступ временно приостановлен из-за грубости."), "status");
      form.hidden = true;
      return false;
    }
    if (!response.ok) {
      showTyping("Не удалось отправить сообщение. Попробуй ещё раз.", "status");
      return false;
    }
    const data = await response.json();
    lastMessageId = data.message_id;
    await refreshChat();
    showTyping("Отправлено. Думаю…", "status");
    return true;
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (busy) return;
    const text = input.value.trim();
    if (!text) return;
    busy = true;
    input.value = "";
    input.disabled = true;
    sendBtn.disabled = true;
    try {
      await send(text);
    } finally {
      busy = false;
      input.disabled = false;
      sendBtn.disabled = false;
      input.focus();
    }
  });

  if (retryBtn) {
    retryBtn.addEventListener("click", async () => {
      if (!lastMessageId) return;
      retryBox.hidden = true;
      const response = await fetch(`/messages/${lastMessageId}/retry`, {
        method: "POST",
        credentials: "same-origin",
      });
      if (response.ok) showTyping("Повторяю…", "status");
      else showTyping("Повторить не удалось — отправь сообщение ещё раз.", "status");
    });
  }

  if (status === "in_progress" && window.EventSource) {
    const source = new EventSource(`/attempts/${attemptId}/events`);
    source.addEventListener("status", (event) => {
      const data = JSON.parse(event.data);
      showTyping(data.text, "status");
    });
    source.addEventListener("chunk", (event) => {
      const data = JSON.parse(event.data);
      showTyping(data.text, "chunk");
    });
    source.addEventListener("done", async (event) => {
      hideTyping();
      if (retryBox) retryBox.hidden = true;
      const data = event.data ? JSON.parse(event.data) : {};
      if (data.banned) {
        window.location.reload();
        return;
      }
      await refreshChat();
      if (data.status && data.status !== "in_progress") {
        window.location.reload();
      }
    });
    source.addEventListener("app_error", (event) => {
      const data = JSON.parse(event.data);
      showTyping(data.text, "status");
      if (retryBox) retryBox.hidden = !data.can_retry;
    });
  }

  chat.scrollTop = chat.scrollHeight;
})();
