/* The Indices (#78, #200, #236, #263): one table of every index, filtered as you type
   (the rail's search, theme and "Significant only") and sorted by a column (at first by
   the size of the trend, the table's data-default-sort, which no column has), and the selected
   index in the detail pane beside it. Without JavaScript the rail is a form sent to the
   page, each column header a link to the page sorted by it and each row's code a link to
   ?show=; here the headers become buttons, the rows are filtered and sorted in place as
   the server would, aria-sort moves to the sorted column, the live line says how many
   rows show and how they are sorted, and a row's code shows its detail in place and
   announces it (on a narrow screen focus moves to it, and "Back to the list" returns it). */
(function () {
  "use strict";

  function init() {
    var form = document.querySelector("[data-results-filter]");
    var table = document.querySelector("[data-results-table]");
    if (!form || !table) return;
    var body = table.tBodies[0];
    var rows = Array.prototype.slice.call(body.rows);
    var headers = Array.prototype.slice.call(table.querySelectorAll("th[data-sort-key]"));
    var count = document.querySelector("[data-results-count]");
    var empty = document.querySelector("[data-results-empty]");
    var submit = form.querySelector("[data-results-submit]");
    if (submit) submit.hidden = true;
    var initial = table.getAttribute("data-default-sort") || "";
    var sort = {
      key: table.getAttribute("data-sort") || initial,
      dir: table.getAttribute("data-dir") || "descending"
    };
    // The no-JavaScript sort is kept by hidden fields; from here on it is in `sort`.
    Array.prototype.slice.call(form.querySelectorAll("input[type=hidden]")).forEach(
      function (input) { input.remove(); }
    );
    // Annual or the season's values (#408): two links, which keep the filters.
    var periods = document.querySelectorAll("[data-period]");
    var shown = rows.filter(function (row) { return !row.hidden; }).length;

    function label(th) {
      return th.getAttribute("data-sort-name") || th.querySelector(".sort").textContent.trim();
    }

    function say() {
      if (!count) return;
      var text = count.getAttribute("data-template")
        .replace("%(shown)s", shown).replace("%(total)s", rows.length);
      var th = headers.filter(function (h) { return h.getAttribute("data-sort-key") === sort.key; })[0];
      if (th) {
        text += " " + table.getAttribute("data-" + sort.dir).replace("%(column)s", label(th));
      } else if (sort.key && sort.key === initial) {
        text += " " + table.getAttribute("data-size");
      }
      count.textContent = text;
    }

    function remember() {
      var data = new FormData(form);
      var params = new URLSearchParams();
      if (String(data.get("q") || "").trim()) params.set("q", data.get("q"));
      if (data.get("theme")) params.set("theme", data.get("theme"));
      if (data.get("significant") === "1") params.set("significant", "1");
      if (sort.key && sort.key !== initial) {
        params.set("sort", sort.key);
        params.set("dir", sort.dir);
      }
      if (selected) params.set("show", selected);
      var query = params.toString();
      history.replaceState(null, "", location.pathname + (query ? "?" + query : ""));
      periods.forEach(function (link) {
        if (link.getAttribute("data-period")) params.set("period", "season");
        else params.delete("period");
        link.href = location.pathname + "?" + params;
        if (link.hasAttribute("aria-current")) history.replaceState(null, "", link.href);
      });
    }

    function filter() {
      var data = new FormData(form);
      var words = String(data.get("q") || "").toLowerCase().split(/\s+/).filter(Boolean);
      var theme = String(data.get("theme") || "");
      var significant = data.get("significant") === "1";
      shown = 0;
      rows.forEach(function (row) {
        var text = row.getAttribute("data-search") || "";
        var hide = (theme && row.getAttribute("data-chip") !== theme) ||
          (significant && !row.hasAttribute("data-significant")) ||
          words.some(function (w) { return text.indexOf(w) === -1; });
        row.hidden = hide;
        if (!hide) shown += 1;
      });
      if (empty) empty.hidden = shown > 0;
      say();
      remember();
    }

    // As stations.views_indices.sort_cards: ties keep the catalogue's order (names tie by
    // code), and rows without a trend stay last when sorting by the trend or its size.
    function value(row, key) {
      if (key === "name" || key === "code") return row.getAttribute("data-" + key);
      if (key === "trend") return row.getAttribute("data-trend");
      return Number(row.getAttribute("data-rank"));
    }

    function order() {
      var sign = sort.dir === "descending" ? -1 : 1;
      rows.sort(function (a, b) {
        var by = 0;
        if (sort.key === "name" || sort.key === "code") {
          // Lower case, by code point, as the server's casefold sort.
          var p = value(a, sort.key).toLowerCase(), q = value(b, sort.key).toLowerCase();
          if (p === q && sort.key === "name") {
            // Short names repeat (#218): by code within a name, as the server.
            p = value(a, "code").toLowerCase();
            q = value(b, "code").toLowerCase();
          }
          by = sign * (p < q ? -1 : p > q ? 1 : 0);
        } else if (sort.key === "trend" || sort.key === "size") {
          var x = value(a, "trend"), y = value(b, "trend");
          if (x === "" || y === "") by = (x === "") - (y === "");
          else if (sort.key === "size") by = sign * (Math.abs(Number(x)) - Math.abs(Number(y)));
          else by = sign * (Number(x) - Number(y));
        } else if (sort.key) {
          by = sign * (value(a, sort.key) - value(b, sort.key));
        }
        return by || Number(a.getAttribute("data-order")) - Number(b.getAttribute("data-order"));
      });
      rows.forEach(function (row) { body.appendChild(row); });
      headers.forEach(function (th) {
        if (th.getAttribute("data-sort-key") === sort.key) th.setAttribute("aria-sort", sort.dir);
        else th.removeAttribute("aria-sort");
      });
      say();
      remember();
    }

    headers.forEach(function (th) {
      var link = th.querySelector("a.sort");
      if (!link) return;
      var button = document.createElement("button");
      button.type = "button";
      button.className = "sort";
      button.innerHTML = link.innerHTML;
      link.replaceWith(button);
      button.addEventListener("click", function () {
        var key = th.getAttribute("data-sort-key");
        var dir = th.getAttribute("data-sort-first");
        if (sort.key === key) dir = sort.dir === "ascending" ? "descending" : "ascending";
        sort = { key: key, dir: dir };
        order();
      });
    });

    // The detail pane (#236): a row's code shows its index beside the table.
    var said = document.querySelector("[data-index-said]");
    var current = body.querySelector("[data-index-item][aria-current]");
    var selected = current ? current.getAttribute("data-index-item") : "";
    var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    function detailOf(key) {
      return document.querySelector('[data-index-detail="' + CSS.escape(key) + '"]');
    }

    function show(key, focus) {
      var panel = detailOf(key);
      if (!panel) return;
      selected = key;
      Array.prototype.forEach.call(document.querySelectorAll("[data-index-detail]"), function (el) {
        el.hidden = el !== panel;
      });
      Array.prototype.forEach.call(body.querySelectorAll("[data-index-item]"), function (a) {
        var on = a.getAttribute("data-index-item") === key;
        a.closest("tr").classList.toggle("is-selected", on);
        if (on) a.setAttribute("aria-current", "true");
        else a.removeAttribute("aria-current");
      });
      remember();
      var title = panel.querySelector(".index-detail__title");
      if (said) {
        said.textContent = "";
        window.setTimeout(function () {
          said.textContent = title.textContent.trim();
        }, 50);
      }
      if (!focus) return;
      var list = document.querySelector(".indices__main");
      var aside = panel.parentNode;
      if (list.getBoundingClientRect().bottom <= aside.getBoundingClientRect().top + 1) {
        title.focus({ preventScroll: true });
        title.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
      }
    }

    body.addEventListener("click", function (event) {
      var link = event.target.closest("[data-index-item]");
      if (!link || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      show(link.getAttribute("data-index-item"), true);
    });

    document.addEventListener("click", function (event) {
      var back = event.target.closest("[data-index-back]");
      if (!back) return;
      var link = body.querySelector('[data-index-item="' + CSS.escape(back.getAttribute("data-index-back")) + '"]');
      if (!link) return;
      event.preventDefault();
      link.focus({ preventScroll: true });
      link.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "center" });
    });

    form.addEventListener("input", filter);
    form.addEventListener("change", filter);
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      filter();
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
