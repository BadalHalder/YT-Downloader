const urlInput = document.getElementById("url");
const fetchBtn = document.getElementById("fetchBtn");
const statusEl = document.getElementById("status");
const videoBox = document.getElementById("videoBox");
const titleEl = document.getElementById("title");
const thumbEl = document.getElementById("thumbnail");
const formatSelect = document.getElementById("formatSelect");
const downloadBtn = document.getElementById("downloadBtn");
const downloadPathInput = document.getElementById("downloadPath");
const browseBtn = document.getElementById("browseBtn");
const progressBox = document.getElementById("progressBox");
const progressFill = document.getElementById("progressFill");
const progressText = document.getElementById("progressText");

let progressTimer = null;

const setStatus = (msg, isError = false) => {
  statusEl.textContent = msg;
  statusEl.style.color = isError ? "#b91c1c" : "#475569";
};

const formatSize = (bytes) => {
  if (!bytes) return "Unknown size";
  const units = ["B", "KB", "MB", "GB"];
  let i = 0;
  let value = bytes;
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024;
    i += 1;
  }
  return `${value.toFixed(1)} ${units[i]}`;
};

const setProgress = (value, message = "") => {
  const safeValue = Math.max(0, Math.min(100, Number(value) || 0));
  progressFill.style.width = `${safeValue}%`;
  progressText.textContent = message ? `${safeValue}% - ${message}` : `${safeValue}%`;
};

const showProgress = () => progressBox.classList.remove("hidden");
const hideProgress = () => progressBox.classList.add("hidden");

const stopProgressPolling = () => {
  if (progressTimer) {
    clearInterval(progressTimer);
    progressTimer = null;
  }
};

fetchBtn.addEventListener("click", async () => {
  const url = urlInput.value.trim();
  if (!url) {
    setStatus("Enter a YouTube URL.", true);
    return;
  }

  setStatus("Loading video formats...");
  videoBox.classList.add("hidden");
  formatSelect.innerHTML = "";

  try {
    const res = await fetch("/api/info", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });

    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Request failed");

    titleEl.textContent = data.title;
    thumbEl.src = data.thumbnail || "";

    data.formats.forEach((f) => {
      const option = document.createElement("option");
      option.value = f.format_id;
      option.textContent = `${f.label} | ${f.kind} | ${formatSize(f.filesize)}`;
      formatSelect.appendChild(option);
    });

    videoBox.classList.remove("hidden");
    setStatus("Formats loaded.");
  } catch (err) {
    setStatus(err.message || "Failed to fetch formats.", true);
  }
});

if (browseBtn) {
  browseBtn.addEventListener("click", async () => {
    setStatus("Opening folder picker...");
    try {
      const res = await fetch("/api/browse-folder", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
      });

      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Failed to choose folder.");

      downloadPathInput.value = data.path || "";
      setStatus("Folder selected.");
    } catch (err) {
      setStatus(err.message || "Failed to choose folder.", true);
    }
  });
}

downloadBtn.addEventListener("click", async () => {
  const url = urlInput.value.trim();
  const format_id = formatSelect.value;
  const download_path = downloadPathInput.value.trim();

  if (!url || !format_id) {
    setStatus("Load formats and select one first.", true);
    return;
  }

  setStatus("Preparing download...");
  stopProgressPolling();
  showProgress();
  setProgress(0, "Starting...");

  try {
    const startRes = await fetch("/api/download/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, format_id, download_path }),
    });
    const startData = await startRes.json();
    if (!startRes.ok) throw new Error(startData.error || "Failed to start download.");

    const jobId = startData.job_id;
    if (!jobId) throw new Error("Missing download job id.");

    progressTimer = setInterval(async () => {
      try {
        const res = await fetch(`/api/download/progress/${jobId}`);
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Failed to read progress.");

        const progress = Number(data.progress || 0);
        const message = data.message || "Downloading...";
        setProgress(progress, message);

        if (data.status === "failed") {
          stopProgressPolling();
          setStatus(data.error || "Download failed.", true);
          setProgress(progress, "Failed");
          return;
        }

        if (data.status === "completed") {
          stopProgressPolling();
          setProgress(100, "Ready");
          setStatus("Download ready. Adding to browser downloads...");

          const a = document.createElement("a");
          a.href = `/api/download/file/${jobId}`;
          a.style.display = "none";
          document.body.appendChild(a);
          a.click();
          a.remove();

          setStatus("Download added to browser.");
        }
      } catch (err) {
        stopProgressPolling();
        setStatus(err.message || "Failed to track download progress.", true);
      }
    }, 700);
  } catch (err) {
    setStatus(err.message || "Failed to download.", true);
    hideProgress();
  }
});
