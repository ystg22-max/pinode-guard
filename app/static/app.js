/* PiNode Guard — dashboard logic (no framework, no build step).
 *
 * One poll every 10 s for the status, one every 60 s for the timeline. Every
 * visible string comes from the shared i18n table, so the language switch
 * re-renders both static and dynamic text without a reload.
 */
(function () {
  "use strict";

  var I = window.PNGi18n;
  var state = {
    snapshot: null,
    settings: null,
    events: [],
    range: "24h",
    timeline: null,
    settingsFilled: false,
    guide: null,
    guideOpen: true,
    guideWasNeeded: false
  };
  var LOCALES = { ko: "ko-KR", en: "en-US", ja: "ja-JP", zh: "zh-CN", es: "es-ES" };
  var timers = [];

  function t(key, vars) { return I.t(key, vars); }
  function $(id) { return document.getElementById(id); }
  function locale() { return LOCALES[I.lang] || "en-US"; }

  function fmtTime(ts, withSeconds) {
    if (!ts) return "—";
    var opts = { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" };
    if (withSeconds !== false) opts.second = "2-digit";
    try {
      return new Date(ts * 1000).toLocaleString(locale(), opts);
    } catch (e) {
      return new Date(ts * 1000).toISOString().slice(5, 19).replace("T", " ");
    }
  }

  function fmtBytes(bytes) {
    if (!bytes && bytes !== 0) return "—";
    var units = ["B", "KB", "MB", "GB", "TB"];
    var value = bytes, i = 0;
    while (value >= 1024 && i < units.length - 1) { value /= 1024; i++; }
    return (value >= 100 || i === 0 ? Math.round(value) : value.toFixed(1)) + " " + units[i];
  }

  function fmtPct(value) {
    if (value === null || value === undefined || isNaN(value)) return "—";
    return (Math.round(value * 10) / 10) + "%";
  }

  function toast(message, bad) {
    var el = $("toast");
    if (!el) return;
    el.textContent = message;
    el.classList.toggle("bad", !!bad);
    el.classList.add("show");
    clearTimeout(el._timer);
    el._timer = setTimeout(function () { el.classList.remove("show"); }, 3200);
  }

  function request(path, options) {
    return fetch(path, options || {}).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (body) {
        return { ok: response.ok, status: response.status, body: body };
      });
    });
  }

  // ---------- status ----------
  function loadStatus() {
    return request("/api/status").then(function (result) {
      if (!result.ok || !result.body.snapshot) return;
      state.snapshot = result.body.snapshot;
      state.events = result.body.events || [];
      state.settings = result.body.settings || {};
      state.guide = result.body.guide || null;
      renderStatus();
      renderGuide();
      renderPorts();
      renderNode();
      renderResources();
      renderUptimeStats();
      renderAlerts();
      renderEvents();
      renderLinks();
      if (!state.settingsFilled) fillSettings();
      return result.body;
    }).catch(function () { /* keep the last picture on a blip */ });
  }

  function reasonText(reason) {
    var snap = state.snapshot || {};
    if (reason.indexOf("port_closed:") === 0) {
      return { text: t("ev.portClosed", { port: reason.split(":")[1] }), level: "bad" };
    }
    if (reason === "node_down") return { text: t("ev.nodeDown"), level: "bad" };
    if (reason === "sync_stalled") {
      return { text: t("ev.syncStalled", { lag: (snap.node || {}).lag }), level: "bad" };
    }
    if (reason === "sync_unknown") return { text: t("node.syncUnknown"), level: "warn" };
    if (reason === "probe_local") return { text: t("status.probeLocal"), level: "warn" };
    if (reason === "cpu_high") return { text: t("ev.cpuHigh", { pct: ((snap.resources || {}).cpu || {}).pct }), level: "warn" };
    if (reason === "mem_high") return { text: t("ev.memHigh", { pct: ((snap.resources || {}).mem || {}).pct }), level: "warn" };
    if (reason === "disk_high") return { text: t("ev.diskHigh", { pct: ((snap.resources || {}).disk || {}).pct }), level: "warn" };
    return { text: reason, level: "warn" };
  }

  function renderStatus() {
    var snap = state.snapshot;
    var settings = state.settings || {};
    var known = snap && snap.ts;
    var stateName = known ? snap.state : "unknown";

    var pill = $("statusPill");
    pill.className = "pill " + stateName;
    $("statusText").textContent = t("status." + stateName);

    $("nodeName").textContent = snap.node_name || settings.node_name || "PiNode Guard";
    var summaryKey = !known ? "status.summaryEmpty"
      : stateName === "healthy" ? "status.summaryHealthy"
        : stateName === "warning" ? "status.summaryWarning" : "status.summaryDown";
    $("summary").textContent = t(summaryKey);

    var list = $("reasons");
    list.innerHTML = "";
    var all = (snap.critical || []).map(function (r) { return reasonText(r); })
      .concat((snap.warnings || []).map(function (r) { return reasonText(r); }));
    all.forEach(function (item) {
      var li = document.createElement("li");
      li.textContent = item.text;
      if (item.level === "warn") li.className = "warn";
      list.appendChild(li);
    });

    $("lastCheck").textContent = known ? fmtTime(snap.ts) : "—";
    var interval = snap.interval || 60;
    $("nextCheck").textContent = known
      ? t("status.every", { n: interval }) + " · " + fmtTime(snap.ts + interval, false)
      : "—";

    var ip = snap.public_ip || {};
    $("publicIp").textContent = ip.ip
      ? ip.ip + (ip.source === "override" ? " (" + t("status.ipOverride") + ")"
        : ip.ok ? " (" + t("status.ipAuto") + ")" : "")
      : t("status.ipUnknown");

    var probe = snap.probe || {};
    $("probeVia").textContent = !known ? "—"
      : probe.external ? t("status.probePublic") : t("status.probeLocal");
    var note = $("probeNote");
    if (known && probe.local_only) {
      note.hidden = false;
      note.textContent = t("status.probeNote");
    } else {
      note.hidden = true;
    }

    var up = snap.uptime || {};
    var h24 = (up.h24 || {}).pct, d7 = (up.d7 || {}).pct;
    $("up24").textContent = h24 === null || h24 === undefined ? "—" : fmtPct(h24);
    $("up7").textContent = d7 === null || d7 === undefined ? "—" : fmtPct(d7);
  }

  // ---------- quick fix guide ----------
  function applyGuideOpen() {
    var box = $("quickGuide"), body = $("guideBody"), toggle = $("guideToggle");
    if (!box || !body || !toggle) return;
    body.hidden = !state.guideOpen;
    box.classList.toggle("collapsed", !state.guideOpen);
    toggle.setAttribute("aria-expanded", state.guideOpen ? "true" : "false");
  }

  function renderGuide() {
    var box = $("quickGuide");
    var g = state.guide;
    if (!box) return;
    var needed = !!(g && g.needed);
    if (!needed) {
      box.hidden = true;
      state.guideWasNeeded = false;
      return;
    }
    box.hidden = false;
    if (!state.guideWasNeeded) {
      // auto-open the moment trouble appears; a manual collapse is kept afterwards
      state.guideWasNeeded = true;
      state.guideOpen = true;
    }
    $("guideTitle").textContent = g.title || t("guide.title");
    $("guideSubtitle").textContent = g.subtitle || t("guide.subtitle");

    var issues = $("guideIssues");
    issues.innerHTML = "";
    (g.issues || []).forEach(function (line) {
      var li = document.createElement("li");
      li.textContent = line;
      issues.appendChild(li);
    });

    var steps = $("guideSteps");
    steps.innerHTML = "";
    (g.steps || []).forEach(function (step) {
      var li = document.createElement("li");
      var title = document.createElement("strong");
      title.textContent = step.title || "";
      var body = document.createElement("p");
      body.textContent = step.body || "";
      li.appendChild(title);
      li.appendChild(body);
      steps.appendChild(li);
    });
    applyGuideOpen();
  }

  function guideText() {
    var g = state.guide || {};
    var lines = [g.title || t("guide.title")];
    (g.issues || []).forEach(function (line) { lines.push("• " + line); });
    (g.steps || []).forEach(function (step) {
      lines.push((step.title || "") + "\n" + (step.body || ""));
    });
    return lines.join("\n");
  }

  function fallbackCopy(text) {
    var area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    try { document.execCommand("copy"); } catch (e) { /* ignore */ }
    document.body.removeChild(area);
  }

  function copyGuide() {
    var text = guideText();
    var flag = $("guideCopied");
    function done() {
      if (flag) {
        flag.hidden = false;
        clearTimeout(flag._timer);
        flag._timer = setTimeout(function () { flag.hidden = true; }, 2200);
      }
      toast(t("misc.copied"));
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(function () {
        fallbackCopy(text);
        done();
      });
    } else {
      fallbackCopy(text);
      done();
    }
  }

  // ---------- ports ----------
  function renderPorts() {
    var snap = state.snapshot || {};
    var ports = snap.ports || {};
    var items = ports.items || [];
    $("portsTitle").textContent = ports.range ? t("ports.title", { range: ports.range }) : t("nav.ports");
    $("portsCount").textContent = t("ports.count", { open: ports.open || 0, total: ports.total || 0 });

    var grid = $("portGrid");
    grid.innerHTML = "";
    items.forEach(function (item) {
      var cell = document.createElement("div");
      cell.className = "port " + item.state;
      var num = document.createElement("div");
      num.className = "num";
      num.textContent = item.port;
      var st = document.createElement("div");
      st.className = "st";
      st.textContent = t("ports." + (item.state === "local" ? "local" : item.state));
      cell.appendChild(num);
      cell.appendChild(st);
      if (item.required) {
        var star = document.createElement("span");
        star.className = "star";
        star.textContent = "★";
        star.title = t("ports.required");
        cell.appendChild(star);
      }
      if (item.via) cell.title = t("ports.checkedVia") + ": " + item.via;
      grid.appendChild(cell);
    });
  }

  // ---------- node ----------
  function renderNode() {
    var node = ((state.snapshot || {}).node) || {};
    var badge = $("nodeBadge");
    if (!node.url) {
      badge.className = "badge dim";
      badge.textContent = "—";
    } else if (!node.reachable) {
      badge.className = "badge bad";
      badge.textContent = t("node.unreachable");
    } else if (node.sync_ok === false) {
      badge.className = "badge warn";
      badge.textContent = t("node.syncStalled");
    } else if (node.sync_ok === null || node.sync_ok === undefined) {
      badge.className = "badge warn";
      badge.textContent = t("node.syncUnknown");
    } else {
      badge.className = "badge ok";
      badge.textContent = t("node.syncOk");
    }
    $("nodeUrl").textContent = node.url || "—";
    $("nodeHorizon").textContent = node.horizon_version || "—";
    $("nodeCore").textContent = node.core_version || "—";
    $("nodeLocal").textContent = node.local_ledger ? String(node.local_ledger) : "—";
    $("nodeNetwork").textContent = node.latest_ledger ? String(node.latest_ledger) : "—";
    if (node.lag === null || node.lag === undefined) {
      $("nodeLag").textContent = node.reachable ? t("node.noLedger") : "—";
    } else if (node.lag <= 0) {
      $("nodeLag").textContent = t("node.lagOk");
    } else {
      $("nodeLag").textContent = t("node.lagValue", { n: node.lag });
    }
    $("nodeMaxLag").textContent = node.max_lag === undefined ? "—"
      : t("node.lagValue", { n: node.max_lag });
    $("nodeClosed").textContent = node.closed_at ? fmtTime(Date.parse(node.closed_at) / 1000) : "—";
    $("nodeHelp").textContent = node.reachable ? t("node.subtitle") : t("node.help");
  }

  // ---------- resources ----------
  function paintGauge(id, pct, sub, threshold) {
    var box = $(id);
    if (!box) return;
    var bar = box.querySelector(".bar");
    var fill = box.querySelector(".bar > i");
    var value = box.querySelector(".label b");
    var subEl = box.querySelector(".sub");
    var safe = Math.max(0, Math.min(100, Number(pct) || 0));
    fill.style.width = safe + "%";
    bar.className = "bar" + (safe >= threshold ? " bad" : safe >= threshold - 10 ? " warn" : "");
    value.textContent = fmtPct(safe);
    if (subEl && sub !== undefined) subEl.textContent = sub;
  }

  function renderResources() {
    var snap = state.snapshot || {};
    var res = snap.resources || {};
    var th = snap.thresholds || { cpu: 90, mem: 85, disk: 90 };
    var cpu = res.cpu || {}, mem = res.mem || {}, disk = res.disk || {};

    $("coresBadge").textContent = cpu.cores ? t("res.cores", { n: cpu.cores }) : "—";
    var load = (cpu.load || []).join(" · ");
    paintGauge("gCpu", cpu.pct, (load ? t("res.load") + " " + load + " · " : "") + t("res.alertAt", { pct: th.cpu }), th.cpu);
    paintGauge("gMem", mem.pct, t("res.detail", { used: fmtBytes(mem.used), total: fmtBytes(mem.total) }) + " · " + t("res.alertAt", { pct: th.mem }), th.mem);
    paintGauge("gDisk", disk.pct, t("res.detail", { used: fmtBytes(disk.used), total: fmtBytes(disk.total) }) + " · " + t("res.alertAt", { pct: th.disk }), th.disk);
  }

  // ---------- uptime ----------
  function renderUptimeStats() {
    var snap = state.snapshot || {};
    var up = snap.uptime || {};
    var h24 = up.h24 || {}, d7 = up.d7 || {};
    $("up24Big").textContent = h24.pct === null || h24.pct === undefined ? "—" : fmtPct(h24.pct);
    $("up7Big").textContent = d7.pct === null || d7.pct === undefined ? "—" : fmtPct(d7.pct);
    $("up24N").textContent = h24.samples ? " · " + t("up.samples", { n: h24.samples }) : "";
    $("up7N").textContent = d7.samples ? " · " + t("up.samples", { n: d7.samples }) : "";
    $("sinceWhen").textContent = snap.first_sample ? fmtTime(snap.first_sample, false) : "—";
  }

  function loadTimeline() {
    return request("/api/timeline?range=" + encodeURIComponent(state.range))
      .then(function (result) {
        if (!result.ok) return;
        state.timeline = result.body;
        drawTimeline();
      })
      .catch(function () {});
  }

  function drawTimeline() {
    var canvas = $("timeline");
    if (!canvas || !state.timeline) return;
    var buckets = state.timeline.buckets || [];
    var cssWidth = canvas.clientWidth || 900;
    var cssHeight = canvas.clientHeight || 120;
    var dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(cssWidth * dpr);
    canvas.height = Math.round(cssHeight * dpr);
    var ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssWidth, cssHeight);

    var pad = 2;
    var width = (cssWidth - pad * 2) / Math.max(1, buckets.length);
    var barWidth = Math.max(1, width - (buckets.length > 100 ? 0.6 : 1.5));
    buckets.forEach(function (bucket, index) {
      var pct = bucket.pct;
      var color = "#2b3a47";
      if (pct !== null && pct !== undefined) {
        color = pct >= 99.5 ? "#2fd08c" : pct >= 90 ? "#f0b23c" : "#f4595f";
      }
      var height = pct === null || pct === undefined ? cssHeight * 0.35
        : Math.max(3, cssHeight * (pct / 100));
      ctx.fillStyle = color;
      ctx.fillRect(pad + index * width, cssHeight - height, barWidth, height);
    });
    ctx.fillStyle = "rgba(255,255,255,0.06)";
    ctx.fillRect(0, 0, cssWidth, 1);
  }

  // ---------- alerts ----------
  function renderAlerts() {
    var settings = state.settings || {};
    var snap = state.snapshot || {};
    var repeat = parseInt(settings.repeat_minutes, 10);
    $("repeatBadge").textContent = repeat > 0 ? t("al.repeatValue", { n: repeat }) : t("al.repeatOff");

    function channel(badgeId, stateId, configured, detail) {
      var badge = $(badgeId);
      badge.className = "badge " + (configured ? "ok" : "dim");
      badge.textContent = configured ? t("al.configured") : t("al.notConfigured");
      $(stateId).textContent = detail || "";
    }
    channel("tgBadge", "tgState", settings.telegram_configured,
      settings.telegram_configured ? (settings.telegram_chat ? "chat " + settings.telegram_chat : "") : t("set.tgHelp"));
    channel("dcBadge", "dcState", settings.discord_configured, settings.discord_host || "");
    channel("cuBadge", "cuState", settings.custom_configured, settings.custom_host || "");

    document.querySelectorAll("[data-test]").forEach(function (button) {
      var name = button.getAttribute("data-test");
      var configured = name === "telegram" ? settings.telegram_configured
        : name === "discord" ? settings.discord_configured : settings.custom_configured;
      button.disabled = !configured;
    });
  }

  function testChannel(name, button) {
    var out = $("testOut");
    out.hidden = false;
    out.textContent = t("misc.loading");
    button.disabled = true;
    request("/api/alerts/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ channel: name })
    }).then(function (result) {
      button.disabled = false;
      var body = result.body || {};
      if (!result.ok) {
        out.textContent = (body.message || t("al.testFail")) + (body.error ? " (" + body.error + ")" : "");
        return;
      }
      var lines = (body.result && body.result.results || []).map(function (row) {
        var status = row.status ? t("al.http", { code: row.status }) : (row.error || "");
        return (row.channel + ": " + (row.ok ? t("misc.ok") : t("misc.fail")) + " · " + status).trim();
      });
      out.textContent = (body.ok ? t("al.testOk") : t("al.testFail")) + "\n" + lines.join("\n");
      toast(body.ok ? t("al.testOk") : t("al.testFail"), !body.ok);
    }).catch(function () {
      button.disabled = false;
      out.textContent = t("al.testFail");
    });
  }

  // ---------- events ----------
  function describe(event) {
    var kind = event.kind, detail = event.detail || {}, target = event.target || "";
    var map = {
      port_closed: ["ev.portClosed", { port: target }],
      port_opened: ["ev.portOpened", { port: target }],
      port_local: ["ev.portLocal", { port: target }],
      node_down: ["ev.nodeDown", {}],
      node_up: ["ev.nodeUp", {}],
      sync_stalled: ["ev.syncStalled", { lag: detail.lag }],
      sync_recovered: ["ev.syncRecovered", {}],
      cpu_high: ["ev.cpuHigh", { pct: detail.pct }],
      mem_high: ["ev.memHigh", { pct: detail.pct }],
      disk_high: ["ev.diskHigh", { pct: detail.pct }],
      resource_ok: ["ev.resourceOk", {}],
      started: ["ev.started", {}],
      test: ["ev.test", {}]
    };
    var entry = map[kind];
    if (!entry) return kind;
    return t(entry[0], entry[1]);
  }

  function renderEvents() {
    var list = $("eventList");
    var events = state.events || [];
    list.innerHTML = "";
    $("eventsEmpty").hidden = events.length > 0;
    events.forEach(function (event) {
      var li = document.createElement("li");
      var time = document.createElement("time");
      time.textContent = fmtTime(event.ts, false);
      var sev = document.createElement("span");
      var level = event.severity || "info";
      sev.className = "sev " + level;
      sev.textContent = t(level === "critical" ? "ev.sevCritical" : level === "warning" ? "ev.sevWarn" : "ev.sevInfo");
      var what = document.createElement("span");
      what.className = "what";
      what.textContent = describe(event);
      li.appendChild(time);
      li.appendChild(sev);
      li.appendChild(what);
      list.appendChild(li);
    });
  }

  // ---------- links ----------
  function renderLinks() {
    var links = (state.settings || {});
    var shop = $("footShop"), tip = $("footTip"), banner = $("footBanner");
    var navShop = $("navShop");
    if (links.shop_url) shop.href = links.shop_url;
    if (links.tip_url) tip.href = links.tip_url;
    if (links.banner_url) banner.href = links.banner_url;
    if (navShop) {
      if (links.shop_url) navShop.href = links.shop_url;
      else navShop.hidden = true;
    }
  }

  // ---------- settings ----------
  function fillSettings() {
    var settings = state.settings || {};
    if (!settings.node_name && !settings.node_api_url) return;
    var form = $("settingsForm");
    Array.prototype.forEach.call(form.querySelectorAll("[name]"), function (input) {
      var key = input.name;
      if (!(key in settings)) return;
      if (input.tagName === "SELECT") {
        var wanted = String(settings[key]);
        var found = Array.prototype.some.call(input.options, function (option) {
          return option.value === wanted;
        });
        if (!found && wanted) {
          var option = document.createElement("option");
          option.value = wanted;
          option.textContent = wanted;
          input.appendChild(option);
        }
        input.value = wanted;
      } else if (input.type !== "checkbox") {
        input.value = key.indexOf("token") >= 0 || key === "discord_url" || key === "custom_url"
          ? "" : (settings[key] === undefined ? "" : settings[key]);
      }
    });
    state.settingsFilled = true;
  }

  function collectSettings() {
    var form = $("settingsForm");
    var values = {};
    Array.prototype.forEach.call(form.querySelectorAll("[name]"), function (input) {
      if (input.type === "checkbox") return;
      values[input.name] = input.value.trim();
    });
    var clear = [];
    Array.prototype.forEach.call(form.querySelectorAll("[data-clear]"), function (box) {
      if (box.checked) clear.push(box.getAttribute("data-clear"));
    });
    if (clear.length) values.clear = clear;
    return values;
  }

  function saveSettings(event) {
    event.preventDefault();
    var button = $("saveBtn");
    var original = button.textContent;
    button.disabled = true;
    button.textContent = t("action.saving");
    request("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(collectSettings())
    }).then(function (result) {
      button.disabled = false;
      button.textContent = original;
      if (!result.ok) {
        var body = result.body || {};
        toast(body.message || t("set.saveFail"), true);
        return;
      }
      state.settings = result.body.settings || state.settings;
      state.snapshot = result.body.snapshot || state.snapshot;
      if (result.body.guide) state.guide = result.body.guide;
      Array.prototype.forEach.call(document.querySelectorAll("[data-clear]"), function (box) {
        box.checked = false;
      });
      var msg = $("savedMsg");
      msg.hidden = false;
      setTimeout(function () { msg.hidden = true; }, 2600);
      fillSettings();
      renderStatus();
      renderGuide();
      renderPorts();
      renderNode();
      renderResources();
      renderAlerts();
      renderLinks();
      loadTimeline();
    }).catch(function () {
      button.disabled = false;
      button.textContent = original;
      toast(t("set.saveFail"), true);
    });
  }

  // ---------- wiring ----------
  function runCheck(button) {
    var original = button.textContent;
    button.disabled = true;
    button.textContent = t("action.checking");
    request("/api/check", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })
      .then(function (result) {
        button.disabled = false;
        button.textContent = original;
        if (result.ok && result.body.snapshot) {
          state.snapshot = result.body.snapshot;
          state.events = result.body.events || state.events;
          if (result.body.guide) state.guide = result.body.guide;
          renderStatus(); renderGuide(); renderPorts(); renderNode(); renderResources();
          renderUptimeStats(); renderEvents();
          loadTimeline();
        }
      })
      .catch(function () {
        button.disabled = false;
        button.textContent = original;
      });
  }

  function bind() {
    $("checkBtn").addEventListener("click", function () { runCheck(this); });
    $("guideRecheck").addEventListener("click", function () { runCheck(this); });
    $("guideToggle").addEventListener("click", function () {
      state.guideOpen = !state.guideOpen;
      applyGuideOpen();
    });
    $("guideCopy").addEventListener("click", copyGuide);

    $("settingsForm").addEventListener("submit", saveSettings);

    document.querySelectorAll("[data-test]").forEach(function (button) {
      button.addEventListener("click", function () {
        testChannel(button.getAttribute("data-test"), button);
      });
    });

    document.querySelectorAll(".upTabs [data-range]").forEach(function (button) {
      button.addEventListener("click", function () {
        state.range = button.getAttribute("data-range");
        document.querySelectorAll(".upTabs [data-range]").forEach(function (other) {
          other.classList.toggle("on", other === button);
        });
        loadTimeline();
      });
    });

    document.addEventListener("i18n:applied", function () {
      if (state.snapshot) {
        renderStatus(); renderGuide(); renderPorts(); renderNode(); renderResources();
        renderUptimeStats(); renderAlerts(); renderEvents(); renderLinks();
        if (state.guide && state.guide.needed) {
          // the guide text arrives localised from the server: refresh it in the new language
          loadStatus();
        }
      }
      drawTimeline();
    });

    window.addEventListener("resize", function () { drawTimeline(); });
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden) { loadStatus(); loadTimeline(); }
    });
  }

  function startPolling() {
    timers.push(setInterval(function () {
      if (!document.hidden) loadStatus();
    }, 10000));
    timers.push(setInterval(function () {
      if (!document.hidden) loadTimeline();
    }, 60000));
  }

  function boot() {
    I.init().then(function () {
      bind();
      loadStatus().then(function () { loadTimeline(); });
      startPolling();
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
