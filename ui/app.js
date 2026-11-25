/* AshTrans UI behaviour: theme, copy, keyboard shortcut, char counter, mobile niceties. */
(function () {
  "use strict";

  var THEME_KEY = "ashtrans-theme";
  var THEME_COLORS = { light: "#f4f7f5", dark: "#060a08" };
  var COPY_TARGETS = {
    "at-copy-text": "#at-text-output textarea",
    "at-copy-pdf": "#at-pdf-output textarea"
  };
  var darkQuery = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  var mobileQuery = window.matchMedia ? window.matchMedia("(max-width: 768px)") : null;

  /* ---------------------------------------------------------------- theme */
  function savedTheme() {
    try { return localStorage.getItem(THEME_KEY); } catch (e) { return null; }
  }
  function storeTheme(mode) {
    try { localStorage.setItem(THEME_KEY, mode); } catch (e) { /* private mode */ }
  }
  function wantedTheme() {
    var saved = savedTheme();
    if (saved === "dark" || saved === "light") return saved;
    return darkQuery && darkQuery.matches ? "dark" : "light";
  }
  function applyTheme(mode) {
    var dark = mode === "dark";
    document.documentElement.classList.toggle("dark", dark);
    if (document.body) document.body.classList.toggle("dark", dark);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (!meta && document.head) {
      meta = document.createElement("meta");
      meta.name = "theme-color";
      document.head.appendChild(meta);
    }
    if (meta) meta.setAttribute("content", THEME_COLORS[mode]);
  }
  function guardTheme() {
    applyTheme(wantedTheme());
    // Gradio sets body.dark itself on mount (following the OS); keep our choice in sync.
    new MutationObserver(function () {
      var want = wantedTheme() === "dark";
      if (document.body.classList.contains("dark") !== want ||
          document.documentElement.classList.contains("dark") !== want) {
        applyTheme(wantedTheme());
      }
    }).observe(document.body, { attributes: true, attributeFilter: ["class"] });
  }

  applyTheme(wantedTheme());
  if (document.body) guardTheme();
  else document.addEventListener("DOMContentLoaded", guardTheme);
  if (darkQuery && darkQuery.addEventListener) {
    darkQuery.addEventListener("change", function () {
      if (!savedTheme()) applyTheme(wantedTheme());
    });
  }

  /* ---------------------------------------------------------------- toast */
  var toastTimer = null;
  function toast(message, isError) {
    var el = document.getElementById("at-toast");
    if (!el) {
      el = document.createElement("div");
      el.id = "at-toast";
      el.className = "at-toast";
      el.setAttribute("role", "status");
      el.setAttribute("aria-live", "polite");
      document.body.appendChild(el);
    }
    el.textContent = message;
    el.classList.toggle("is-error", !!isError);
    // restart the enter animation
    el.classList.remove("is-visible");
    void el.offsetWidth;
    el.classList.add("is-visible");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.classList.remove("is-visible"); }, 1900);
  }

  /* ----------------------------------------------------------------- copy */
  function copyText(text) {
    // navigator.clipboard only exists on https/localhost; phones on a LAN IP need the fallback.
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      var area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.cssText = "position:fixed;top:-1000px;left:0;opacity:0;";
      document.body.appendChild(area);
      area.select();
      area.setSelectionRange(0, text.length);
      var ok = false;
      try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
      document.body.removeChild(area);
      if (ok) resolve(); else reject(new Error("copy failed"));
    });
  }

  function handleCopy(button) {
    var area = document.querySelector(COPY_TARGETS[button.id]);
    var text = area ? area.value : "";
    if (!text.trim()) {
      toast("Nothing to copy yet", true);
      return;
    }
    copyText(text).then(function () {
      toast("Copied to clipboard");
      button.classList.add("is-done");
      setTimeout(function () { button.classList.remove("is-done"); }, 1600);
    }, function () {
      toast("Couldn't copy. Select the text and copy it manually.", true);
    });
  }

  /* ---------------------------------------------------------- char count */
  function updateCount() {
    var counter = document.getElementById("at-char-count");
    var area = document.querySelector("#at-text-input textarea");
    if (!counter || !area) return;
    var max = area.maxLength > 0 ? area.maxLength : 0;
    var n = area.value.length;
    counter.textContent = n.toLocaleString() + (max ? " / " + max.toLocaleString() : "");
    counter.classList.toggle("is-near", max > 0 && n >= max * 0.9);
  }
  function scheduleCount() {
    setTimeout(updateCount, 120);
    setTimeout(updateCount, 700);
  }

  /* ------------------------------------- mobile: reveal result when done */
  var pendingReveal = null;
  function watchForResult() {
    new MutationObserver(function (mutations) {
      if (!pendingReveal) return;
      for (var i = 0; i < mutations.length; i++) {
        var btn = mutations[i].target;
        if (btn.id !== pendingReveal.button) continue;
        if (btn.disabled) { pendingReveal.sawBusy = true; continue; }
        if (!pendingReveal.sawBusy) continue;
        var target = document.querySelector(pendingReveal.output);
        pendingReveal = null;
        if (!target) return;
        var box = target.getBoundingClientRect();
        if (box.top < 0 || box.top > window.innerHeight * 0.6) {
          target.scrollIntoView({ behavior: "smooth", block: "center" });
        }
        return;
      }
    }).observe(document.body, { attributes: true, attributeFilter: ["disabled"], subtree: true });
  }
  if (document.body) watchForResult();
  else document.addEventListener("DOMContentLoaded", watchForResult);

  /* --------------------------------------------------------------- events */
  document.addEventListener("click", function (event) {
    var target = event.target;
    if (!(target instanceof Element)) return;

    if (target.closest("#at-theme-toggle")) {
      var next = document.documentElement.classList.contains("dark") ? "light" : "dark";
      storeTheme(next);
      applyTheme(next);
      return;
    }

    var copyButton = target.closest("#at-copy-text, #at-copy-pdf");
    if (copyButton) {
      handleCopy(copyButton);
      return;
    }

    var swap = target.closest("#at-swap");
    if (swap) swap.classList.toggle("is-flipped");

    var cta = target.closest("#at-translate-btn, #at-translate-pdf-btn");
    if (cta && mobileQuery && mobileQuery.matches) {
      pendingReveal = {
        button: cta.id,
        output: cta.id === "at-translate-btn" ? "#at-text-output" : "#at-pdf-output",
        sawBusy: false
      };
    }

    // Swap / clear / translate change textbox values without input events.
    scheduleCount();
  }, true);

  document.addEventListener("input", function (event) {
    var target = event.target;
    if (target instanceof Element && target.closest("#at-text-input")) updateCount();
  }, true);

  document.addEventListener("keydown", function (event) {
    if (event.key !== "Enter" || !(event.ctrlKey || event.metaKey)) return;
    var target = event.target;
    if (!(target instanceof Element) || !target.closest("#at-text-input")) return;
    event.preventDefault();
    var button = document.getElementById("at-translate-btn");
    if (button && !button.disabled) button.click();
  });
})();
