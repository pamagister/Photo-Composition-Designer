/* Fill the page width/height fields from the selected page-size preset and
   fall back to "Custom" when the values are edited manually. */
(function () {
  "use strict";

  var preset = document.querySelector("[data-page-size-preset]");
  var width = document.querySelector("[data-page-width]");
  var height = document.querySelector("[data-page-height]");
  if (!preset || !width || !height) return;

  function applyPreset() {
    var option = preset.options[preset.selectedIndex];
    if (!option || preset.value === "custom") return;
    if (option.dataset.width) width.value = option.dataset.width;
    if (option.dataset.height) height.value = option.dataset.height;
  }

  function markCustom() {
    var option = preset.options[preset.selectedIndex];
    if (!option || preset.value === "custom") return;
    if (width.value === option.dataset.width && height.value === option.dataset.height) return;
    preset.value = "custom";
  }

  preset.addEventListener("change", applyPreset);
  width.addEventListener("input", markCustom);
  height.addEventListener("input", markCustom);
})();
