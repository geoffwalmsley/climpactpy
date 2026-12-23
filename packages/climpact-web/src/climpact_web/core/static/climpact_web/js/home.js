/* The landing page (#475): what is typed in its search is listed as towns and stations, each
 * a link to the map (explore:suggest), and the town the browser's time zone is named after
 * is offered as a place near the visitor, without asking where they are. Without this
 * script the search is still a form: it goes to the station for what was typed.
 */
(function () {
  "use strict";

  var root = document.querySelector("[data-home]");
  if (!root) return;
  var url = root.getAttribute("data-suggest");
  var T = JSON.parse(document.getElementById("home-strings").textContent);
  var form = root.querySelector("[data-search]");
  var input = form.querySelector("input");
  var list = form.querySelector("[data-results]");
  var timer = 0;
  var asked = 0;
  var options = [];
  var active = -1;

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function ask(query) {
    return fetch(url + "?" + query, { credentials: "same-origin" }).then(function (response) {
      if (!response.ok) throw new Error(response.status);
      return response.json();
    });
  }

  function close() {
    list.hidden = true;
    list.textContent = "";
    options = [];
    active = -1;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  }

  function show(groups) {
    list.textContent = "";
    options = [];
    active = -1;
    input.removeAttribute("aria-activedescendant");
    groups.forEach(function (group) {
      if (!group.items.length) return;
      var box = el("div");
      box.setAttribute("role", "group");
      box.setAttribute("aria-label", group.title);
      var title = el("div", "home-results__title", group.title);
      title.setAttribute("aria-hidden", "true"); // the group is named by it already
      box.appendChild(title);
      group.items.forEach(function (item) {
        var link = el("a", "home-result");
        link.href = item.url;
        link.id = "home-option-" + options.length;
        link.tabIndex = -1; // chosen with the arrow keys from the search, or clicked
        link.setAttribute("role", "option");
        link.setAttribute("aria-selected", "false");
        link.appendChild(el("span", "", item.name));
        if (item.years) link.appendChild(el("small", "", item.country + " · " + T.years.replace("%s", item.years)));
        box.appendChild(link);
        options.push(link);
      });
      list.appendChild(box);
    });
    // A list of choices only when there are some: otherwise a line that says so.
    if (options.length) {
      list.setAttribute("role", "listbox");
      list.setAttribute("aria-label", T.results);
    } else {
      list.removeAttribute("role");
      list.removeAttribute("aria-label");
      var none = el("p", "home-results__empty", T.nothing);
      none.setAttribute("role", "status");
      list.appendChild(none);
    }
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
  }

  function search() {
    var text = input.value.trim();
    var mine = ++asked;
    if (text.length < 2) {
      close();
      return;
    }
    ask("q=" + encodeURIComponent(text))
      .then(function (data) {
        if (mine !== asked) return; // more has been typed since
        show([
          { title: T.places, items: data.places },
          { title: T.stations, items: data.stations },
        ]);
      })
      .catch(function () {});
  }

  input.addEventListener("input", function () {
    clearTimeout(timer);
    timer = setTimeout(search, 140);
  });
  input.addEventListener("keydown", function (event) {
    if (event.key === "Escape") {
      asked++;
      close();
      return;
    }
    if (!options.length || list.hidden) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (event.key === "ArrowDown") active = (active + 1) % options.length;
      else active = active <= 0 ? options.length - 1 : active - 1;
      options.forEach(function (option, n) {
        option.setAttribute("aria-selected", String(n === active));
      });
      input.setAttribute("aria-activedescendant", options[active].id);
      options[active].scrollIntoView({ block: "nearest" });
    } else if (event.key === "Enter" && active >= 0) {
      event.preventDefault();
      location.href = options[active].href;
    }
  });
  // A click in the list leaves the search focused, so the list is still there for it.
  list.addEventListener("mousedown", function (event) {
    event.preventDefault();
  });
  form.addEventListener("focusout", function (event) {
    if (!form.contains(event.relatedTarget)) close();
  });
  document.addEventListener("pointerdown", function (event) {
    if (!form.contains(event.target)) close();
  });

  // A place near the visitor: the town of the browser's time zone, such as Australia/Sydney.
  var near = root.querySelector("[data-near]");
  var zone = "";
  try {
    zone = Intl.DateTimeFormat().resolvedOptions().timeZone || "";
  } catch (error) {
    /* an old browser: no place is offered */
  }
  if (near && zone) {
    ask("zone=" + encodeURIComponent(zone))
      .then(function (data) {
        if (!data.near) return;
        near.href = data.near.url;
        near.querySelector("span").textContent = T.near.replace("%s", data.near.name);
        near.hidden = false;
      })
      .catch(function () {});
  }
})();
