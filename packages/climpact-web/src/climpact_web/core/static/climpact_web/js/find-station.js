/*
 * Find a station (#399, stations/find.html). Without JavaScript the page is one form whose
 * buttons do everything. Here:
 *
 * - a click on the map searches near that point, and one on a station's dot opens it;
 * - the line at the foot, the button beside it and the dots follow what is ticked;
 * - "Choose this station" ticks its row in the list without loading the page again.
 */
(function () {
  "use strict";

  var form = document.getElementById("find-form");
  if (!form) return;

  var search = form.querySelector("[data-find-search]");
  var line = form.querySelector("[data-find-line]");
  var button = form.querySelector("[data-find-get]");
  var most = Number(form.getAttribute("data-most"));

  function each(selector, fn) {
    Array.prototype.forEach.call(form.querySelectorAll(selector), fn);
  }

  function box(id) {
    return Array.prototype.filter.call(form.querySelectorAll('[name="choose"]'), function (el) {
      return el.value === id;
    })[0];
  }

  /* ---- What is ticked ---- */
  function update() {
    var names = [];
    var on = {};
    each('[name="choose"]:checked', function (el) {
      names.push(el.getAttribute("data-name"));
      on[el.value] = true;
    });
    var n = names.length;
    var kind = n === 0 ? "none" : n === 1 ? "one" : n <= most ? "many" : "over";

    function put(el) {
      if (!el) return;
      var text = el.getAttribute("data-" + kind).replace("{n}", String(n));
      text = text.split("{names}").join(names.join(", "));
      if (el.textContent !== text) el.textContent = text;
    }

    put(line);
    put(button);
    if (button) {
      if (kind === "none" || kind === "over") button.setAttribute("aria-disabled", "true");
      else button.removeAttribute("aria-disabled");
    }
    each("[data-open]", function (pin) {
      pin.classList.toggle("is-chosen", Boolean(on[pin.getAttribute("data-open")]));
    });
    each("[data-find-toggle]", function (el) {
      if (box(el.value)) el.textContent = el.getAttribute(on[el.value] ? "data-on" : "data-off");
    });
  }

  form.addEventListener("change", function (event) {
    if (event.target.name === "choose") update();
  });

  form.addEventListener("click", function (event) {
    var toggle = event.target.closest("[data-find-toggle]");
    if (toggle && box(toggle.value)) {
      event.preventDefault();
      box(toggle.value).checked = !box(toggle.value).checked;
      update();
      return;
    }
    if (button && event.target === button && button.getAttribute("aria-disabled") === "true") {
      event.preventDefault();
      return;
    }
    var map = event.target.closest("[data-find-map]");
    if (map) onMap(map, event);
  });

  /* ---- The map ---- */
  function onMap(map, event) {
    var id = event.target.getAttribute("data-open");
    if (id) {
      each('button[name="open"]', function (el) {
        if (id && el.value === id) {
          id = null;
          form.requestSubmit(el);
        }
      });
      return;
    }
    var point = map.createSVGPoint();
    point.x = event.clientX;
    point.y = event.clientY;
    point = point.matrixTransform(map.getScreenCTM().inverse());

    function degrees(start, per, units) {
      return Number(map.getAttribute(start)) + Number(map.getAttribute(per)) * units;
    }

    var lat = degrees("data-north", "data-per-y", 0) - Number(map.getAttribute("data-per-y")) * point.y;
    var lon = degrees("data-west", "data-per-x", point.x);
    lon = ((((lon + 180) % 360) + 360) % 360) - 180;
    lat = Math.max(-90, Math.min(90, lat));
    form.elements.q.value = (lat.toFixed(2) + ", " + lon.toFixed(2)).replace(/-/g, "\u2212");
    form.requestSubmit(search);
  }

  each("[data-find-click]", function (el) {
    el.hidden = false;
  });
  each("[data-find-map]", function (el) {
    el.classList.add("is-live");
  });

  document.addEventListener("htmx:afterSwap", update);
  update();
})();
