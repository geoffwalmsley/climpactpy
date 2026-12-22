/*
 * The columns page of Add stations (#396, stations/import.html). htmx sends each change and
 * swaps in the page's body; without JavaScript the page is one form with "Show how it
 * reads". Here:
 *
 * - the line under the page and the button beside it take their new words after each swap
 *   (they are not swapped, so a press while a change is on its way is not lost);
 * - a corrected file is sent as soon as it is chosen;
 * - "All stations" ticks and unticks every station.
 */
(function () {
  "use strict";

  var form = document.getElementById("import-form");
  if (!form) return;

  function each(selector, fn) {
    Array.prototype.forEach.call(form.querySelectorAll(selector), fn);
  }

  function stations() {
    return Array.prototype.slice.call(form.querySelectorAll("[data-import-station]"));
  }

  function update() {
    each("[data-nojs]", function (el) {
      el.hidden = true;
    });
    var body = document.getElementById("import-body");
    var foot = form.querySelector("[data-import-foot]");
    var go = form.querySelector("[data-import-go]");
    if (body && foot && foot.textContent !== body.getAttribute("data-foot")) {
      foot.textContent = body.getAttribute("data-foot");
    }
    if (body && go) {
      go.textContent = body.getAttribute("data-go");
      if (body.getAttribute("data-blocked") === "true") go.setAttribute("aria-disabled", "true");
      else go.removeAttribute("aria-disabled");
    }
    var all = form.querySelector("[data-import-all]");
    if (all) {
      var ticked = stations().filter(function (el) {
        return el.checked;
      }).length;
      all.hidden = false;
      all.checked = ticked === stations().length;
      all.indeterminate = ticked > 0 && !all.checked;
    }
  }

  /* Before htmx hears of the change, which it does on the form itself. */
  form.addEventListener(
    "change",
    function (event) {
      var el = event.target;
      if (el.matches("[data-import-corrected]")) {
        event.stopPropagation();
        var send = form.querySelector("[data-import-send]");
        if (el.files && el.files.length && send) form.requestSubmit(send);
      } else if (el.matches("[data-import-all]")) {
        stations().forEach(function (station) {
          station.checked = el.checked;
        });
      }
    },
    true
  );

  document.addEventListener("htmx:afterSwap", update);
  update();
})();
