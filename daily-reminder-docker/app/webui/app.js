/* daily-reminder 管理台前端 */
(function () {
  "use strict";

  var $ = function (sel) { return document.querySelector(sel); };
  var $$ = function (sel) { return Array.prototype.slice.call(document.querySelectorAll(sel)); };

  var state = {
    config: null,
    statusTimer: null,
    sending: false,
    holidays: null,
    hYear: null
  };

  /* ---------------- 基础工具 ---------------- */

  function api(path, options) {
    options = options || {};
    var init = {
      method: options.method || "GET",
      headers: { "X-Requested-With": "daily-reminder" },
      credentials: "same-origin"
    };
    if (options.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(options.body);
    }
    return fetch(path, init).then(function (res) {
      return res.json().catch(function () { return { ok: false, error: "返回内容不是合法 JSON" }; })
        .then(function (data) {
          if (!res.ok || data.ok === false) {
            var err = new Error(data.error || ("请求失败 (" + res.status + ")"));
            err.status = res.status;
            throw err;
          }
          return data.data;
        });
    });
  }

  var toastTimer = null;
  function toast(message, kind) {
    var el = $("#toast");
    el.textContent = message;
    el.className = "toast" + (kind ? " " + kind : "");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.classList.add("hidden"); }, 3200);
  }

  function setConn(text, kind) {
    var el = $("#conn");
    el.textContent = text;
    el.className = "pill" + (kind ? " " + kind : "");
  }

  /* ---------------- 登录 / 登出 ---------------- */

  function showLogin() {
    $("#login").classList.remove("hidden");
    $("#app").classList.add("hidden");
    if (state.statusTimer) { clearInterval(state.statusTimer); state.statusTimer = null; }
  }

  function showApp(needPasswordChange) {
    $("#login").classList.add("hidden");
    $("#app").classList.remove("hidden");
    $("#warn-banner").classList.toggle("hidden", !needPasswordChange);
    loadStatus();
    loadConfig();
    if (state.statusTimer) clearInterval(state.statusTimer);
    state.statusTimer = setInterval(loadStatus, 10000);
  }

  $("#login-form").addEventListener("submit", function (e) {
    e.preventDefault();
    $("#login-error").textContent = "";
    api("/api/login", { method: "POST", body: { password: $("#password").value } })
      .then(function (data) {
        $("#password").value = "";
        showApp(!!data.need_password_change);
        toast("登录成功", "ok");
      })
      .catch(function (err) {
        $("#login-error").textContent = err.message;
      });
  });

  $("#logout").addEventListener("click", function () {
    api("/api/logout", { method: "POST", body: {} })
      .catch(function () { /* 即使失败也退回登录页 */ })
      .then(function () { showLogin(); });
  });

  /* ---------------- 标签页 ---------------- */

  $$(".tab").forEach(function (tab) {
    tab.addEventListener("click", function () {
      $$(".tab").forEach(function (t) { t.classList.remove("active"); });
      $$(".tab-panel").forEach(function (p) { p.classList.remove("active"); });
      tab.classList.add("active");
      $("#tab-" + tab.dataset.tab).classList.add("active");
      if (tab.dataset.tab === "holidays" && !state.holidays) loadHolidays();
    });
  });

  $("#btn-goto-password").addEventListener("click", function () {
    var tab = document.querySelector('.tab[data-tab="config"]');
    if (tab) tab.click();
    var field = $("#new-password");
    if (field) {
      field.focus();
      field.scrollIntoView({ block: "center" });
    }
  });

  /* ---------------- 状态 ---------------- */

  function kvRow(name, value) {
    return "<tr><th>" + name + "</th><td>" + escapeHtml(value) + "</td></tr>";
  }

  function escapeHtml(text) {
    return String(text === undefined || text === null ? "" : text)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  function loadStatus() {
    return api("/api/status").then(function (s) {
      setConn("运行中", "ok");

      $("#s-scheduler").textContent = s.scheduler_enabled ? "已启用" : "已暂停";
      $("#s-scheduler-sub").textContent = s.scheduler_enabled
        ? "每日 " + s.send_time + " 自动推送"
        : "已暂停自动推送，仍可手动触发";

      $("#s-next").textContent = s.next_send_time || "—";
      $("#s-next-sub").textContent = s.scheduler_enabled ? "下一个工作日 " + s.send_time : "定时推送已暂停";

      $("#s-today").textContent = s.is_workday ? "工作日" : "非工作日";
      $("#s-today-sub").textContent = s.today || "";

      $("#s-cities").textContent = (s.cities || []).join("、") || "—";
      $("#s-platforms").textContent = "平台：" + ((s.active_bots || []).join("、") || "未启用");

      var last = s.last_send || {};
      $("#s-last-time").textContent = last.time ? (last.time + "  ·  " + (last.source || "")) : "暂无记录";
      $("#s-last-detail").textContent = last.time
        ? ((last.success ? "✅ 成功" : "❌ 失败") + " · " + (last.detail || ""))
        : "日志中还没有推送记录";

      $("#s-kv").innerHTML =
        kvRow("进程状态", s.running ? "运行中" : "已停止") +
        kvRow("正在推送", s.sending_now ? "是" : "否") +
        kvRow("推送时刻", s.send_time) +
        kvRow("启用平台", (s.enabled_platforms || []).join("、") || "—") +
        kvRow("配置可写", s.config_writable ? "是" : "否（无法在线保存）") +
        kvRow("管理端口", s.web_port);

      if (state.sending && !s.sending_now) {
        state.sending = false;
        $("#btn-send").disabled = false;
      }
    }).catch(function (err) {
      if (err.status === 401) { showLogin(); return; }
      setConn("连接异常", "err");
    });
  }

  /* ---------------- 手动推送 ---------------- */

  $("#btn-send").addEventListener("click", function () {
    var btn = this;
    btn.disabled = true;
    state.sending = true;
    api("/api/send", { method: "POST", body: {} })
      .then(function () {
        toast("已触发推送，稍后刷新查看结果", "ok");
      })
      .catch(function (err) {
        toast(err.message, "err");
      })
      .then(function () {
        btn.disabled = false;
        setTimeout(loadStatus, 2000);
      });
  });

  /* ---------------- 配置 ---------------- */

  function renderCities(cities) {
    var box = $("#city-list");
    box.innerHTML = "";
    (cities || []).forEach(function (city) { addCityRow(city.name || "", city.code || ""); });
    if (!cities || !cities.length) addCityRow("", "");
  }

  function addCityRow(name, code) {
    var box = $("#city-list");
    var row = document.createElement("div");
    row.className = "city-row";
    row.innerHTML =
      '<input class="city-name" placeholder="城市名，如 上海" value="' + escapeHtml(name) + '">' +
      '<input class="city-code" placeholder="高德 adcode，如 310000" value="' + escapeHtml(code) + '">' +
      '<button type="button" title="删除">×</button>';
    row.querySelector("button").addEventListener("click", function () { row.remove(); });
    box.appendChild(row);
  }

  $("#btn-add-city").addEventListener("click", function () { addCityRow("", ""); });

  function loadConfig() {
    return api("/api/config").then(function (cfg) {
      state.config = cfg;
      renderCities(cfg.cities);

      $$('input[name="platform"]').forEach(function (box) {
        box.checked = (cfg.enabled_platforms || []).indexOf(box.value) >= 0;
      });

      $$("[data-key]").forEach(function (input) {
        var value = cfg[input.dataset.key];
        input.value = (value === undefined || value === null) ? "" : value;
      });

      $("#sched-enabled").checked = !!cfg.scheduler_enabled;
      $("#sched-time").value = cfg.send_time || "09:00";
      $("#sched-state").textContent = cfg.scheduler_enabled ? "当前状态：已启用" : "当前状态：已暂停";
    }).catch(function (err) {
      if (err.status === 401) showLogin();
      else toast("配置加载失败：" + err.message, "err");
    });
  }

  $("#btn-reload-config").addEventListener("click", function () {
    loadConfig();
    toast("已放弃修改");
  });

  function collectConfig() {
    var payload = {
      cities: [],
      enabled_platforms: [],
      scheduler_enabled: $("#sched-enabled").checked,
      send_time: $("#sched-time").value
    };

    $$(".city-row").forEach(function (row) {
      var name = row.querySelector(".city-name").value.trim();
      var code = row.querySelector(".city-code").value.trim();
      if (name || code) payload.cities.push({ name: name, code: code });
    });

    $$('input[name="platform"]').forEach(function (box) {
      if (box.checked) payload.enabled_platforms.push(box.value);
    });

    $$("[data-key]").forEach(function (input) {
      payload[input.dataset.key] = input.value;
    });

    var pwd = $("#new-password").value.trim();
    if (pwd) payload.web_password = pwd;

    return payload;
  }

  $("#btn-save-config").addEventListener("click", function () {
    var btn = this;
    btn.disabled = true;
    api("/api/config", { method: "PUT", body: collectConfig() })
      .then(function () {
        toast("配置已保存并生效", "ok");
        $("#new-password").value = "";
        $("#warn-banner").classList.add("hidden");
        loadConfig();
        loadStatus();
      })
      .catch(function (err) { toast(err.message, "err"); })
      .then(function () { btn.disabled = false; });
  });

  /* ---------------- 定时任务 ---------------- */

  $("#sched-enabled").addEventListener("change", function () {
    var enabled = this.checked;
    api("/api/scheduler", { method: "POST", body: { enabled: enabled } })
      .then(function () {
        $("#sched-state").textContent = enabled ? "当前状态：已启用" : "当前状态：已暂停";
        toast(enabled ? "定时推送已启用" : "定时推送已暂停", "ok");
        loadStatus();
      })
      .catch(function (err) {
        toast(err.message, "err");
        this.checked = !enabled;
      });
  });

  $("#btn-save-sched").addEventListener("click", function () {
    var btn = this;
    btn.disabled = true;
    var payload = collectConfig();
    api("/api/config", { method: "PUT", body: payload })
      .then(function () {
        toast("调度设置已保存，立即生效", "ok");
        loadStatus();
      })
      .catch(function (err) { toast(err.message, "err"); })
      .then(function () { btn.disabled = false; });
  });

  /* ---------------- 节假日表 ---------------- */

  function dayCount(start, end) {
    if (!start) return 0;
    var s = new Date(start + "T00:00:00");
    var e = new Date((end || start) + "T00:00:00");
    if (isNaN(s.getTime()) || isNaN(e.getTime())) return 0;
    return Math.round((e - s) / 86400000) + 1;
  }

  function loadHolidays() {
    return api("/api/holidays").then(function (d) {
      state.holidays = d;
      var current = String(new Date().getFullYear());
      if (!state.hYear || d.years.indexOf(state.hYear) < 0) {
        state.hYear = d.years.indexOf(current) >= 0 ? current : d.years[0];
      }
      renderHolidays();
    }).catch(function (err) {
      if (err.status === 401) showLogin();
      else toast("节假日表加载失败：" + err.message, "err");
    });
  }

  function renderHolidays() {
    var d = state.holidays;
    if (!d) return;
    $("#h-source").textContent = d.source === "config"
      ? "自定义（在 Web 中编辑，已覆盖内置表）"
      : "内置表（默认数据）";

    var years = d.years.slice();
    var current = String(new Date().getFullYear());
    if (years.indexOf(current) < 0) years.push(current);
    years.sort();
    if (years.indexOf(state.hYear) < 0) state.hYear = years[0];

    var tabs = $("#h-years");
    tabs.innerHTML = "";
    years.forEach(function (year) {
      var chip = document.createElement("button");
      chip.type = "button";
      chip.className = "year-chip" + (year === state.hYear ? " active" : "");
      chip.textContent = year;
      chip.addEventListener("click", function () {
        collectCurrentYear();
        state.hYear = year;
        renderHolidays();
      });
      tabs.appendChild(chip);
    });

    renderHolidayRows();
    renderWorkdays();
  }

  function renderHolidayRows() {
    var box = $("#h-holidays");
    box.innerHTML = "";
    var list = (state.holidays.holidays[state.hYear] || {});

    Object.keys(list).forEach(function (name) {
      var spec = list[name];
      var row = document.createElement("div");
      row.className = "h-row";

      var nameInput = document.createElement("input");
      nameInput.className = "h-name";
      nameInput.value = name;
      nameInput.placeholder = "节日名称";

      var startInput = document.createElement("input");
      startInput.type = "date";
      startInput.className = "h-start";
      startInput.value = spec.start || "";

      var endInput = document.createElement("input");
      endInput.type = "date";
      endInput.className = "h-end";
      endInput.value = spec.end || spec.start || "";

      var days = document.createElement("span");
      days.className = "h-days";
      days.textContent = dayCount(startInput.value, endInput.value) + " 天";

      var del = document.createElement("button");
      del.type = "button";
      del.className = "h-del";
      del.textContent = "×";
      del.title = "删除";
      del.addEventListener("click", function () { row.remove(); });

      function refreshDays() {
        days.textContent = dayCount(startInput.value, endInput.value) + " 天";
      }
      startInput.addEventListener("change", refreshDays);
      endInput.addEventListener("change", refreshDays);

      row.appendChild(nameInput);
      row.appendChild(startInput);
      row.appendChild(endInput);
      row.appendChild(days);
      row.appendChild(del);
      box.appendChild(row);
    });

    if (!box.children.length) {
      var empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = "该年份还没有法定节假日，点右上角「添加节日」。";
      box.appendChild(empty);
    }
  }

  function renderWorkdays() {
    var box = $("#h-workdays");
    box.innerHTML = "";
    (state.holidays.workdays[state.hYear] || []).forEach(function (item) {
      box.appendChild(buildChip(item));
    });
    if (!box.children.length) {
      var empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = "该年份没有补班日。";
      box.appendChild(empty);
    }
  }

  function buildChip(value) {
    var chip = document.createElement("span");
    chip.className = "chip";
    chip.dataset.date = value;
    var text = document.createElement("span");
    text.textContent = value;
    var del = document.createElement("button");
    del.type = "button";
    del.textContent = "×";
    del.title = "移除";
    del.addEventListener("click", function () { chip.remove(); });
    chip.appendChild(text);
    chip.appendChild(del);
    return chip;
  }

  function collectCurrentYear() {
    if (!state.holidays) return;
    var holidays = {};
    $$("#h-holidays .h-row").forEach(function (row) {
      var name = row.querySelector(".h-name").value.trim();
      var start = row.querySelector(".h-start").value;
      var end = row.querySelector(".h-end").value || start;
      if (!name || !start) return;
      holidays[name] = { start: start, end: end };
    });
    var workdays = [];
    $$("#h-workdays .chip").forEach(function (chip) {
      workdays.push(chip.dataset.date);
    });
    state.holidays.holidays[state.hYear] = holidays;
    state.holidays.workdays[state.hYear] = workdays;
  }

  function collectAll() {
    collectCurrentYear();
    var payload = {
      holidays: JSON.parse(JSON.stringify(state.holidays.holidays || {})),
      workdays: JSON.parse(JSON.stringify(state.holidays.workdays || {}))
    };
    Object.keys(payload.holidays).forEach(function (y) {
      if (!Object.keys(payload.holidays[y]).length) delete payload.holidays[y];
    });
    Object.keys(payload.workdays).forEach(function (y) {
      if (!payload.workdays[y].length) delete payload.workdays[y];
    });
    return payload;
  }

  $("#btn-add-holiday").addEventListener("click", function () {
    if (!state.holidays) return;
    if (!state.holidays.holidays[state.hYear]) state.holidays.holidays[state.hYear] = {};
    state.holidays.holidays[state.hYear]["新节日"] = { start: "", end: "" };
    renderHolidayRows();
    var rows = $$("#h-holidays .h-row");
    var last = rows[rows.length - 1];
    if (last) last.querySelector(".h-name").focus();
  });

  $("#btn-add-workday").addEventListener("click", function () {
    if (!state.holidays) return;
    var value = $("#h-workday-input").value;
    if (!value) { toast("先选一个日期", "err"); return; }
    if (!state.holidays.workdays[state.hYear]) state.holidays.workdays[state.hYear] = [];
    var list = state.holidays.workdays[state.hYear];
    if (list.indexOf(value) >= 0) { toast("该日期已在补班日列表里", "err"); return; }
    list.push(value);
    list.sort();
    $("#h-workday-input").value = "";
    renderWorkdays();
  });

  $("#btn-add-year").addEventListener("click", function () {
    var raw = $("#h-new-year").value.trim();
    if (!/^\d{4}$/.test(raw)) { toast("请输入四位年份", "err"); return; }
    if (!state.holidays) return;
    if (!state.holidays.holidays[raw]) state.holidays.holidays[raw] = {};
    if (!state.holidays.workdays[raw]) state.holidays.workdays[raw] = [];
    $("#h-new-year").value = "";
    collectCurrentYear();
    state.hYear = raw;
    renderHolidays();
    toast("已添加 " + raw + " 年，填完记得保存");
  });

  $("#btn-save-holidays").addEventListener("click", function () {
    var btn = this;
    btn.disabled = true;
    api("/api/holidays", { method: "PUT", body: collectAll() })
      .then(function (d) {
        state.holidays = d;
        state.hYear = null;
        renderHolidays();
        toast("节假日表已保存并生效", "ok");
        loadStatus();
      })
      .catch(function (err) { toast(err.message, "err"); })
      .then(function () { btn.disabled = false; });
  });

  $("#btn-reload-holidays").addEventListener("click", function () {
    loadHolidays();
    toast("已放弃修改");
  });

  var resetArmed = false;
  $("#btn-reset-holidays").addEventListener("click", function () {
    var btn = this;
    if (!resetArmed) {
      resetArmed = true;
      btn.textContent = "再点一次确认恢复";
      btn.classList.add("danger");
      setTimeout(function () {
        resetArmed = false;
        btn.textContent = "恢复内置表";
        btn.classList.remove("danger");
      }, 4000);
      return;
    }
    resetArmed = false;
    btn.textContent = "恢复内置表";
    btn.classList.remove("danger");
    api("/api/holidays", { method: "PUT", body: { reset: true } })
      .then(function (d) {
        state.holidays = d;
        state.hYear = null;
        renderHolidays();
        toast("已恢复内置节假日表", "ok");
        loadStatus();
      })
      .catch(function (err) { toast(err.message, "err"); });
  });

  /* ---------------- 启动 ---------------- */

  api("/api/session").then(function (s) {
    if (s.authenticated) showApp(!!s.need_password_change);
    else showLogin();
  }).catch(function () { showLogin(); });
})();
