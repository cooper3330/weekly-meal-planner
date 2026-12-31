/* The /grocery page's one script (ADR 0005: progressive enhancement; ADR 0032 Decision 7,
   amended by ADR 0035 Decisions 10 and 12). A tap on an item flips its row at once and saves in
   the background, so the page does not reload, scroll or move. Without this script, or if it
   fails, the row's form posts the plain way and the server answers with a redirect.
   No library, no build step.

   One queue per item: at most one request in flight, a tap during a save only records the
   latest target, and items never wait for or cancel each other. Only a 204 counts as saved. */
(function () {
  "use strict";

  if (!window.fetch) {
    return;
  }

  var RETRY_DELAYS = [1000, 3000]; // three attempts: now, after 1 s, after 3 s
  var NOT_RETRIED = [403, 409, 422];
  var queues = {};

  function byId(id) {
    return document.getElementById(id);
  }

  function itemName(li) {
    var label = li.querySelector(".item-name");
    return label ? label.textContent.trim() : "";
  }

  function checkButton(li) {
    return li.querySelector("button.check");
  }

  /* Step 2 of a tap: the row, the button and its verb show the target at once. */
  function flip(li, checked) {
    li.setAttribute("data-checked", checked ? "true" : "false");
    var button = checkButton(li);
    if (button) {
      button.setAttribute("aria-checked", checked ? "true" : "false");
      var verb = button.querySelector(".check-verb");
      if (verb) {
        verb.textContent = checked ? "Uncheck" : "Check off";
      }
    }
  }

  function clearSign(queue) {
    var li = queue.li;
    var sign = li.querySelector(".save-failed");
    if (sign) {
      li.removeChild(sign);
    }
    li.removeAttribute("data-save");
    var button = checkButton(li);
    if (button) {
      button.removeAttribute("aria-describedby");
    }
  }

  function hiddenText(text) {
    var span = document.createElement("span");
    span.className = "visually-hidden";
    span.textContent = text;
    return span;
  }

  /* The sign is the template's own words, laid over the row; "reload" has no retry button. */
  function showSign(queue, reload) {
    var template = byId(reload ? "save-failed-reload" : "save-failed-retry");
    if (!template || !template.content) {
      return;
    }
    var li = queue.li;
    var sign = template.content.querySelector(".save-failed");
    if (!sign) {
      return;
    }
    clearSign(queue);
    sign = sign.cloneNode(true);
    var name = itemName(li);
    var textId = "save-failed-" + queue.id;
    var text = sign.querySelector(".save-text");
    text.id = textId;
    if (reload) {
      var link = sign.querySelector("a.reload");
      var href = "/grocery#item-" + queue.id;
      link.setAttribute("href", href);
      link.appendChild(hiddenText(" for " + name));
      // The page is already at /grocery, so the link alone would only move to the row. Following
      // it must load the list again, which shows what the server holds.
      link.addEventListener("click", function (event) {
        event.preventDefault();
        window.history.replaceState(null, "", href);
        window.location.reload();
      });
    } else {
      var retry = sign.querySelector("button.retry");
      retry.appendChild(hiddenText(" " + name));
      retry.addEventListener("click", function () {
        clearSign(queue);
        send(queue);
      });
    }
    li.setAttribute("data-save", "failed");
    li.appendChild(sign);
    var button = checkButton(li);
    if (button) {
      button.setAttribute("aria-describedby", textId);
    }
    var status = byId("save-status");
    if (status) {
      status.textContent = text.textContent + " " + name;
    }
  }

  /* Send the latest target until it is accepted; then send again if a tap changed it meanwhile. */
  function send(queue) {
    if (queue.busy) {
      return;
    }
    queue.busy = true;
    attempt(queue, 0);
  }

  function attempt(queue, tries) {
    var sent = queue.latest;
    var request = fetch(queue.form.action, {
      method: "POST",
      body: new URLSearchParams({ checked: sent }),
      headers: { "X-Background-Save": "1" },
      credentials: "same-origin",
      redirect: "error",
    });
    request.then(
      function (response) {
        if (response.status === 204) {
          queue.accepted = sent;
          settle(queue);
        } else if (NOT_RETRIED.indexOf(response.status) >= 0) {
          fail(queue, true);
        } else {
          again(queue, tries);
        }
      },
      function () {
        again(queue, tries);
      }
    );
  }

  function again(queue, tries) {
    if (tries >= RETRY_DELAYS.length) {
      fail(queue, false);
      return;
    }
    window.setTimeout(function () {
      attempt(queue, tries + 1); // sends whatever the latest target is by now
    }, RETRY_DELAYS[tries]);
  }

  function settle(queue) {
    queue.busy = false;
    clearSign(queue);
    if (queue.latest !== queue.accepted) {
      send(queue);
    }
  }

  function fail(queue, reload) {
    queue.busy = false;
    showSign(queue, reload);
  }

  function queueFor(form) {
    var li = form.closest("li.item");
    var id = li.getAttribute("data-item");
    if (!queues[id]) {
      queues[id] = {
        id: id,
        li: li,
        form: form,
        accepted: li.getAttribute("data-checked") === "true" ? "1" : "0",
        latest: null,
        busy: false,
      };
    }
    return queues[id];
  }

  function onSubmit(event) {
    var form = event.currentTarget;
    var field = form.elements.checked;
    var queue = queueFor(form);
    // 1. The target is what the hidden field holds now.
    var target = field.value === "0" ? "0" : "1";
    // 2. Flip the row.
    flip(queue.li, target === "1");
    // 3. Queue the save with that target.
    clearSign(queue);
    queue.latest = target;
    send(queue);
    // 4. We handle it: no page load.
    event.preventDefault();
    // 5. Only now the field moves to the next target. An error above leaves it at the tapped
    //    target, so the plain post that follows saves the state that was tapped.
    field.value = target === "1" ? "0" : "1";
  }

  function bind() {
    var forms = document.querySelectorAll("li.item form");
    for (var i = 0; i < forms.length; i += 1) {
      forms[i].addEventListener("submit", onSubmit);
    }
  }

  bind();
})();
