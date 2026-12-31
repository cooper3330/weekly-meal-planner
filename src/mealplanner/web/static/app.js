/* The /plan page's one script (ADR 0005: progressive enhancement; ADR 0032 Decision 2).
   While a slate is being found or a card is being replaced, it holds the space with
   placeholders of the final size. It only adds classes and nodes: it never removes or moves the
   form that is submitting, and never cancels the submit, so the page works the same with
   JavaScript off. No library, no build step. */
(function () {
  "use strict";

  var LOADING_ID = "loading-placeholders";

  function placeholderCard() {
    var template = document.getElementById("card-placeholder");
    if (!template || !template.content) {
      return null;
    }
    var card = template.content.querySelector(".is-placeholder");
    return card ? card.cloneNode(true) : null;
  }

  function countOf(form, name) {
    var input = form.elements[name];
    if (!input) {
      return 0;
    }
    var n = parseInt(input.value, 10);
    var max = parseInt(input.getAttribute("max"), 10);
    if (isNaN(n) || n < 1) {
      return 0;
    }
    return isNaN(max) ? n : Math.min(n, max);
  }

  function section(title, count, container) {
    var heading = document.createElement("h2");
    heading.textContent = title;
    container.appendChild(heading);
    for (var i = 0; i < count; i += 1) {
      var card = placeholderCard();
      if (card) {
        container.appendChild(card);
      }
    }
  }

  function showGenerating(form) {
    if (document.getElementById(LOADING_ID)) {
      return;
    }
    var container = document.createElement("div");
    container.id = LOADING_ID;
    container.setAttribute("aria-busy", "true");
    section("Lunches", countOf(form, "lunch_count"), container);
    section("Dinners", countOf(form, "dinner_count"), container);
    form.parentNode.insertBefore(container, form.nextSibling);
  }

  function showReplacing(form) {
    var card = form.closest(".option");
    if (card) {
      card.classList.add("is-loading");
      card.setAttribute("aria-busy", "true");
    }
  }

  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (!form || !form.getAttribute) {
      return;
    }
    var action = form.getAttribute("action") || "";
    if (action === "/plan/generate") {
      showGenerating(form);
    } else if (/\/reroll$/.test(action)) {
      showReplacing(form);
    }
  });

  /* Back from the next page restores this page from the cache: clear any loading state. */
  window.addEventListener("pageshow", function (event) {
    if (!event.persisted) {
      return;
    }
    var container = document.getElementById(LOADING_ID);
    if (container) {
      container.remove();
    }
    var busy = document.querySelectorAll(".is-loading, [aria-busy]");
    for (var i = 0; i < busy.length; i += 1) {
      busy[i].classList.remove("is-loading");
      busy[i].removeAttribute("aria-busy");
    }
  });
})();
