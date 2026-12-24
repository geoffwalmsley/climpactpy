/*
 * Copy a table (#415: the trend table, stations/workspace_table.html).
 *
 * The button names the block to copy ([data-copy-table]: its caption, table and notes). It
 * goes to the clipboard as HTML without classes, which Word and spreadsheets paste as a
 * table in their own fonts, and as text with tabs. Without JavaScript or a clipboard the
 * button stays hidden: the files beside it are the same table.
 */
(function () {
  "use strict";

  var button = document.querySelector("[data-copy-table]");
  if (!button || !window.ClipboardItem || !navigator.clipboard) return;
  var block = document.getElementById(button.getAttribute("data-copy-table"));

  function html() {
    var copy = block.cloneNode(true);
    copy.querySelectorAll("*").forEach(function (node) {
      Array.from(node.attributes).forEach(function (a) { node.removeAttribute(a.name); });
    });
    // Rules above and below, as in a paper.
    copy.querySelector("table").setAttribute("frame", "hsides");
    copy.querySelector("table").setAttribute("rules", "groups");
    return copy.innerHTML;
  }

  function text() {
    var lines = Array.from(block.querySelectorAll("tr")).map(function (row) {
      return Array.from(row.cells).map(function (cell) {
        return cell.innerText.replace(/\s*\n\s*/g, " ").trim();
      }).join("\t");
    });
    var around = block.querySelectorAll("p");
    return [around[0].innerText].concat(lines, around[1].innerText).join("\n");
  }

  function say(words) {
    var region = document.getElementById("announcer");
    if (region) region.textContent = words;
    var label = button.getAttribute("data-label");
    button.textContent = words;
    setTimeout(function () { button.textContent = label; }, 3000);
  }

  button.setAttribute("data-label", button.textContent);
  button.hidden = false;
  button.addEventListener("click", function () {
    var item = new ClipboardItem({
      "text/html": new Blob([html()], { type: "text/html" }),
      "text/plain": new Blob([text()], { type: "text/plain" }),
    });
    navigator.clipboard.write([item]).then(
      function () { say(button.getAttribute("data-copied")); },
      function () { say(button.getAttribute("data-failed")); }
    );
  });
})();
