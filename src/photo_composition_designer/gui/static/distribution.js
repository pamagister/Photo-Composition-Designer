// Context-aware controls for the distribution form.
//
// The form is re-rendered by htmx on every preview, so all handling is
// delegated and re-applied after each swap instead of binding to the elements
// directly.
(function () {
  "use strict";

  function currentForm() {
    return document.querySelector("[data-distribution-form]");
  }

  function update() {
    var form = currentForm();
    if (!form) {
      return;
    }
    var modeSelect = form.querySelector("#distribution-mode");
    var strategySelect = form.querySelector("#distribution-strategy");
    if (!modeSelect || !strategySelect) {
      return;
    }

    var mode = modeSelect.value;

    // Show only the strategies that are valid for the current mode. If the
    // selected strategy is not valid, fall back to the first visible one.
    var firstVisible = null;
    Array.prototype.forEach.call(strategySelect.options, function (option) {
      var modes = (option.dataset.modes || "").split(/\s+/);
      var visible = modes.indexOf(mode) !== -1;
      option.hidden = !visible;
      option.disabled = !visible;
      if (visible && firstVisible === null) {
        firstVisible = option;
      }
    });
    var selected = strategySelect.selectedOptions[0];
    if ((!selected || selected.hidden) && firstVisible) {
      strategySelect.value = firstVisible.value;
    }

    var strategy = strategySelect.value;

    // Toggle fields that only apply to certain modes or strategies.
    Array.prototype.forEach.call(
      form.querySelectorAll("[data-show-for-mode]"),
      function (field) {
        var modes = (field.dataset.showForMode || "").split(/\s+/);
        field.hidden = modes.indexOf(mode) === -1;
      }
    );
    Array.prototype.forEach.call(
      form.querySelectorAll("[data-show-for-strategy]"),
      function (field) {
        var strategies = (field.dataset.showForStrategy || "").split(/\s+/);
        field.hidden = strategies.indexOf(strategy) === -1;
      }
    );
  }

  document.addEventListener("change", function (event) {
    if (
      event.target &&
      (event.target.id === "distribution-mode" ||
        event.target.id === "distribution-strategy")
    ) {
      update();
    }
  });

  document.addEventListener("DOMContentLoaded", update);
  document.addEventListener("htmx:afterSwap", update);
  update();
})();