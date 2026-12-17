/* vivo TWS Companion for Windows — Frontend Controller */

const RING_CIRCUMFERENCE = 2 * Math.PI * 26; // 163.36
let currentState = null;
let packets = [];
let bleDevices = {};
let ws = null;
let toastTimer = null;

const $ = (id) => document.getElementById(id);

function showToast(msg, duration = 2600) {
  const t = $("toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add("hidden"), duration);
}

async function api(path, method = "GET", body = null) {
  const opts = { method, headers: {} };
  if (body !== null) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `HTTP ${res.status}`);
  }
  return data;
}

function setRing(ringEl, valEl, pct) {
  if (pct === null || pct === undefined || pct < 0 || pct > 100) {
    valEl.textContent = "--";
    ringEl.style.strokeDashoffset = RING_CIRCUMFERENCE;
    ringEl.style.stroke = "rgba(148,163,184,0.35)";
    return;
  }
  valEl.textContent = `${pct}%`;
  ringEl.style.strokeDashoffset = RING_CIRCUMFERENCE * (1 - pct / 100);
  if (pct <= 20) ringEl.style.stroke = "var(--red)";
  else if (pct <= 45) ringEl.style.stroke = "var(--amber)";
  else ringEl.style.stroke = "var(--green)";
}

function renderTags(container, tags) {
  container.innerHTML = "";
  for (const [text, cls] of tags) {
    const s = document.createElement("span");
    s.className = `mini-tag ${cls || ""}`;
    s.textContent = text;
    container.appendChild(s);
  }
}

function renderState(st) {
  currentState = st;
  const connected = Boolean(st && st.connected);

  // Connection pill & buttons
  const pill = $("connPill");
  if (!connected) {
    pill.textContent = "未連線";
    pill.className = "pill pill-idle";
  } else if (st.simulator) {
    pill.textContent = "模擬器模式";
    pill.className = "pill pill-sim";
  } else {
    pill.textContent = "已連線";
    pill.className = "pill pill-ok";
  }

  $("btnRefresh").disabled = !connected;
  $("btnDisconnect").classList.toggle("hidden", !connected);
  ["notConnBanner1", "notConnBanner2", "notConnBanner3"].forEach((id) => {
    $(id).classList.toggle("hidden", connected);
  });
  document.querySelectorAll(".control-group").forEach((el) => {
    el.classList.toggle("disabled", !connected);
  });

  // Hero Identity & Icons
  if (!connected) {
    $("modelTitle").textContent = "尚未連線耳機";
    $("deviceMeta").textContent = "請在「連線」分頁選擇已配對的 vivo/iQOO 耳機，或啟動模擬器體驗";
    $("fwStrip").classList.add("hidden");
    $("imgLeft").classList.add("hidden");
    $("imgRight").classList.add("hidden");
    $("fallbackLeft").classList.remove("hidden");
    $("fallbackRight").classList.remove("hidden");
  } else {
    $("modelTitle").textContent = st.device_name || st.model_name || "vivo TWS";
    const metaParts = [st.model_name, st.address, st.active_uuid].filter(Boolean);
    $("deviceMeta").textContent = metaParts.join(" · ");

    const icons = st.model_config && st.model_config.icons ? st.model_config.icons : {};
    if (icons.left) {
      $("imgLeft").src = icons.left;
      $("imgLeft").classList.remove("hidden");
      $("fallbackLeft").classList.add("hidden");
    } else {
      $("imgLeft").classList.add("hidden");
      $("fallbackLeft").classList.remove("hidden");
    }
    if (icons.right) {
      $("imgRight").src = icons.right;
      $("imgRight").classList.remove("hidden");
      $("fallbackRight").classList.add("hidden");
    } else {
      $("imgRight").classList.add("hidden");
      $("fallbackRight").classList.remove("hidden");
    }

    $("fwStrip").classList.remove("hidden");
    $("fwText").textContent = `FW L:${st.left_sw} R:${st.right_sw} Box:${st.box_sw}`;
    $("snText").textContent = st.serial_number ? `SN: ${st.serial_number}` : (st.api_version || "");
  }

  // Batteries & Status tags
  setRing($("ringL"), $("batValL"), connected ? st.left_battery : -1);
  setRing($("ringR"), $("batValR"), connected ? st.right_battery : -1);
  setRing($("ringBox"), $("batValBox"), connected ? st.box_battery : -1);

  if (connected) {
    const tagsL = [];
    if (st.left_charging) tagsL.push(["⚡ 充電中", "chg"]);
    if (st.left_in_ear) tagsL.push(["配戴中", ""]);
    else if (st.left_in_case) tagsL.push(["盒內", ""]);
    renderTags($("batTagsL"), tagsL);

    const tagsR = [];
    if (st.right_charging) tagsR.push(["⚡ 充電中", "chg"]);
    if (st.right_in_ear) tagsR.push(["配戴中", ""]);
    else if (st.right_in_case) tagsR.push(["盒內", ""]);
    renderTags($("batTagsR"), tagsR);

    const tagsB = [];
    if (st.box_charging) tagsB.push(["⚡ 充電中", "chg"]);
    renderTags($("batTagsBox"), tagsB);
  } else {
    renderTags($("batTagsL"), []);
    renderTags($("batTagsR"), []);
    renderTags($("batTagsBox"), []);
  }

  if (!connected) return;

  // Also refresh Audio Codec card on Connection tab from live connected state
  if (st.audio_codec) {
    renderAudioCodecCard({
      ...st.audio_codec,
      device_name: st.device_name || st.model_name || st.address,
    });
  }

  // Noise Control
  $("ancWarnBadge").classList.toggle("hidden", !st.noise_wear_both_warning);
  document.querySelectorAll("#segNoiseMode .seg-btn").forEach((b) => {
    b.classList.toggle("active", Number(b.dataset.mode) === st.noise_mode);
  });
  $("ancDepthBox").classList.toggle("hidden", st.noise_mode !== 0);
  $("transEffectBox").classList.toggle("hidden", st.noise_mode !== 2);
  document.querySelectorAll("#ancDepthChips .chip").forEach((c) => {
    c.classList.toggle("active", Number(c.dataset.depth) === st.anc_depth);
  });
  document.querySelectorAll("#transEffectChips .chip").forEach((c) => {
    c.classList.toggle("active", Number(c.dataset.trans) === st.transparent_effect);
  });
  $("chkWindNoise").checked = Boolean(st.wind_noise_reduction);

  // Audio & Gaming
  document.querySelectorAll("#eqChips .chip").forEach((c) => {
    c.classList.toggle("active", Number(c.dataset.eq) === st.audio_effect);
  });
  document.querySelectorAll("#segSpatial .seg-btn").forEach((b) => {
    b.classList.toggle("active", Number(b.dataset.spatial) === st.spatial_audio_switch);
  });
  $("chkGaming").checked = Boolean(st.low_latency_gaming);
  $("selHqCodec").value = String(st.hq_codec ?? 0);

  // Smart features
  $("chkWearMonitor").checked = Boolean(st.wear_monitor);
  $("chkAutoPlay").checked = Boolean(st.auto_play);
  $("chkHearing").checked = Boolean(st.hearing_protection);
  const ringBtn = $("btnRing");
  ringBtn.classList.toggle("ringing", Boolean(st.ringing));
  ringBtn.textContent = st.ringing ? "🔇 停止響鈴" : "🔔 尋找耳機響鈴";

  if (st.fit_test_status === 2) {
    const lbl = (v) => (v === 0 ? "貼合良好" : "建議調整耳塞");
    $("fitResultText").textContent = `貼合度結果 — 左耳：${lbl(st.fit_test_left)} ｜ 右耳：${lbl(st.fit_test_right)}`;
    $("fitResultText").classList.remove("hidden");
  } else if (st.fit_test_status === 3) {
    $("fitResultText").textContent = "正在進行貼合度檢測...";
    $("fitResultText").classList.remove("hidden");
  }

  // Gestures
  $("selDoubleL").value = String(st.double_click_left ?? 1);
  $("selDoubleR").value = String(st.double_click_right ?? 3);
  $("selLongL").value = String(st.long_press_left ?? 11);
  $("selLongR").value = String(st.long_press_right ?? 11);
  $("selTripleL").value = String(st.triple_press_left ?? 6);
  $("selTripleR").value = String(st.triple_press_right ?? 7);
  $("selVolumeSlide").value = String(st.volume_slide ?? 0);
  const qt = st.quick_touch_mask || 0;
  $("chkQtPlay").checked = Boolean(qt & 0x04);
  $("chkQtAnswer").checked = Boolean(qt & 0x02);
  $("chkQtReject").checked = Boolean(qt & 0x01);

  // Dual Connection
  $("chkDualEnable").checked = Boolean(st.dual_connection_enabled);
  renderDualDevices(st.dual_devices || []);
}

function renderDualDevices(list) {
  const el = $("dualDeviceList");
  if (!list.length) {
    el.innerHTML = '<div class="empty-hint">耳機尚未回報其他已配對裝置。</div>';
    return;
  }
  el.innerHTML = "";
  for (const d of list) {
    const row = document.createElement("div");
    row.className = "device-item";
    const left = document.createElement("div");
    left.innerHTML = `
      <div class="dev-name">
        ${escapeHtml(d.name || d.mac)}
        ${d.is_host ? '<span class="badge-vivo">本機 PC</span>' : ""}
        ${d.connected ? '<span class="badge-live">已連線</span>' : ""}
      </div>
      <div class="dev-sub">${escapeHtml(d.mac)}</div>
    `;
    row.appendChild(left);

    if (!d.is_host) {
      const btn = document.createElement("button");
      btn.className = d.connected ? "btn-ghost-sm" : "btn-secondary-sm";
      btn.textContent = d.connected ? "中斷" : "連線";
      btn.onclick = async () => {
        try {
          await api("/api/dual", "POST", { target_mac: d.mac, connect: !d.connected });
          showToast(d.connected ? `已送出中斷 ${d.name} 指令` : `正在連接 ${d.name}...`);
        } catch (err) {
          showToast(`操作失敗: ${err.message}`);
        }
      };
      row.appendChild(btn);
    }
    el.appendChild(row);
  }
}

function renderAudioCodecCard(info) {
  if (!info || !info.has_active_audio) {
    $("audioCodecDev").textContent = "目前沒有作用中的藍牙 A2DP 音訊輸出裝置";
    $("audioSourceBadge").textContent = "未偵測";
    $("audioSourceBadge").className = "badge-muted";
    $("codecNameVal").textContent = "--";
    $("codecBitrateVal").textContent = "--";
    $("codecFormatVal").textContent = "--";
    $("codecExtraRow").classList.add("hidden");
    return;
  }

  const devTitle = info.device_name || info.mac || "藍牙耳機";
  $("audioCodecDev").textContent = `${devTitle} · ${info.driver_name || "Bluetooth A2DP"}`;
  $("audioSourceBadge").textContent = info.codec_source || "A2DP";
  $("audioSourceBadge").className = info.codec_code >= 0 ? "badge-live" : "badge-vivo";

  $("codecNameVal").textContent = info.codec_name || "--";
  $("codecBitrateVal").textContent = info.bt_bitrate || "--";

  const fmtParts = [];
  if (info.format_display && info.format_display !== "--") fmtParts.push(info.format_display);
  if (info.pcm_bitrate_kbps) fmtParts.push(`PCM ${info.pcm_bitrate_kbps} kbps`);
  $("codecFormatVal").textContent = fmtParts.length ? fmtParts.join(" · ") : "--";

  const extra = [];
  if (info.supported_codecs && info.supported_codecs.length) {
    extra.push(`<span>耳機支援編碼：</span>` + info.supported_codecs.map((c) => `<span class="badge-vivo">${escapeHtml(c)}</span>`).join(" "));
  } else if (info.windows_aac_enabled !== null && info.windows_aac_enabled !== undefined) {
    extra.push(`<span>Windows A2DP AAC：${info.windows_aac_enabled ? "已啟用" : "已停用 (使用 SBC)"}</span>`);
  }
  if (extra.length) {
    $("codecExtraRow").innerHTML = extra.join(" ");
    $("codecExtraRow").classList.remove("hidden");
  } else {
    $("codecExtraRow").classList.add("hidden");
  }
}

function renderPairedDevices(list) {
  const el = $("pairedList");
  if (!list || !list.length) {
    el.innerHTML = '<div class="empty-hint">未在 Windows 中找到已配對的藍牙裝置，請先於「Windows 設定 → 藍牙」完成配對。</div>';
    return;
  }
  el.innerHTML = "";
  for (const d of list) {
    const row = document.createElement("div");
    row.className = `device-item ${d.is_vivo_tws ? "vivo" : ""}`;
    let codecHtml = "";
    if (d.audio_info && d.audio_info.has_active_audio) {
      const a = d.audio_info;
      const bits = [a.codec_name, a.bt_bitrate];
      if (a.sample_rate_hz) {
        const khz = (a.sample_rate_hz / 1000).toFixed(1).replace(/\.0$/, "");
        bits.push(`${khz}kHz/${a.bit_depth}bit`);
      }
      if (a.pcm_bitrate_kbps) bits.push(`PCM ${a.pcm_bitrate_kbps}kbps`);
      codecHtml = `<div class="dev-codec-line">♪ ${escapeHtml(bits.join(" · "))}</div>`;
    }
    row.innerHTML = `
      <div>
        <div class="dev-name">
          ${escapeHtml(d.name)}
          ${d.is_vivo_tws ? '<span class="badge-vivo">vivo TWS</span>' : ""}
          ${d.connected ? '<span class="badge-live">已連線</span>' : ""}
        </div>
        <div class="dev-sub">${escapeHtml(d.address)}${d.matched_model_name ? ` · ${escapeHtml(d.matched_model_name)}` : ""}</div>
        ${codecHtml}
      </div>
    `;
    const btn = document.createElement("button");
    btn.className = d.is_vivo_tws ? "btn-primary" : "btn-secondary-sm";
    btn.textContent = "連線";
    btn.onclick = async () => {
      btn.disabled = true;
      btn.textContent = "連線中...";
      try {
        const res = await api("/api/connect", "POST", { address: d.address, device_name: d.name });
        renderState(res.state);
        switchTab("control");
        showToast(`已連線至 ${d.name}`);
      } catch (err) {
        showToast(`連線失敗: ${err.message}`, 4000);
      } finally {
        btn.disabled = false;
        btn.textContent = "連線";
      }
    };
    row.appendChild(btn);
    el.appendChild(row);
  }
}

function renderBleList() {
  const el = $("bleList");
  const items = Object.values(bleDevices);
  if (!items.length) {
    el.innerHTML = '<div class="empty-hint">尚未收到 vivo BLE Fast Pair 廣播 (打開充電盒蓋即可偵測)。</div>';
    return;
  }
  el.innerHTML = "";
  for (const b of items) {
    const row = document.createElement("div");
    row.className = "device-item vivo";
    row.innerHTML = `
      <div>
        <div class="dev-name">
          ${escapeHtml(b.model_name || `Model #${b.model_id}`)}
          <span class="badge-vivo">${escapeHtml(b.uuid16)}</span>
        </div>
        <div class="dev-sub">
          ${escapeHtml(b.address)} · RSSI ${b.rssi} dBm ·
          L:${b.left_battery >= 0 ? b.left_battery + "%" : "--"}
          R:${b.right_battery >= 0 ? b.right_battery + "%" : "--"}
          盒:${b.box_battery >= 0 ? b.box_battery + "%" : "--"}
        </div>
      </div>
    `;
    el.appendChild(row);
  }
}

function renderPackets() {
  const el = $("packetLog");
  $("pktCount").textContent = `${packets.length} 筆`;
  el.innerHTML = "";
  for (const p of packets.slice(-120).reverse()) {
    const row = document.createElement("div");
    row.className = `pkt-row ${p.direction === "RX" ? "rx" : "tx"}`;
    const ts = new Date(p.timestamp * 1000).toTimeString().slice(0, 8);
    const ackTag = p.is_ack ? ` [ACK ${p.ack_status || ""}]` : "";
    row.innerHTML = `
      <div class="pkt-top">
        <span>${p.direction} ${escapeHtml(p.name)} (0x${p.opcode.toString(16).toUpperCase().padStart(4, "0")})${ackTag}</span>
        <span>${ts}</span>
      </div>
      <div class="pkt-hex">${escapeHtml(p.frame_hex)}</div>
    `;
    el.appendChild(row);
  }
}

function escapeHtml(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function switchTab(name) {
  document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${name}`));
}

function connectWs() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws`);
  ws.onmessage = (ev) => {
    try {
      const msg = JSON.parse(ev.data);
      if (msg.type === "state") renderState(msg.data);
      else if (msg.type === "packets_init") {
        packets = msg.data || [];
        renderPackets();
      } else if (msg.type === "packet") {
        packets.push(msg.data);
        if (packets.length > 250) packets.shift();
        renderPackets();
      } else if (msg.type === "ble") {
        bleDevices[msg.data.address] = msg.data;
        renderBleList();
      }
    } catch (_) {}
  };
  ws.onclose = () => setTimeout(connectWs, 2000);
}

async function scanDevices() {
  try {
    const data = await api("/api/devices");
    renderAudioCodecCard(data.active_audio);
    renderPairedDevices(data.paired);
    $("chkBleWatch").checked = Boolean(data.ble_running);
    for (const b of data.ble || []) bleDevices[b.address] = b;
    if ((data.ble || []).length) renderBleList();
  } catch (err) {
    showToast(`掃描裝置失敗: ${err.message}`);
  }
}

async function loadModels() {
  try {
    const data = await api("/api/models");
    const sel = $("simModelSelect");
    sel.innerHTML = "";
    for (const m of data.models || []) {
      const opt = document.createElement("option");
      opt.value = String(m.model);
      opt.textContent = `${m.name} (ID ${m.model})`;
      if (m.model === 128) opt.selected = true;
      sel.appendChild(opt);
    }
  } catch (_) {}
}

function bindEvents() {
  // Tabs
  document.querySelectorAll(".tab-btn").forEach((b) => {
    b.onclick = () => switchTab(b.dataset.tab);
  });

  // Theme toggle
  $("btnTheme").onclick = () => {
    const cur = document.documentElement.getAttribute("data-theme");
    document.documentElement.setAttribute("data-theme", cur === "dark" ? "light" : "dark");
  };

  $("btnScan").onclick = scanDevices;

  $("btnRefresh").onclick = async () => {
    try {
      const res = await api("/api/refresh", "POST");
      renderState(res.state);
      showToast("已重新整理耳機狀態");
    } catch (err) {
      showToast(err.message);
    }
  };

  $("btnDisconnect").onclick = async () => {
    await api("/api/disconnect", "POST");
    showToast("已中斷連線");
  };

  $("btnManualConnect").onclick = async () => {
    const mac = $("manualMac").value.trim();
    const ch = $("manualChannel").value.trim();
    if (!mac) return showToast("請輸入藍牙 MAC 位址");
    try {
      const res = await api("/api/connect", "POST", {
        address: mac,
        explicit_channel: ch ? Number(ch) : null,
      });
      renderState(res.state);
      switchTab("control");
      showToast("RFCOMM 連線成功");
    } catch (err) {
      showToast(`連線失敗: ${err.message}`, 4000);
    }
  };

  $("btnSimConnect").onclick = async () => {
    const mid = Number($("simModelSelect").value || 128);
    const label = $("simModelSelect").selectedOptions[0]?.textContent.split(" (ID")[0] || "vivo TWS";
    try {
      const res = await api("/api/connect", "POST", {
        simulator: true,
        simulator_model_id: mid,
        device_name: label,
      });
      renderState(res.state);
      switchTab("control");
      showToast(`已啟動 ${label} 模擬器`);
    } catch (err) {
      showToast(err.message);
    }
  };

  $("chkBleWatch").onchange = async (e) => {
    try {
      const res = await api("/api/ble", "POST", { enabled: e.target.checked });
      if (!res.ok && res.error) {
        e.target.checked = false;
        showToast(res.error, 4000);
      } else {
        showToast(e.target.checked ? "已開啟 BLE Fast Pair 廣播監聽" : "已停止 BLE 監聽");
      }
    } catch (err) {
      e.target.checked = false;
      showToast(err.message);
    }
  };

  // Also refresh Audio Codec card on Connection tab from live connected state
  if (st.audio_codec) {
    renderAudioCodecCard({
      ...st.audio_codec,
      device_name: st.device_name || st.model_name || st.address,
    });
  }

  // Noise Control
  document.querySelectorAll("#segNoiseMode .seg-btn").forEach((b) => {
    b.onclick = async () => {
      try {
        const res = await api("/api/noise", "POST", { mode: Number(b.dataset.mode) });
        renderState(res.state);
      } catch (err) { showToast(err.message); }
    };
  });
  document.querySelectorAll("#ancDepthChips .chip").forEach((c) => {
    c.onclick = async () => {
      try {
        const res = await api("/api/noise", "POST", { mode: 0, depth: Number(c.dataset.depth) });
        renderState(res.state);
      } catch (err) { showToast(err.message); }
    };
  });
  document.querySelectorAll("#transEffectChips .chip").forEach((c) => {
    c.onclick = async () => {
      try {
        const res = await api("/api/noise", "POST", { mode: 2, transparent_effect: Number(c.dataset.trans) });
        renderState(res.state);
      } catch (err) { showToast(err.message); }
    };
  });
  $("chkWindNoise").onchange = (e) => api("/api/audio", "POST", { wind_noise_reduction: e.target.checked }).catch((err) => showToast(err.message));

  // Audio & Gaming
  document.querySelectorAll("#eqChips .chip").forEach((c) => {
    c.onclick = () => api("/api/audio", "POST", { audio_effect: Number(c.dataset.eq) }).catch((err) => showToast(err.message));
  });
  document.querySelectorAll("#segSpatial .seg-btn").forEach((b) => {
    b.onclick = () => api("/api/audio", "POST", { spatial_audio_switch: Number(b.dataset.spatial) }).catch((err) => showToast(err.message));
  });
  $("chkGaming").onchange = (e) => api("/api/audio", "POST", { low_latency_gaming: e.target.checked }).catch((err) => showToast(err.message));
  $("selHqCodec").onchange = (e) => api("/api/audio", "POST", { hq_codec: Number(e.target.value) }).catch((err) => showToast(err.message));

  // Smart
  $("chkWearMonitor").onchange = (e) => api("/api/smart", "POST", { wear_monitor: e.target.checked }).catch((err) => showToast(err.message));
  $("chkAutoPlay").onchange = (e) => api("/api/smart", "POST", { auto_play: e.target.checked }).catch((err) => showToast(err.message));
  $("chkHearing").onchange = (e) => api("/api/smart", "POST", { hearing_protection: e.target.checked }).catch((err) => showToast(err.message));
  $("btnRing").onclick = async () => {
    const next = !(currentState && currentState.ringing);
    try {
      await api("/api/smart", "POST", { ring: next });
      showToast(next ? "耳機響鈴中..." : "已停止響鈴");
    } catch (err) { showToast(err.message); }
  };
  $("btnFitTest").onclick = async () => {
    try {
      await api("/api/smart", "POST", { fit_test: true });
      showToast("已開始貼合度檢測");
    } catch (err) { showToast(err.message); }
  };
  $("btnSyncTime").onclick = async () => {
    try {
      await api("/api/smart", "POST", { sync_time: true });
      showToast("已同步 Windows 系統時間至耳機");
    } catch (err) { showToast(err.message); }
  };
  $("btnRename").onclick = async () => {
    const val = $("renameInput").value.trim();
    if (!val) return showToast("請輸入新的名稱");
    try {
      await api("/api/smart", "POST", { rename: val });
      showToast(`耳機已重新命名為「${val}」`);
    } catch (err) { showToast(err.message); }
  };

  // Gestures
  $("selDoubleL").onchange = (e) => api("/api/gestures", "POST", { double_click_side: "left", double_click_action: Number(e.target.value) }).catch((err) => showToast(err.message));
  $("selDoubleR").onchange = (e) => api("/api/gestures", "POST", { double_click_side: "right", double_click_action: Number(e.target.value) }).catch((err) => showToast(err.message));
  const sendLong = () => api("/api/gestures", "POST", { long_press_left: Number($("selLongL").value), long_press_right: Number($("selLongR").value) }).catch((err) => showToast(err.message));
  $("selLongL").onchange = sendLong;
  $("selLongR").onchange = sendLong;
  const sendTriple = () => api("/api/gestures", "POST", { triple_press_left: Number($("selTripleL").value), triple_press_right: Number($("selTripleR").value) }).catch((err) => showToast(err.message));
  $("selTripleL").onchange = sendTriple;
  $("selTripleR").onchange = sendTriple;
  $("selVolumeSlide").onchange = (e) => api("/api/gestures", "POST", { volume_slide: Number(e.target.value) }).catch((err) => showToast(err.message));
  const sendQt = () => {
    let mask = 0;
    if ($("chkQtPlay").checked) mask |= 0x04;
    if ($("chkQtAnswer").checked) mask |= 0x02;
    if ($("chkQtReject").checked) mask |= 0x01;
    api("/api/gestures", "POST", { quick_touch_mask: mask }).catch((err) => showToast(err.message));
  };
  $("chkQtPlay").onchange = sendQt;
  $("chkQtAnswer").onchange = sendQt;
  $("chkQtReject").onchange = sendQt;

  // Dual Connection
  $("chkDualEnable").onchange = (e) => api("/api/dual", "POST", { enable: e.target.checked }).catch((err) => showToast(err.message));

  // Console Raw Sender
  $("btnSendRaw").onclick = async () => {
    try {
      const vid = parseInt($("rawVendor").value.trim(), 16) || 0x001B;
      const cid = parseInt($("rawCmd").value.trim(), 16);
      if (Number.isNaN(cid)) return showToast("請輸入有效十六進位指令碼");
      const res = await api("/api/raw", "POST", {
        vendor_id: vid,
        command_id: cid,
        payload_hex: $("rawPayload").value.trim(),
        use_checksum: $("rawCsum").checked,
      });
      showToast(res.ack ? `收到 ACK (${res.ack.status})` : "無回應 (逾時)");
    } catch (err) {
      showToast(`傳送失敗: ${err.message}`);
    }
  };
  $("btnClearLog").onclick = async () => {
    await api("/api/packets", "DELETE");
    packets = [];
    renderPackets();
  };
}

async function init() {
  bindEvents();
  connectWs();
  await Promise.all([loadModels(), scanDevices()]);
  try {
    const st = await api("/api/state");
    renderState(st);
    if (st.connected) switchTab("control");
  } catch (_) {}
}

init();
