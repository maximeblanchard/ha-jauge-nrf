class JaugeNrfPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._gauges = [];
    this._selectedId = null;
    this._draft = null;
    this._toast = "";
    this._toastTimer = null;
    this._pollTimer = null;
    this._previewAngle = null;
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) {
      this._load();
      this._pollTimer = setInterval(() => this._refreshLiveOnly(), 4000);
    }
  }

  disconnectedCallback() {
    if (this._pollTimer) clearInterval(this._pollTimer);
  }

  async _load(keepDraft = false) {
    if (!this._hass) return;
    try {
      const res = await this._hass.callWS({ type: "jauge_nrf/list" });
      this._gauges = res.gauges || [];
      if (!this._selectedId && this._gauges.length > 0) {
        const params = new URLSearchParams(window.location.search);
        const wanted = params.get("entry");
        const match = wanted && this._gauges.find((x) => x.entry_id === wanted);
        this._selectedId = match ? match.entry_id : this._gauges[0].entry_id;
      }
      const g = this._current();
      if (g && !keepDraft) {
        this._resetDraft(g);
      }
      this._render();
    } catch (e) {
      console.error("jauge_nrf load error", e);
    }
  }

  async _refreshLiveOnly() {
    if (!this._hass) return;
    try {
      const res = await this._hass.callWS({ type: "jauge_nrf/list" });
      this._gauges = res.gauges || [];
      this._updateLiveBadges();
    } catch (_) {}
  }

  _current() {
    return this._gauges.find((x) => x.entry_id === this._selectedId) || this._gauges[0] || null;
  }

  _resetDraft(g) {
    this._draft = {
      entry_id: g.entry_id,
      ldr_threshold: g.ldr_threshold,
      min_delta: g.min_delta,
      battery_capacity_mah: g.battery_capacity_mah,
      buzzer_low_enabled: !!g.buzzer_low_enabled,
      buzzer_low_threshold: g.buzzer_low_threshold ?? 100,
      buzzer_high_enabled: !!g.buzzer_high_enabled,
      buzzer_high_threshold: g.buzzer_high_threshold ?? 5000,
      points: (g.points || []).map((p) => ({ value: p.value, angle: p.angle })),
    };
    this._previewAngle = g.target_angle ?? 90;
  }

  _showToast(msg) {
    this._toast = msg;
    const el = this.shadowRoot.getElementById("toast");
    if (el) {
      el.textContent = msg;
      el.classList.add("show");
      clearTimeout(this._toastTimer);
      this._toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
    }
  }

  async _save() {
    if (!this._draft || this._draft.points.length < 2) {
      this._showToast("Ajoute au moins 2 points avant d'enregistrer");
      return;
    }
    const sorted = [...this._draft.points]
      .map((p) => ({ value: Number(p.value), angle: Math.max(0, Math.min(180, Math.round(Number(p.angle)))) }))
      .sort((a, b) => a.value - b.value);
    this._draft.points = sorted;
    try {
      await this._hass.callWS({
        type: "jauge_nrf/save",
        entry_id: this._draft.entry_id,
        points: sorted,
        ldr_threshold: Number(this._draft.ldr_threshold),
        min_delta: Number(this._draft.min_delta),
        battery_capacity_mah: Number(this._draft.battery_capacity_mah),
        buzzer_low_enabled: !!this._draft.buzzer_low_enabled,
        buzzer_low_threshold: Number(this._draft.buzzer_low_threshold),
        buzzer_high_enabled: !!this._draft.buzzer_high_enabled,
        buzzer_high_threshold: Number(this._draft.buzzer_high_threshold),
      });
      this._showToast("✅ Configuration enregistrée");
      setTimeout(() => this._load(false), 600);
    } catch (e) {
      this._showToast("Erreur d'enregistrement : " + (e.message || e));
    }
  }

  async _testServo(angle) {
    const g = this._current();
    if (!g) return;
    this._previewAngle = Number(angle);
    this._updateNeedle(this._previewAngle);
    try {
      await this._hass.callWS({ type: "jauge_nrf/test_servo", entry_id: g.entry_id, angle: Number(angle) });
      this._showToast(`🎯 Test servo → ${Math.round(angle)}°`);
    } catch (_) {
      this._showToast("Erreur test servo");
    }
  }

  async _testBuzzer() {
    const g = this._current();
    if (!g) return;
    try {
      await this._hass.callWS({ type: "jauge_nrf/test_buzzer", entry_id: g.entry_id });
      this._showToast("🔔 Bip buzzer 500 ms envoyé");
    } catch (_) {
      this._showToast("Erreur test buzzer");
    }
  }

  async _forceSync() {
    const g = this._current();
    if (!g) return;
    await this._hass.callWS({ type: "jauge_nrf/force_sync", entry_id: g.entry_id });
    this._showToast("🔄 Synchro forcée");
    setTimeout(() => this._refreshLiveOnly(), 600);
  }

  async _toggleEnabled() {
    const g = this._current();
    if (!g) return;
    await this._hass.callWS({ type: "jauge_nrf/set_enabled", entry_id: g.entry_id, enabled: !g.enabled });
    await this._load(true);
  }

  async _refreshLdrLive() {
    const g = this._current();
    if (!g) return;
    try {
      await this._hass.callWS({ type: "jauge_nrf/refresh_sensors", entry_id: g.entry_id });
      this._showToast("☀️ Lecture LDR + batterie demandée (≤ 5,5 s)...");
      setTimeout(() => this._refreshLiveOnly(), 3000);
      setTimeout(() => this._refreshLiveOnly(), 6500);
    } catch (_) {
      this._showToast("Erreur lecture LDR");
    }
  }

  _interpDraft(val) {
    const pts = [...(this._draft?.points || [])]
      .map((p) => ({ value: Number(p.value), angle: Number(p.angle) }))
      .sort((a, b) => a.value - b.value);
    if (!pts.length) return 90;
    if (val <= pts[0].value) return Math.round(Math.max(0, Math.min(180, pts[0].angle)));
    if (val >= pts[pts.length - 1].value) return Math.round(Math.max(0, Math.min(180, pts[pts.length - 1].angle)));
    for (let i = 0; i < pts.length - 1; i++) {
      const a = pts[i], b = pts[i + 1];
      if (val >= a.value && val <= b.value) {
        const ang = b.value === a.value ? b.angle : a.angle + ((val - a.value) * (b.angle - a.angle)) / (b.value - a.value);
        return Math.round(Math.max(0, Math.min(180, ang)));
      }
    }
    return 90;
  }

  _updateNeedle(angle) {
    const needle = this.shadowRoot.getElementById("svg-needle");
    const lbl = this.shadowRoot.getElementById("svg-angle-lbl");
    const clamped = Math.max(0, Math.min(180, Number(angle ?? 90)));
    // 0° -> left (-90°), 90° -> up (0°), 180° -> right (+90°)
    const rot = clamped - 90;
    if (needle) needle.setAttribute("transform", `rotate(${rot} 128 164)`);
    if (lbl) lbl.textContent = `${Math.round(clamped)}°`;
  }

  _updateLiveBadges() {
    const g = this._current();
    if (!g) return;
    const set = (id, v) => {
      const el = this.shadowRoot.getElementById(id);
      if (el) el.textContent = v;
    };
    set("stat-src", g.source_value ?? "—");
    set("stat-ang", g.target_angle != null ? `${g.target_angle}°` : "—");
    set("stat-ldr", g.ldr_value != null ? `${g.ldr_value} %` : "—");
    set("live-ldr-inline", g.ldr_value != null ? `${g.ldr_value} %` : "—");
    set("stat-bat", g.battery_pct != null ? `${g.battery_pct} %` : "—");
    set("stat-mv", g.battery_mv != null ? `${g.battery_mv} mV` : "—");
    set("stat-life", g.est_days != null ? `${g.est_days} j` : "—");
    set("stat-moves", g.moves_24h ?? 0);
    if (this._previewAngle == null && g.target_angle != null) {
      this._updateNeedle(g.target_angle);
    }
  }

  _render() {
    const g = this._current();
    const d = this._draft;
    const statusDot = !g ? "bad" : !g.enabled ? "bad" : g.dark_paused ? "warn" : "ok";
    const statusTxt = !g ? "Aucune jauge" : !g.enabled ? "En pause" : g.dark_paused ? "Mode nuit" : "Actif";
    const angle = this._previewAngle ?? g?.target_angle ?? 90;

    this.shadowRoot.innerHTML = `
<style>
  :host {
    display: block;
    min-height: 100vh;
    background: #0f1117;
    color: #e8ecf3;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    padding: 12px;
    box-sizing: border-box;
    overflow-x: hidden;
  }
  * { box-sizing: border-box; }
  .wrap { max-width: 1080px; margin: 0 auto; width: 100%; overflow-x: hidden; }
  .topbar {
    display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between;
    background: #181c25; border: 1px solid #2e3647; border-radius: 16px; padding: 14px 18px; margin-bottom: 14px;
  }
  .title-block h1 { margin: 0; font-size: 1.25rem; display: flex; align-items: center; gap: 8px; }
  .meta-line { font-size: 0.8rem; color: #93a0b8; margin-top: 3px; }
  .top-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  .pill {
    display: inline-flex; align-items: center; gap: 6px; padding: 5px 12px;
    border-radius: 999px; font-size: 0.8rem; font-weight: 600; background: #212735; border: 1px solid #2e3647;
  }
  .dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
  .dot.ok { background: #22c55e; box-shadow: 0 0 8px #22c55e; }
  .dot.warn { background: #f59e0b; box-shadow: 0 0 8px #f59e0b; }
  .dot.bad { background: #ef4444; }
  .tabs { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 14px; }
  .tab {
    background: #181c25; color: #93a0b8; border: 1px solid #2e3647;
    padding: 8px 14px; border-radius: 10px; cursor: pointer; font-weight: 600; font-size: 0.9rem;
  }
  .tab.active { background: #1e2a42; color: #fff; border-color: #3b82f6; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 14px; margin-bottom: 14px; }
  .card {
    background: #181c25; border: 1px solid #2e3647; border-radius: 16px; padding: 14px; margin-bottom: 14px; max-width: 100%; overflow: hidden;
  }
  .card h2 { margin: 0 0 12px 0; font-size: 1rem; color: #fff; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
  .stats { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
  .stat { background: #212735; border: 1px solid #2e3647; border-radius: 10px; padding: 10px 8px; min-width: 0; }
  .stat .k { font-size: 0.7rem; color: #93a0b8; text-transform: uppercase; letter-spacing: 0.03em; }
  .stat .v { font-size: 1.05rem; font-weight: 700; margin-top: 2px; overflow: hidden; text-overflow: ellipsis; }
  .btn {
    background: #212735; color: #e8ecf3; border: 1px solid #2e3647; border-radius: 10px;
    padding: 8px 13px; cursor: pointer; font-weight: 600; font-size: 0.85rem; transition: 0.15s;
  }
  .btn:hover { background: #2a3244; }
  .btn.primary { background: #3b82f6; border-color: #3b82f6; color: #fff; }
  .btn.primary:hover { background: #2563eb; }
  .btn.ok { background: #166534; border-color: #22c55e; color: #fff; }
  .btn.danger { background: #3f1d24; border-color: #7f1d1d; color: #fca5a5; padding: 6px 10px; }
  .btn.sm { padding: 6px 10px; font-size: 0.8rem; }
  .row-field { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; padding: 10px 0; border-bottom: 1px solid #252c3b; }
  .row-field:last-child { border-bottom: none; }
  .row-field label { font-size: 0.88rem; color: #d1d9e6; flex: 1 1 140px; }
  .row-ctrl { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  input[type="number"] {
    background: #0f1117; color: #fff; border: 1px solid #2e3647; border-radius: 8px;
    padding: 6px 9px; font-size: 0.9rem; width: 96px; text-align: right; max-width: 100%;
  }
  input[type="range"] { flex: 1; min-width: 120px; accent-color: #3b82f6; cursor: pointer; }
  .pt-list { display: flex; flex-direction: column; gap: 8px; }
  .pt-row {
    display: grid; grid-template-columns: 110px 1fr auto; gap: 10px; align-items: center;
    background: #212735; border: 1px solid #2e3647; border-radius: 12px; padding: 10px;
  }
  .pt-top { display: contents; }
  .pt-angle { display: flex; align-items: center; gap: 10px; width: 100%; min-width: 0; }
  .pt-actions { display: flex; gap: 6px; justify-content: flex-end; }
  .angle-val { min-width: 40px; font-weight: 700; text-align: right; font-variant-numeric: tabular-nums; }
  @media (max-width: 640px) {
    .stats { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .pt-row { grid-template-columns: 1fr; gap: 8px; }
    .pt-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
    .pt-angle { width: 100%; }
  }
  .toggle { position: relative; display: inline-block; width: 42px; height: 24px; }
  .toggle input { opacity: 0; width: 0; height: 0; }
  .slider {
    position: absolute; inset: 0; background: #2e3647; border-radius: 999px; cursor: pointer; transition: 0.2s;
  }
  .slider:before {
    content: ""; position: absolute; width: 18px; height: 18px; left: 3px; top: 3px;
    background: #fff; border-radius: 50%; transition: 0.2s;
  }
  .toggle input:checked + .slider { background: #3b82f6; }
  .toggle input:checked + .slider:before { transform: translateX(18px); }
  .gauge-box { display: flex; flex-direction: column; align-items: center; justify-content: center; }
  .toast {
    position: fixed; bottom: 20px; right: 20px; background: #1e2a42; color: #fff;
    border: 1px solid #3b82f6; padding: 10px 16px; border-radius: 12px; font-weight: 600;
    opacity: 0; transform: translateY(10px); transition: 0.2s; pointer-events: none; z-index: 99;
  }
  .toast.show { opacity: 1; transform: translateY(0); }
  .actions-bar { display: flex; flex-wrap: wrap; gap: 8px; justify-content: flex-end; margin-top: 12px; }
  .empty { text-align: center; padding: 50px 20px; color: #93a0b8; }
</style>
<div class="wrap">
  <div class="topbar">
    <div class="title-block">
      <h1>🎛️ Jauges NRF</h1>
      <div class="meta-line">${g ? `Source : <b>${g.source_entity}</b>` : "Aucune jauge configurée"}</div>
    </div>
    <div class="top-actions">
      <span class="pill"><span class="dot ${statusDot}"></span>${statusTxt}</span>
      ${g ? `
        <button class="btn sm" id="btn-sync">🔄 Synchro</button>
        <button class="btn sm" id="btn-toggle">${g.enabled ? "⏸ Pause" : "▶ Activer"}</button>
        <button class="btn primary" id="btn-save">💾 Enregistrer tout</button>
      ` : ""}
    </div>
  </div>

  ${this._gauges.length > 1 ? `
    <div class="tabs">
      ${this._gauges.map((x) => `<button class="tab ${x.entry_id === g.entry_id ? "active" : ""}" data-tab="${x.entry_id}">${x.name}</button>`).join("")}
    </div>
  ` : ""}

  ${!g || !d ? `
    <div class="card empty">
      <h2>Aucune Jauge NRF configurée</h2>
      <p>Ajoute-en une depuis <b>Paramètres → Appareils et services → + Ajouter une intégration → Jauge NRF</b>.</p>
    </div>
  ` : `
    <div class="grid">
      <div class="card gauge-box">
        <svg viewBox="0 0 256 185" width="250" height="180">
          <defs>
            <linearGradient id="gArc" x1="0%" y1="50%" x2="100%" y2="50%">
              <stop offset="0%" stop-color="#ef4444"/>
              <stop offset="45%" stop-color="#f59e0b"/>
              <stop offset="100%" stop-color="#22c55e"/>
            </linearGradient>
          </defs>
          <path d="M 24 164 A 104 104 0 0 1 232 164 Z" fill="#212735" stroke="#2e3647" stroke-width="3"/>
          <path d="M 44 160 A 84 84 0 0 1 212 160" fill="none" stroke="url(#gArc)" stroke-width="14"/>
          <g id="svg-needle" transform="rotate(${angle - 90} 128 164)">
            <polygon points="128,74 134,164 122,164" fill="#e8ecf3" stroke="#0f1117" stroke-width="2"/>
          </g>
          <path d="M 98 164 A 30 30 0 0 1 158 164 Z" fill="#2e3647" stroke="#475569" stroke-width="2"/>
        </svg>
        <div style="font-size:1.35rem;font-weight:700" id="svg-angle-lbl">${Math.round(angle)}°</div>
        <div class="meta-line" style="margin-bottom:10px">Prévisualisation live de l'aiguille</div>
        <div style="width:100%;border-top:1px solid #252c3b;padding-top:10px;display:flex;flex-direction:column;gap:8px">
          <div style="display:flex;align-items:center;gap:8px">
            <input type="range" min="0" max="180" step="1" id="prev-ang-range" value="${Math.round(angle)}">
            <input type="number" min="0" max="180" step="1" id="prev-ang-num" value="${Math.round(angle)}" style="width:68px">
            <button class="btn sm primary" id="btn-prev-send-ang">🎯 Angle</button>
          </div>
          <div style="display:flex;align-items:center;gap:8px;justify-content:space-between;flex-wrap:wrap">
            <div style="display:flex;align-items:center;gap:8px;flex:1">
              <input type="number" step="0.1" id="prev-val-num" value="${g.source_value ?? 0}" style="width:100px" aria-label="Valeur test">
              <span class="meta-line">→ <b id="prev-val-ang">${this._interpDraft(g.source_value ?? 0)}°</b></span>
            </div>
            <button class="btn sm primary" id="btn-prev-send-val">🎯 Valeur</button>
          </div>
        </div>
      </div>

      <div class="card">
        <h2>État & autonomie</h2>
        <div class="stats">
          <div class="stat"><div class="k">Valeur source</div><div class="v" id="stat-src">${g.source_value ?? "—"}</div></div>
          <div class="stat"><div class="k">Angle cible</div><div class="v" id="stat-ang">${g.target_angle != null ? `${g.target_angle}°` : "—"}</div></div>
          <div class="stat"><div class="k">LDR</div><div class="v" id="stat-ldr">${g.ldr_value != null ? `${g.ldr_value} %` : "—"}</div></div>
          <div class="stat"><div class="k">Batterie</div><div class="v" id="stat-bat">${g.battery_pct != null ? `${g.battery_pct} %` : "—"}</div></div>
          <div class="stat"><div class="k">Tension</div><div class="v" id="stat-mv">${g.battery_mv != null ? `${g.battery_mv} mV` : "—"}</div></div>
          <div class="stat"><div class="k">Autonomie</div><div class="v" id="stat-life">${g.est_days != null ? `${g.est_days} j` : "—"}</div></div>
        </div>
        <div class="meta-line" style="margin-top:10px">
          Mouvements 24h : <b id="stat-moves">${g.moves_24h ?? 0}</b> ·
          Conso estimée : <b>${((g.est_sleep_mah_day || 0) + (g.est_servo_mah_day || 0)).toFixed(2)} mAh/j</b> ·
          Méthode : <b>${g.est_method}</b>
        </div>
      </div>
    </div>

    <div class="card">
      <h2>
        <span>Table de calibration Valeur → Angle</span>
        <span style="display:flex;gap:8px">
          <button class="btn sm" id="btn-sort">↕ Trier</button>
          <button class="btn ok sm" id="btn-add">+ Ajouter un point</button>
        </span>
      </h2>
      <div class="pt-list" id="points-body">
        ${d.points.map((p, i) => `
          <div class="pt-row">
            <div class="pt-top">
              <input type="number" step="0.1" data-val="${i}" value="${p.value}" aria-label="Valeur">
              <div class="pt-actions">
                <button class="btn sm" data-test="${i}">🎯 Tester</button>
                <button class="btn danger sm" data-del="${i}">✕</button>
              </div>
            </div>
            <div class="pt-angle">
              <input type="range" min="0" max="180" step="1" data-ang="${i}" value="${p.angle}">
              <span class="angle-val" id="ang-lbl-${i}">${Math.round(p.angle)}°</span>
            </div>
          </div>
        `).join("")}
      </div>
    </div>

    <div class="grid">
      <div class="card">
        <h2>
          <span>🔔 Alertes Buzzer (500 ms)</span>
          <button class="btn sm" id="btn-test-buzz">Tester le bip</button>
        </h2>
        <div class="row-field">
          <label>Seuil <b>bas</b> (bip quand la valeur passe sous)</label>
          <div style="display:flex;align-items:center;gap:10px">
            <input type="number" step="0.1" id="inp-buzz-low-val" value="${d.buzzer_low_threshold}">
            <label class="toggle"><input type="checkbox" id="inp-buzz-low-en" ${d.buzzer_low_enabled ? "checked" : ""}><span class="slider"></span></label>
          </div>
        </div>
        <div class="row-field">
          <label>Seuil <b>haut</b> (bip quand la valeur dépasse)</label>
          <div style="display:flex;align-items:center;gap:10px">
            <input type="number" step="0.1" id="inp-buzz-high-val" value="${d.buzzer_high_threshold}">
            <label class="toggle"><input type="checkbox" id="inp-buzz-high-en" ${d.buzzer_high_enabled ? "checked" : ""}><span class="slider"></span></label>
          </div>
        </div>
        <div class="meta-line" style="margin-top:8px">Les bips sont automatiquement coupés en mode nuit (LDR &lt; seuil).</div>
      </div>

      <div class="card">
        <h2>⚙️ Paramètres généraux</h2>
        <div class="row-field">
          <label>
            Seuil LDR mode nuit (%)
            <div class="meta-line">Sous ce seuil, le mode nuit s'active · Actuel : <b id="live-ldr-inline">${g.ldr_value != null ? `${g.ldr_value} %` : "—"}</b></div>
          </label>
          <div class="row-ctrl">
            <button class="btn sm" id="btn-refresh-ldr">☀️ Lire LDR</button>
            <input type="number" min="0" max="100" step="1" id="inp-ldr" value="${d.ldr_threshold}">
          </div>
        </div>
        <div class="row-field">
          <label>Seuil mort mouvement servo (°)</label>
          <input type="number" min="1" max="30" step="1" id="inp-delta" value="${d.min_delta}">
        </div>
        <div class="row-field">
          <label>Capacité pile (mAh)</label>
          <input type="number" min="100" max="5000" step="50" id="inp-cap" value="${d.battery_capacity_mah}">
        </div>
      </div>
    </div>

    <div class="actions-bar">
      <button class="btn primary" id="btn-save-bottom">💾 Enregistrer toute la configuration</button>
    </div>
  `}
</div>
<div class="toast" id="toast"></div>
    `;

    this._bindEvents();
  }

  _bindEvents() {
    const r = this.shadowRoot;
    const on = (id, ev, fn) => {
      const el = r.getElementById(id);
      if (el) el.addEventListener(ev, fn);
    };

    r.querySelectorAll("[data-tab]").forEach((btn) =>
      btn.addEventListener("click", () => {
        this._selectedId = btn.dataset.tab;
        const g = this._current();
        if (g) this._resetDraft(g);
        this._render();
      })
    );

    on("btn-save", "click", () => this._save());
    on("btn-save-bottom", "click", () => this._save());
    on("btn-sync", "click", () => this._forceSync());
    on("btn-toggle", "click", () => this._toggleEnabled());
    on("btn-test-buzz", "click", () => this._testBuzzer());
    on("btn-refresh-ldr", "click", () => this._refreshLdrLive());

    on("prev-ang-range", "input", (e) => {
      const v = Number(e.target.value);
      const num = r.getElementById("prev-ang-num");
      if (num) num.value = Math.round(v);
      this._previewAngle = v;
      this._updateNeedle(v);
    });
    on("prev-ang-num", "input", (e) => {
      const v = Math.max(0, Math.min(180, Number(e.target.value)));
      const rng = r.getElementById("prev-ang-range");
      if (rng) rng.value = Math.round(v);
      this._previewAngle = v;
      this._updateNeedle(v);
    });
    on("btn-prev-send-ang", "click", () => {
      const num = r.getElementById("prev-ang-num");
      this._testServo(num ? Number(num.value) : 90);
    });
    on("prev-val-num", "input", (e) => {
      const ang = this._interpDraft(Number(e.target.value));
      const lbl = r.getElementById("prev-val-ang");
      if (lbl) lbl.textContent = `${ang}°`;
      this._previewAngle = ang;
      this._updateNeedle(ang);
    });
    on("btn-prev-send-val", "click", () => {
      const inp = r.getElementById("prev-val-num");
      const ang = this._interpDraft(inp ? Number(inp.value) : 0);
      this._testServo(ang);
    });

    on("btn-add", "click", () => {
      const last = this._draft.points[this._draft.points.length - 1];
      this._draft.points.push({ value: last ? last.value + 500 : 0, angle: last ? Math.max(0, last.angle - 20) : 90 });
      this._render();
    });

    on("btn-sort", "click", () => {
      this._draft.points.sort((a, b) => Number(a.value) - Number(b.value));
      this._render();
    });

    r.querySelectorAll("[data-val]").forEach((inp) =>
      inp.addEventListener("input", () => {
        this._draft.points[Number(inp.dataset.val)].value = Number(inp.value);
      })
    );

    r.querySelectorAll("[data-ang]").forEach((inp) =>
      inp.addEventListener("input", () => {
        const i = Number(inp.dataset.ang);
        const v = Number(inp.value);
        this._draft.points[i].angle = v;
        const lbl = r.getElementById(`ang-lbl-${i}`);
        if (lbl) lbl.textContent = `${Math.round(v)}°`;
        this._previewAngle = v;
        this._updateNeedle(v);
      })
    );

    r.querySelectorAll("[data-test]").forEach((btn) =>
      btn.addEventListener("click", () => {
        const i = Number(btn.dataset.test);
        this._testServo(this._draft.points[i].angle);
      })
    );

    r.querySelectorAll("[data-del]").forEach((btn) =>
      btn.addEventListener("click", () => {
        this._draft.points.splice(Number(btn.dataset.del), 1);
        this._render();
      })
    );

    on("inp-ldr", "input", (e) => (this._draft.ldr_threshold = Number(e.target.value)));
    on("inp-delta", "input", (e) => (this._draft.min_delta = Number(e.target.value)));
    on("inp-cap", "input", (e) => (this._draft.battery_capacity_mah = Number(e.target.value)));
    on("inp-buzz-low-en", "change", (e) => (this._draft.buzzer_low_enabled = e.target.checked));
    on("inp-buzz-low-val", "input", (e) => (this._draft.buzzer_low_threshold = Number(e.target.value)));
    on("inp-buzz-high-en", "change", (e) => (this._draft.buzzer_high_enabled = e.target.checked));
    on("inp-buzz-high-val", "input", (e) => (this._draft.buzzer_high_threshold = Number(e.target.value)));
  }
}

customElements.define("jauge-nrf-panel", JaugeNrfPanel);
