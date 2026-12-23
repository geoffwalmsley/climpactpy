/*
 * Copy a text (#239, #414: "Copy methods text" on Files).
 *
 * The text is on the page ([data-copy-text], a paragraph each); the button
 * ([data-copy-button], hidden without JavaScript) copies the paragraphs with an empty line
 * between them and says so (#announcer). If the clipboard refuses, the button goes and the
 * text is there to select. The index page's "Copy citation" is js/index-page.js.
 */
(function () {
  "use strict";

  var doc = document;
  doc.querySelectorAll("[data-copy]").forEach(function (box) {
    var button = box.querySelector("[data-copy-button]");
    var text = Array.prototype.map
      .call(box.querySelectorAll("[data-copy-text]"), function (part) {
        return part.textContent.trim();
      })
      .join("\n\n");
    if (!navigator.clipboard || !button) return;
    button.hidden = false;
    button.addEventListener("click", function () {
      navigator.clipboard.writeText(text).then(
        function () {
          var said = button.getAttribute("data-copied");
          var region = doc.getElementById("announcer");
          if (region) region.textContent = said;
          var label = button.textContent;
          button.textContent = said;
          setTimeout(function () { button.textContent = label; }, 2000);
        },
        function () {
          button.hidden = true;
        }
      );
    });
  });
})();
