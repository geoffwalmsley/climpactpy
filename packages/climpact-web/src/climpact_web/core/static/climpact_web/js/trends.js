/*
 * Trends across stations (#238, stations/_trends.html).
 *
 * Each column's code is a link that selects it (?index=); here a click shows its interval
 * plot and its marks on the map (#412) in place, marks the column and keeps the address,
 * and the season's link (#408).
 * Delegated from the document: the overview swaps the section in with its progress.
 */
(function () {
  "use strict";

  document.addEventListener("click", function (event) {
    var link = event.target.closest("[data-trend-pick]");
    if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    var section = link.closest("[data-trends]");
    if (!section) return;
    var code = link.getAttribute("data-trend-pick");
    var found = false;
    section.querySelectorAll("[data-trend-plot]").forEach(function (plot) {
      var on = plot.getAttribute("data-trend-plot") === code;
      plot.hidden = !on;
      found = found || on;
    });
    if (!found) return; // no plot in the page: follow the link
    section.querySelectorAll("[data-trend-map]").forEach(function (part) {
      part.toggleAttribute("hidden", part.getAttribute("data-trend-map") !== code);
    });
    event.preventDefault();
    section.querySelectorAll("[data-trend-col]").forEach(function (column) {
      var on = column.getAttribute("data-trend-col") === code;
      column.toggleAttribute("data-selected", on);
      var pick = column.querySelector("[data-trend-pick]");
      if (on) pick.setAttribute("aria-current", "true");
      else pick.removeAttribute("aria-current");
    });
    var chosen = section.querySelector('input[name="index"]');
    if (chosen) chosen.value = code;
    section.querySelectorAll("[data-period]").forEach(function (period) {
      var url = new URL(period.href);
      url.searchParams.set("index", code);
      period.href = url;
    });
    history.replaceState(null, "", link.href);
  });
})();
