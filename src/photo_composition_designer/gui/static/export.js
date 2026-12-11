(function () {
  "use strict";

  var jpg = document.getElementById("export-jpg");
  var pdf = document.getElementById("export-pdf");
  var button = document.getElementById("export-submit");
  var dpiField = document.getElementById("export-dpi");
  var qualityField = document.getElementById("export-quality");
  var form = document.getElementById("export-form");
  var result = document.getElementById("export-result");
  var progressLabel = document.querySelector("[data-export-progress]");
  if (!jpg || !pdf || !button || !form || !result || !progressLabel) {
    return;
  }

  var project = form ? form.dataset.projectId : "";
  var resultUrl = project ? "/projects/" + project + "/export/result" : "";
  var progressTimer = null;
  var progressActive = false;

  function stopProgress() {
    progressActive = false;
    if (progressTimer !== null) {
      window.clearTimeout(progressTimer);
      progressTimer = null;
    }
  }

  function pollProgress() {
    if (!progressActive || !project) return;
    window.fetch(`/projects/${project}/export/progress`, {
      headers: { Accept: "application/json" },
      cache: "no-store",
    })
      .then(function (response) {
        return response.ok ? response.json() : null;
      })
      .then(function (data) {
        if (!progressActive) return;
        if (data && typeof data.percent === "number") {
          progressLabel.textContent = data.percent + "%";
        }
        if (data && data.status === "done") {
          stopProgress();
          refreshResult();
          return;
        }
        if (data && data.status === "error") {
          stopProgress();
          refreshResult();
          return;
        }
        progressTimer = window.setTimeout(pollProgress, 500);
      })
      .catch(function () {
        if (!progressActive) return;
        progressTimer = window.setTimeout(pollProgress, 1000);
      });
  }

  function refreshResult() {
    window.fetch(resultUrl, {
      headers: { Accept: "text/html", "HX-Request": "true" },
      cache: "no-store",
    })
      .then(function (response) {
        if (!response.ok) return;
        return response.text();
      })
      .then(function (html) {
        if (!html) return;
        result.innerHTML = html;
      });
  }

  function startProgress() {
    stopProgress();
    progressLabel.textContent = "0%";
    progressActive = true;
    pollProgress();
  }

  if (form && progressLabel) {
    form.addEventListener("htmx:beforeRequest", startProgress);
    document.addEventListener("htmx:sendError", stopProgress);
  }

  function sync() {
    button.disabled = !(jpg.checked || pdf.checked);
    // JPEG quality only applies to JPG pages; DPI also applies to the PDF,
    // so keep it enabled (and submitted) for PDF-only exports.
    if (qualityField) {
      qualityField.disabled = !jpg.checked;
    }
    if (dpiField) {
      dpiField.disabled = !(jpg.checked || pdf.checked);
    }
  }

  jpg.addEventListener("change", sync);
  pdf.addEventListener("change", sync);
  sync();
})();
