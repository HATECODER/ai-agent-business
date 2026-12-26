/* BizPilot website chat. Adds one element to the page: a button that opens the chat in a frame.
   It reads nothing from the page and sets no cookies on it. */
(function () {
  "use strict";
  var script = document.currentScript;
  var key = script && script.getAttribute("data-bizpilot-key");
  if (!key || !/^[A-Za-z0-9_-]{22}$/.test(key) || document.getElementById("bizpilot-chat")) return;
  var app = new URL(script.src).origin;

  function start() {
    var host = document.createElement("div");
    host.id = "bizpilot-chat";
    var root = host.attachShadow({ mode: "closed" }); // the page's styles cannot reach in, ours cannot leak out
    var button = document.createElement("button");
    var frame = null;
    button.type = "button";
    button.setAttribute("aria-expanded", "false");
    label("Chat · চ্যাট", "Open the shop's chat");
    css(button, "position:fixed;right:16px;bottom:16px;z-index:2147483000;padding:13px 20px;border:0;border-radius:999px;background:#13795a;color:#fff;font:600 15px system-ui,sans-serif;cursor:pointer;box-shadow:0 6px 20px rgba(0,0,0,.25)");

    function label(text, name) { button.textContent = text; button.setAttribute("aria-label", name); }
    function css(element, rules) { element.style.cssText = rules; }

    button.addEventListener("click", function () {
      if (!frame) {
        frame = document.createElement("iframe");
        frame.title = "Chat with the shop";
        frame.setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms allow-popups allow-popups-to-escape-sandbox");
        frame.src = app + "/w/" + key + "?o=" + encodeURIComponent(location.origin);
        frame.hidden = true;
        css(frame, "position:fixed;right:16px;bottom:76px;z-index:2147483000;width:min(380px,calc(100vw - 32px));height:min(560px,calc(100vh - 100px));border:1px solid #cbd5d0;border-radius:16px;background:#fff;box-shadow:0 12px 40px rgba(0,0,0,.25)");
        root.insertBefore(frame, button);
      }
      frame.hidden = !frame.hidden;
      button.setAttribute("aria-expanded", String(!frame.hidden));
      if (frame.hidden) label("Chat · চ্যাট", "Open the shop's chat"); else label("Close · বন্ধ", "Close the shop's chat");
    });
    root.appendChild(button);
    document.body.appendChild(host);
  }

  if (document.body) start(); else document.addEventListener("DOMContentLoaded", start);
})();
