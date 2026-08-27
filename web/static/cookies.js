(() => {
  const addButton = document.querySelector("#add-cookie");
  const rows = document.querySelector("#additional-cookie-rows");
  const template = document.querySelector("#additional-cookie-template");
  if (!addButton || !rows || !template) return;

  addButton.addEventListener("click", () => {
    const fragment = template.content.cloneNode(true);
    fragment.querySelector(".remove-cookie").addEventListener("click", (event) => {
      event.currentTarget.closest(".additional-cookie-row").remove();
    });
    rows.appendChild(fragment);
  });
})();

(() => {
  const section = document.querySelector("#collection-progress");
  if (!section) return;

  const setText = (selector, value) => {
    const element = document.querySelector(selector);
    if (element) element.textContent = value;
  };

  const poll = async () => {
    try {
      const response = await fetch(section.dataset.progressUrl, {
        headers: { "Accept": "application/json" },
        cache: "no-store",
      });
      if (!response.ok) return;
      const progress = await response.json();
      if (!progress.available) return;
      setText("#progress-state", `${progress.phase} · ${progress.run_state}`);
      setText("#progress-run-id", progress.run_id);
      setText("#progress-completed", `${progress.completed} / ${progress.planned}`);
      setText("#progress-downloaded", progress.downloaded_valid);
      setText("#progress-exists", progress.exists_valid);
      setText("#progress-failed", progress.failed);
      setText("#progress-blocked", progress.blocked);
      setText("#progress-pending", progress.pending);
      setText("#progress-bytes", progress.bytes_downloaded);
      setText("#progress-current", progress.current_item || "Waiting");
      setText("#progress-started", progress.started_at);
      setText("#progress-updated", progress.updated_at);
    } catch (_error) {
      // The next poll retries; no sensitive request data is rendered or logged.
    }
  };

  window.setInterval(poll, 2000);
})();
