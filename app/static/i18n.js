/* PiNode Guard — the five-language table, fetched once from /api/i18n.
 *
 * Every element with data-i18n is filled from the table, so switching the
 * language re-renders the page without a reload. The choice is remembered in
 * the png_lang cookie, which the server also reads for its own error messages.
 */
(function () {
  "use strict";

  var state = { lang: "en", langs: ["ko", "en", "ja", "zh", "es"], labels: {}, strings: {} };

  function fromCookie() {
    var match = document.cookie.match(/(?:^|;\s*)png_lang=([A-Za-z_-]+)/);
    return match ? match[1].toLowerCase() : "";
  }

  function fromNavigator() {
    var list = navigator.languages || [navigator.language || "en"];
    for (var i = 0; i < list.length; i++) {
      var head = String(list[i]).toLowerCase().split("-")[0];
      if (state.langs.indexOf(head) >= 0) return head;
      if (head === "jp") return "ja";
    }
    return "";
  }

  function t(key, vars) {
    var table = state.strings[state.lang] || state.strings.en || {};
    var text = table[key];
    if (text === undefined) text = (state.strings.en || {})[key];
    if (text === undefined) return key;
    if (vars) {
      Object.keys(vars).forEach(function (name) {
        text = text.split("{" + name + "}").join(String(vars[name]));
      });
    }
    return text;
  }

  function apply(root) {
    var scope = root || document;
    var nodes = scope.querySelectorAll("[data-i18n]");
    for (var i = 0; i < nodes.length; i++) {
      nodes[i].textContent = t(nodes[i].getAttribute("data-i18n"));
    }
    var titles = scope.querySelectorAll("[data-i18n-title]");
    for (var j = 0; j < titles.length; j++) {
      titles[j].setAttribute("title", t(titles[j].getAttribute("data-i18n-title")));
    }
    document.documentElement.setAttribute("lang", state.lang);
    var sw = document.getElementById("langSwitch");
    if (sw) {
      var label = sw.getAttribute("aria-label") || "Language";
      sw.setAttribute("aria-label", t("nav.lang") || label);
      var btns = sw.querySelectorAll(".langBtn");
      for (var k = 0; k < btns.length; k++) {
        var on = btns[k].getAttribute("data-lang") === state.lang;
        btns[k].classList.toggle("on", on);
        btns[k].setAttribute("aria-pressed", on ? "true" : "false");
      }
    }
    document.dispatchEvent(new CustomEvent("i18n:applied", { detail: { lang: state.lang } }));
  }

  function renderSwitch() {
    var host = document.getElementById("langSwitch");
    if (!host) return;
    var globe = host.querySelector(".globe");
    host.innerHTML = "";
    if (globe) host.appendChild(globe);
    state.langs.forEach(function (code) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "langBtn" + (code === state.lang ? " on" : "");
      btn.setAttribute("data-lang", code);
      btn.setAttribute("lang", code);
      btn.setAttribute("aria-pressed", code === state.lang ? "true" : "false");
      btn.textContent = state.labels[code] || code.toUpperCase();
      btn.addEventListener("click", function () { setLang(code); });
      host.appendChild(btn);
    });
  }

  function setLang(code) {
    if (state.langs.indexOf(code) < 0) return;
    state.lang = code;
    document.cookie = "png_lang=" + code + "; Path=/; Max-Age=31536000; SameSite=Lax";
    renderSwitch();
    apply();
  }

  function init() {
    return fetch("/api/i18n", { headers: { Accept: "application/json" } })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        state.langs = data.langs || state.langs;
        state.labels = data.labels || {};
        state.strings = data.strings || {};
        var chosen = fromCookie() || data.lang || fromNavigator() || data.default || "en";
        if (state.langs.indexOf(chosen) < 0) chosen = "en";
        state.lang = chosen;
        renderSwitch();
        apply();
        return state;
      })
      .catch(function () {
        renderSwitch();
        return state;
      });
  }

  window.PNGi18n = {
    init: init,
    apply: apply,
    t: t,
    setLang: setLang,
    get lang() { return state.lang; },
    get langs() { return state.langs; },
    get labels() { return state.labels; }
  };
})();
