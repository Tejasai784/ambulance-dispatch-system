/**
 * Multi-Role 108 Ambulance Dispatch & Live Tracking Client Engine
 * Coordinates:
 * - Caller 108 Emergency Intake (GPS capture, map click, address geocode, patient triage)
 * - Family Live Tracker (shareable URL token, milestone stepper, live ambulance map & ETA)
 * - Hospital ER Console (inbound queue, pre-arrival patient packet & live EMT vitals, Bed/ICU/Divert)
 * - Ambulance Driver / EMT Console (live GPS telemetry simulator, mission phases, vitals push, roadblocks)
 * - Traffic Police Green-Corridor Console (corridor alerts, congested streets, speed-boost signal wave)
 * - Fleet Control Center (5-ambulance fleet roster, active/closed missions, multi-window demo launcher)
 */

(() => {
  'use strict';

  const CONGESTION_COLORS = {
    normal: '#10b981',
    slow: '#f59e0b',
    jam: '#ef4444',
    blocked: '#dc2626',
  };

  const state108 = {
    cityId: 'bengaluru_indiranagar',
    cityGraph: null,
    fleet: [],
    hospitals: [],
    incidents: [],
    activeIncidentId: null,
    selectedRole: 'caller',
    capturedPickup: null, // { lat, lon, address }

    map: null,
    tileLayer: null,
    baseRoadsLayer: null,
    routeLayer: null,
    closuresLayer: null,
    fleetLayer: null,
    markersLayer: null,

    ws: null,
    wsConnected: false,
    wsPingTimer: null,
    wsReconnectTimer: null,
    fallbackPollTimer: null,

    autoDriveTimer: null,
    autoDriveIdx: 0,
    autoDriveLeg: null,
    autoDriveIncidentId: null,
    lastKnownDriverAmbId: null,
    initialized: false,
  };

  // --- DOM Helpers ---
  const $ = (id) => document.getElementById(id);

  function escapeHtml(val) {
    if (val === null || val === undefined) return '';
    return String(val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function toast(msg, type = 'info') {
    if (window.PlannerUtils?.showToast) {
      window.PlannerUtils.showToast(msg, type);
    }
  }

  function formatEta(sec) {
    if (sec === null || sec === undefined || !isFinite(sec)) return '—';
    const rounded = Math.max(0, Math.round(Number(sec)));
    if (rounded < 60) return `${rounded}s`;
    const mins = Math.floor(rounded / 60);
    const rem = rounded % 60;
    return `${mins}m ${rem}s`;
  }

  function formatTime(epochSec) {
    if (!epochSec) return '--:--:--';
    const d = new Date(epochSec * 1000);
    return d.toTimeString().split(' ')[0];
  }

  function makePinIcon(emoji, cls = '', label = '') {
    const badgeHtml = label ? `<span class="amb-mini-badge">${escapeHtml(label)}</span>` : '';
    return L.divIcon({
      className: 'road-pin-marker',
      html: `<div class="pin-bubble ${cls}">${emoji}${badgeHtml}</div>`,
      iconSize: [34, 34],
      iconAnchor: [17, 17],
    });
  }

  function getActiveIncident() {
    if (!state108.incidents.length) return null;
    if (state108.activeIncidentId) {
      const match = state108.incidents.find(
        (i) => i.id === state108.activeIncidentId || i.tracking_token === state108.activeIncidentId
      );
      if (match) return match;
    }
    const active = state108.incidents.find((i) => !['COMPLETED', 'CANCELLED'].includes(i.status));
    return active || state108.incidents[0];
  }

  function getDeepLinkUrl(role, extra = {}) {
    const url = new URL(window.location.href);
    url.search = '';
    url.searchParams.set('view', '108');
    url.searchParams.set('role', role);
    Object.entries(extra).forEach(([k, v]) => {
      if (v) url.searchParams.set(k, v);
    });
    return url.toString();
  }

  // --- API Helper ---
  async function apiJson(url, options = {}) {
    const res = await fetch(url, {
      headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
      ...options,
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(body.detail || `Request failed (HTTP ${res.status})`);
    }
    return body;
  }

  // --- Map Setup ---
  function initMapIfNeeded() {
    if (state108.map) return;
    const host = $('map108');
    if (!host || typeof L === 'undefined') return;

    state108.map = L.map('map108', {
      center: [12.974, 77.641],
      zoom: 15,
      zoomControl: true,
    });

    state108.tileLayer = L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution: '&copy; OpenStreetMap contributors',
    });
    state108.tileLayer.addTo(state108.map);

    state108.baseRoadsLayer = L.layerGroup().addTo(state108.map);
    state108.routeLayer = L.layerGroup().addTo(state108.map);
    state108.closuresLayer = L.layerGroup().addTo(state108.map);
    state108.fleetLayer = L.layerGroup().addTo(state108.map);
    state108.markersLayer = L.layerGroup().addTo(state108.map);

    state108.map.on('click', (e) => {
      if (state108.selectedRole === 'caller') {
        setCapturedPickup(e.latlng.lat, e.latlng.lng, `Map Pin (${e.latlng.lat.toFixed(4)}, ${e.latlng.lng.toFixed(4)})`);
        toast('Emergency pickup location captured from map!', 'success');
      }
    });
  }

  function setCapturedPickup(lat, lon, addressLabel) {
    state108.capturedPickup = {
      lat: Number(lat),
      lon: Number(lon),
      address: addressLabel || `(${Number(lat).toFixed(4)}, ${Number(lon).toFixed(4)})`,
    };
    const card = $('disp108CapturedCoords');
    if (card) {
      card.classList.add('locked');
      card.innerHTML = `<strong>📍 Locked Pickup:</strong> ${escapeHtml(state108.capturedPickup.address)}<br><span style="color:#94a3b8;">Lat ${Number(lat).toFixed(5)}, Lon ${Number(lon).toFixed(5)}</span>`;
    }
    renderMapLayers();
  }

  // --- Data Loaders ---
  async function loadCityAndFleet(cityId, fitToBounds = true) {
    state108.cityId = cityId;
    const citySel = $('sel108City');
    if (citySel && !Array.from(citySel.options).some((o) => o.value === cityId)) {
      const opt = document.createElement('option');
      opt.value = cityId;
      opt.textContent = cityId;
      citySel.appendChild(opt);
    }
    if (citySel) citySel.value = cityId;

    const [cityGraph, fleetData, incData] = await Promise.all([
      apiJson(`/api/road/cities/${encodeURIComponent(cityId)}`),
      apiJson(`/api/108/fleet?city_id=${encodeURIComponent(cityId)}`),
      apiJson(`/api/108/incidents?city_id=${encodeURIComponent(cityId)}`),
    ]);

    state108.cityGraph = cityGraph;
    state108.fleet = fleetData.ambulances || [];
    state108.hospitals = fleetData.hospitals || cityGraph.hospitals || [];
    state108.incidents = incData.incidents || [];

    // Populate Preferred Hospital + Hospital Filter dropdowns
    const prefSel = $('sel108PreferredHospital');
    const filterSel = $('sel108HospitalFilter');
    const hospOpts = state108.hospitals
      .map((h) => `<option value="${escapeHtml(h.id)}">🏥 ${escapeHtml(h.name)}</option>`)
      .join('');
    if (prefSel) {
      prefSel.innerHTML = `<option value="">✨ Auto-Select Fastest ETA Hospital (Recommended)</option>${hospOpts}`;
    }
    if (filterSel) {
      const prev = filterSel.value;
      filterSel.innerHTML = `<option value="">All City Hospitals (ER Monitor)</option>${hospOpts}`;
      if (prev) filterSel.value = prev;
    }

    // Default pickup point near city center on first load
    if (!state108.capturedPickup && cityGraph.center) {
      setCapturedPickup(
        cityGraph.center.lat + 0.0018,
        cityGraph.center.lon - 0.0015,
        `${cityGraph.name} Emergency Point`
      );
    }

    if (state108.map && fitToBounds && cityGraph.bounds) {
      state108.map.invalidateSize();
      const b = cityGraph.bounds;
      state108.map.fitBounds(
        [
          [b.min_lat, b.min_lon],
          [b.max_lat, b.max_lon],
        ],
        { padding: [22, 22] }
      );
    }

    ensureValidActiveIncident();
    renderAll();
  }

  async function refreshState() {
    try {
      const [fleetData, incData] = await Promise.all([
        apiJson(`/api/108/fleet?city_id=${encodeURIComponent(state108.cityId)}`),
        apiJson(`/api/108/incidents?city_id=${encodeURIComponent(state108.cityId)}`),
      ]);
      state108.fleet = fleetData.ambulances || [];
      state108.incidents = incData.incidents || [];
      ensureValidActiveIncident();
      renderAll();
    } catch {
      // Quiet fallback sync
    }
  }

  function ensureValidActiveIncident() {
    if (!state108.incidents.length) {
      state108.activeIncidentId = null;
      return;
    }
    if (state108.activeIncidentId) {
      const found = state108.incidents.find(
        (i) => i.id === state108.activeIncidentId || i.tracking_token === state108.activeIncidentId
      );
      if (found) {
        state108.activeIncidentId = found.id;
        return;
      }
    }
    const open = state108.incidents.find((i) => !['COMPLETED', 'CANCELLED'].includes(i.status));
    state108.activeIncidentId = (open || state108.incidents[0]).id;
  }

  function upsertIncident(inc) {
    if (!inc || !inc.id) return;
    if (inc.city_id && inc.city_id !== state108.cityId) return;
    const idx = state108.incidents.findIndex((i) => i.id === inc.id);
    if (idx >= 0) {
      state108.incidents[idx] = inc;
    } else {
      state108.incidents.unshift(inc);
    }
    if (inc.ambulance) {
      upsertAmbulance(inc.ambulance);
    }
    if (!state108.activeIncidentId) {
      state108.activeIncidentId = inc.id;
    }
  }

  function upsertAmbulance(amb) {
    if (!amb || !amb.id) return;
    const idx = state108.fleet.findIndex((a) => a.id === amb.id);
    if (idx >= 0) {
      state108.fleet[idx] = amb;
    } else {
      state108.fleet.push(amb);
    }
  }

  // --- WebSocket Real-Time Sync ---
  function setWsPill(online, label = null) {
    const pill = $('ws108StatusBadge');
    if (!pill) return;
    pill.classList.toggle('offline', !online);
    pill.innerHTML = `<span class="ws-dot"></span> ${escapeHtml(label || (online ? 'Live Sync' : 'Reconnecting'))}`;
  }

  function connectWebSocket() {
    if (state108.ws && (state108.ws.readyState === WebSocket.OPEN || state108.ws.readyState === WebSocket.CONNECTING)) {
      return;
    }
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${proto}//${window.location.host}/ws/live`;

    try {
      const ws = new WebSocket(wsUrl);
      state108.ws = ws;

      ws.onopen = () => {
        state108.wsConnected = true;
        setWsPill(true, 'Live WS Sync');
        if (state108.fallbackPollTimer) {
          clearInterval(state108.fallbackPollTimer);
          state108.fallbackPollTimer = null;
        }
        state108.wsPingTimer = setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) ws.send('ping');
        }, 20000);
      };

      ws.onmessage = (evt) => {
        try {
          const msg = JSON.parse(evt.data);
          handleWsEvent(msg);
        } catch {
          // Ignore malformed keepalive frames
        }
      };

      ws.onclose = () => {
        state108.wsConnected = false;
        setWsPill(false, 'Polling / Reconnecting');
        if (state108.wsPingTimer) clearInterval(state108.wsPingTimer);
        if (!state108.fallbackPollTimer) {
          state108.fallbackPollTimer = setInterval(refreshState, 5000);
        }
        clearTimeout(state108.wsReconnectTimer);
        state108.wsReconnectTimer = setTimeout(connectWebSocket, 3500);
      };

      ws.onerror = () => {
        ws.close();
      };
    } catch {
      setWsPill(false, 'Polling Mode');
      if (!state108.fallbackPollTimer) {
        state108.fallbackPollTimer = setInterval(refreshState, 5000);
      }
    }
  }

  function handleWsEvent(msg) {
    const ev = msg.event;
    const data = msg.data || {};
    if (ev === 'WS_CONNECTED' || ev === 'PONG') return;

    if (ev === 'FLEET_RESET') {
      if (data.city_id === state108.cityId) {
        stopAutoDrive();
        state108.fleet = data.ambulances || [];
        refreshState();
      }
      return;
    }

    if (data.ambulance) {
      upsertAmbulance(data.ambulance);
    }
    if (data.incident) {
      upsertIncident(data.incident);
      if (ev === 'INCIDENT_CREATED') {
        state108.activeIncidentId = data.incident.id;
        toast(
          `🚨 108 Assigned ${data.incident.ambulance?.vehicle_number || data.incident.assigned_ambulance_id} -> ${data.incident.hospital_name}`,
          'success'
        );
      } else if (ev === 'POLICE_ALERT') {
        toast(`🚓 Green-Corridor alert sent to Traffic Police (${data.incident.tracking_token})`, 'info');
      } else if (ev === 'POLICE_CORRIDOR_UPDATED') {
        toast(`🟢 Traffic Police updated corridor: ${data.corridor_status}`, 'success');
      } else if (ev === 'HOSPITAL_ACK') {
        toast(`🏥 Hospital ER update: ${data.ack_status}`, 'info');
      } else if (ev === 'VITALS_UPDATED') {
        toast(`🩺 EMT transmitted updated patient vitals to ${data.incident.hospital_name}`, 'info');
      }
    }

    renderAll();
  }

  // --- Role Switching ---
  function switchRole(role) {
    state108.selectedRole = role;
    document.querySelectorAll('#role108Nav .role-tab').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.role === role);
    });
    document.querySelectorAll('.sidebar-108 .role-panel').forEach((panel) => {
      panel.classList.toggle('active', panel.id === `panel108Role-${role}`);
    });

    const hintEl = $('map108Hint');
    if (hintEl) {
      const hints = {
        caller: '💡 <strong>Caller Role:</strong> Click street map or tap "Capture My GPS" -> enter patient details -> press REQUEST 108.',
        family: '👨‍👩‍👧 <strong>Family Live Tracker:</strong> Share your tracking link so loved ones see real-time ambulance GPS & hospital readiness.',
        hospital: '🏥 <strong>Hospital ER:</strong> Review pre-arrival patient triage packet & streaming vitals BEFORE the ambulance arrives.',
        driver: '🚑 <strong>Driver / EMT:</strong> Stream live GPS coordinates, advance pickup/arrival steps, push vitals, or report roadblocks.',
        police: '🚓 <strong>Traffic Police:</strong> Monitor priority green-corridor alerts and clear intersection congestion to slash ambulance ETA.',
        fleet: '🎛️ <strong>Fleet Control:</strong> Oversee all 5 ambulances across the city or launch synchronized multi-tab role windows.',
      };
      hintEl.innerHTML = hints[role] || hints.caller;
    }

    renderAll();
    setTimeout(() => state108.map?.invalidateSize(), 120);
  }

  // --- Caller Actions ---
  function fillSampleEmergency() {
    const samples = [
      {
        caller: 'Ananya Rao',
        phone: '+91-98450-11223',
        patient: 'Rajesh Kumar',
        age: 56,
        gender: 'Male',
        type: 'Cardiac Arrest / Chest Pain',
        sev: 'CRITICAL',
        conscious: 'Drowsy',
        breathing: 'Labored',
        blood: 'O+',
        notes: 'Acute crushing chest pain radiating to left arm, diaphoresis.',
      },
      {
        caller: 'Karthik N',
        phone: '+91-99801-44556',
        patient: 'Megha Nair',
        age: 29,
        gender: 'Female',
        type: 'Road Trauma / Accident',
        sev: 'HIGH',
        conscious: 'Alert',
        breathing: 'Normal',
        blood: 'A+',
        notes: 'Two-wheeler collision at junction, suspected femur fracture.',
      },
      {
        caller: 'Farhan Ali',
        phone: '+91-97412-77889',
        patient: 'Abdul Rahim',
        age: 67,
        gender: 'Male',
        type: 'Stroke / Neurological',
        sev: 'CRITICAL',
        conscious: 'Unconscious',
        breathing: 'Labored',
        blood: 'B+',
        notes: 'Sudden slurred speech and left-sided weakness 12 minutes ago.',
      },
    ];
    const pick = samples[Math.floor(Math.random() * samples.length)];
    $('inp108CallerName').value = pick.caller;
    $('inp108CallerPhone').value = pick.phone;
    $('inp108PatientName').value = pick.patient;
    $('inp108PatientAge').value = pick.age;
    $('sel108PatientGender').value = pick.gender;
    $('sel108EmergencyType').value = pick.type;
    $('sel108Severity').value = pick.sev;
    $('sel108Conscious').value = pick.conscious;
    $('sel108Breathing').value = pick.breathing;
    $('sel108BloodGroup').value = pick.blood;
    $('inp108Symptoms').value = pick.notes;
    toast(`Loaded sample emergency case (${pick.type})`, 'info');
  }

  function captureCallerGps() {
    if (!navigator.geolocation) {
      toast('Browser GPS unavailable; using active district intersection.', 'warning');
      return;
    }
    toast('Capturing device GPS location...', 'info');
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const lat = pos.coords.latitude;
        const lon = pos.coords.longitude;
        try {
          const data = await apiJson('/api/road/load-coords', {
            method: 'POST',
            body: JSON.stringify({ lat, lon, label: 'Caller Live GPS', city_id: state108.cityId }),
          });
          if (data.city_id && data.city_id !== state108.cityId) {
            await loadCityAndFleet(data.city_id, true);
          }
          setCapturedPickup(lat, lon, `Live Browser GPS (${lat.toFixed(4)}, ${lon.toFixed(4)})`);
          toast('GPS coordinates captured and snapped to street network!', 'success');
        } catch (err) {
          setCapturedPickup(lat, lon, `GPS (${lat.toFixed(4)}, ${lon.toFixed(4)})`);
          toast(`GPS captured (using current city fallback): ${err.message}`, 'warning');
        }
      },
      () => {
        if (state108.cityGraph?.center) {
          const c = state108.cityGraph.center;
          setCapturedPickup(c.lat + 0.0012, c.lon + 0.0014, `${state108.cityGraph.name} GPS Demo Spot`);
        }
        toast('Location permission denied — snapped to city GPS checkpoint for demo.', 'warning');
      },
      { timeout: 6000 }
    );
  }

  async function geocodePickupAddress() {
    const query = ($('inp108Address')?.value || '').trim();
    if (query.length < 2) {
      toast('Enter a street name or landmark first.', 'warning');
      return;
    }
    try {
      const data = await apiJson('/api/road/geocode-location', {
        method: 'POST',
        body: JSON.stringify({ query, city_id: state108.cityId }),
      });
      if (!data.in_active_city && data.city_id) {
        await loadCityAndFleet(data.city_id, true);
      }
      setCapturedPickup(data.lat, data.lon, data.name || query);
      if (state108.map) state108.map.setView([data.lat, data.lon], 16);
      toast(`Location locked: ${data.name || query}`, 'success');
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function submitEmergencyRequest() {
    if (!state108.capturedPickup && state108.cityGraph?.center) {
      setCapturedPickup(
        state108.cityGraph.center.lat + 0.0015,
        state108.cityGraph.center.lon - 0.0015,
        `${state108.cityGraph.name} Emergency`
      );
    }
    const btn = $('btn108SubmitRequest');
    btn.disabled = true;
    btn.textContent = 'Dispatching Nearest Free Ambulance...';
    try {
      const ageRaw = parseInt($('inp108PatientAge').value, 10);
      const payload = {
        city_id: state108.cityId,
        caller_name: $('inp108CallerName').value.trim() || 'Caller',
        caller_phone: $('inp108CallerPhone').value.trim() || '+91-108',
        pickup_lat: state108.capturedPickup.lat,
        pickup_lon: state108.capturedPickup.lon,
        pickup_address: state108.capturedPickup.address,
        patient_name: $('inp108PatientName').value.trim() || 'Unknown Patient',
        patient_age: isNaN(ageRaw) ? null : ageRaw,
        patient_gender: $('sel108PatientGender').value,
        emergency_type: $('sel108EmergencyType').value,
        severity: $('sel108Severity').value,
        conscious: $('sel108Conscious').value,
        breathing: $('sel108Breathing').value,
        blood_group: $('sel108BloodGroup').value,
        symptoms_notes: $('inp108Symptoms').value.trim(),
        preferred_hospital_id: $('sel108PreferredHospital').value || null,
        notify_traffic_police: Boolean($('chk108NotifyPolice').checked),
        algorithm: $('sel108Algorithm').value,
        traffic_scenario: $('sel108Traffic').value,
      };
      const res = await apiJson('/api/108/requests', {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      const inc = res.incident;
      upsertIncident(inc);
      state108.activeIncidentId = inc.id;
      state108.lastKnownDriverAmbId = inc.assigned_ambulance_id;
      state108.autoDriveIdx = 0;
      state108.autoDriveLeg = null;
      await refreshState();
      fitMapToActiveMission();
      switchRole('family');
      toast(
        `🚑 ${inc.ambulance?.vehicle_number || inc.assigned_ambulance_id} dispatched! Token: ${inc.tracking_token}`,
        'success'
      );
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      btn.disabled = false;
      btn.textContent = '🚨 REQUEST 108 & ASSIGN NEAREST AMBULANCE';
    }
  }

  // --- Family Lookup ---
  async function lookupTrackingToken() {
    const q = ($('inp108TrackLookup')?.value || '').trim().toUpperCase();
    if (!q) {
      toast('Enter a Tracking Token (TRK-...) or Incident ID.', 'warning');
      return;
    }
    const localMatch = state108.incidents.find(
      (i) => i.tracking_token.toUpperCase() === q || i.id.toUpperCase() === q
    );
    if (localMatch) {
      state108.activeIncidentId = localMatch.id;
      renderAll();
      fitMapToActiveMission();
      return;
    }
    // Try fetching all incidents globally if from another city
    try {
      const data = await apiJson('/api/108/incidents');
      const hit = (data.incidents || []).find(
        (i) => i.tracking_token.toUpperCase() === q || i.id.toUpperCase() === q
      );
      if (!hit) {
        toast(`Tracking ID '${q}' not found.`, 'error');
        return;
      }
      await loadCityAndFleet(hit.city_id, true);
      state108.activeIncidentId = hit.id;
      renderAll();
      fitMapToActiveMission();
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  // --- Hospital Actions ---
  async function sendHospitalAck(ackStatus) {
    const inc = getActiveIncident();
    if (!inc) {
      toast('Select an inbound incident first.', 'warning');
      return;
    }
    try {
      const res = await apiJson(`/api/108/incidents/${encodeURIComponent(inc.id)}/hospital-ack`, {
        method: 'POST',
        body: JSON.stringify({
          hospital_id: inc.hospital_id,
          ack_status: ackStatus,
          notes: ($('inp108HospitalNote')?.value || '').trim(),
        }),
      });
      upsertIncident(res.incident);
      renderAll();
      toast(`Hospital response logged: ${ackStatus}`, ackStatus === 'DIVERT_REQUESTED' ? 'warning' : 'success');
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  // --- Traffic Police Actions ---
  async function sendPoliceAction(corridorStatus, clearCongestion = false) {
    const inc = getActiveIncident();
    if (!inc) {
      toast('Select an incident to manage corridor.', 'warning');
      return;
    }
    try {
      const res = await apiJson(`/api/108/incidents/${encodeURIComponent(inc.id)}/police-action`, {
        method: 'POST',
        body: JSON.stringify({
          corridor_status: corridorStatus,
          officer_unit: ($('inp108PoliceUnit')?.value || 'Traffic Control PCR').trim(),
          notes: ($('inp108PoliceNotes')?.value || '').trim(),
          clear_route_congestion: clearCongestion,
        }),
      });
      upsertIncident(res.incident);
      renderAll();
      toast(
        clearCongestion ? '🟢 Green Corridor cleared — route ETA reduced!' : `🚓 Corridor updated: ${corridorStatus}`,
        'success'
      );
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function reportRouteRoadblock(reportedBy) {
    const inc = getActiveIncident();
    if (!inc) {
      toast('No active incident selected for roadblock reroute.', 'warning');
      return;
    }
    try {
      const res = await apiJson(`/api/108/incidents/${encodeURIComponent(inc.id)}/roadblock`, {
        method: 'POST',
        body: JSON.stringify({ edge_id: null, unblock: false, reported_by: reportedBy }),
      });
      upsertIncident(res.incident);
      renderAll();
      toast('⛔ Street blockage flagged — route automatically recalculated!', 'warning');
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  // --- Driver / EMT Actions ---
  async function advanceMissionStatus(action) {
    const inc = getActiveIncident();
    if (!inc) {
      toast('Select an active incident first.', 'warning');
      return;
    }
    if (action === 'patient_picked_up' || action === 'complete' || action === 'cancel') {
      stopAutoDrive();
    }
    try {
      const res = await apiJson(`/api/108/incidents/${encodeURIComponent(inc.id)}/status`, {
        method: 'POST',
        body: JSON.stringify({ action }),
      });
      upsertIncident(res.incident);
      await refreshState();
      if (action === 'patient_picked_up') {
        state108.autoDriveIdx = 0;
        state108.autoDriveLeg = 'TO_HOSPITAL';
      }
      toast(`Mission status updated -> ${res.incident.status}`, 'success');
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function pushEmtVitals() {
    const inc = getActiveIncident();
    if (!inc) {
      toast('No active mission to attach EMT vitals.', 'warning');
      return;
    }
    const pulseVal = parseInt($('inp108EmtPulse')?.value, 10);
    const spo2Val = parseInt($('inp108EmtSpo2')?.value, 10);
    try {
      const res = await apiJson(`/api/108/incidents/${encodeURIComponent(inc.id)}/vitals`, {
        method: 'POST',
        body: JSON.stringify({
          bp: $('inp108EmtBp')?.value.trim() || null,
          pulse_bpm: isNaN(pulseVal) ? null : pulseVal,
          spo2_pct: isNaN(spo2Val) ? null : spo2Val,
          conscious: $('sel108EmtConscious')?.value || null,
          breathing: $('sel108EmtBreathing')?.value || null,
          emt_notes: $('inp108EmtNotes')?.value.trim() || '',
        }),
      });
      upsertIncident(res.incident);
      renderAll();
      toast('📡 Pre-arrival patient vitals transmitted to Hospital ER!', 'success');
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function stepGpsForward() {
    const inc = getActiveIncident();
    if (!inc || !inc.assigned_ambulance_id) {
      toast('No active mission with assigned ambulance.', 'warning');
      return false;
    }
    if (['COMPLETED', 'CANCELLED', 'ARRIVED_HOSPITAL'].includes(inc.status)) {
      stopAutoDrive();
      return false;
    }

    // Automatically move from DISPATCHED/ASSIGNED -> EN_ROUTE on first movement
    if (inc.status === 'ASSIGNED' || inc.status === 'DISPATCHED') {
      await advanceMissionStatus('en_route');
    }

    const activeInc = getActiveIncident();
    const leg = activeInc.active_leg || 'TO_PATIENT';
    const route = leg === 'TO_HOSPITAL' ? activeInc.route_to_hospital : activeInc.route_to_patient;
    const pts = route?.polyline || [];

    if (state108.autoDriveIncidentId !== activeInc.id || state108.autoDriveLeg !== leg) {
      state108.autoDriveIncidentId = activeInc.id;
      state108.autoDriveLeg = leg;
      state108.autoDriveIdx = 0;
    }

    if (!pts.length || state108.autoDriveIdx >= pts.length - 1) {
      if (leg === 'TO_PATIENT' && activeInc.status !== 'AT_SCENE') {
        await advanceMissionStatus('arrived_scene');
        stopAutoDrive();
        toast('📍 Ambulance arrived at patient scene! Click "Patient Picked Up" to head to Hospital.', 'success');
      } else if (leg === 'TO_HOSPITAL' && activeInc.status !== 'ARRIVED_HOSPITAL') {
        await advanceMissionStatus('arrived_hospital');
        stopAutoDrive();
        toast(`🏥 Ambulance arrived at ${activeInc.hospital_name}!`, 'success');
      }
      return false;
    }

    const nextIdx = Math.min(pts.length - 1, state108.autoDriveIdx + 1);
    const prevPt = pts[state108.autoDriveIdx];
    const nextPt = pts[nextIdx];
    state108.autoDriveIdx = nextIdx;

    const headingRad = Math.atan2(nextPt[1] - prevPt[1], nextPt[0] - prevPt[0]);
    const headingDeg = ((headingRad * 180) / Math.PI + 360) % 360;

    try {
      const tel = await apiJson(
        `/api/108/ambulances/${encodeURIComponent(activeInc.assigned_ambulance_id)}/telemetry`,
        {
          method: 'POST',
          body: JSON.stringify({
            lat: nextPt[0],
            lon: nextPt[1],
            speed_kmh: activeInc.police_corridor_status === 'CORRIDOR_CLEAR' ? 54.0 : 36.0,
            heading_deg: headingDeg,
          }),
        }
      );
      if (tel.ambulance) upsertAmbulance(tel.ambulance);
      if (tel.incident) upsertIncident(tel.incident);
      renderAll();

      if (nextIdx >= pts.length - 1) {
        if (leg === 'TO_PATIENT') {
          await advanceMissionStatus('arrived_scene');
          stopAutoDrive();
          toast('📍 Arrived at patient scene! Click "Patient Picked Up" to start Leg 2.', 'success');
        } else {
          await advanceMissionStatus('arrived_hospital');
          stopAutoDrive();
          toast(`🏥 Arrived at ${activeInc.hospital_name} ER!`, 'success');
        }
        return false;
      }
      return true;
    } catch (err) {
      stopAutoDrive();
      toast(err.message, 'error');
      return false;
    }
  }

  function stopAutoDrive() {
    if (state108.autoDriveTimer) {
      clearInterval(state108.autoDriveTimer);
      state108.autoDriveTimer = null;
    }
    const btn = $('btn108DriverAutoDrive');
    if (btn) {
      btn.classList.remove('running');
      btn.textContent = '▶️ Start Live GPS Drive';
    }
  }

  function toggleAutoDrive() {
    if (state108.autoDriveTimer) {
      stopAutoDrive();
      return;
    }
    const btn = $('btn108DriverAutoDrive');
    if (btn) {
      btn.classList.add('running');
      btn.textContent = '⏸️ Pause Live GPS Stream';
    }
    stepGpsForward();
    state108.autoDriveTimer = setInterval(async () => {
      const keepGoing = await stepGpsForward();
      if (!keepGoing) stopAutoDrive();
    }, 950);
  }

  async function resetCityFleet() {
    stopAutoDrive();
    try {
      const res = await apiJson(`/api/108/fleet/reset?city_id=${encodeURIComponent(state108.cityId)}`, {
        method: 'POST',
      });
      state108.fleet = res.ambulances || [];
      await refreshState();
      toast('↺ Fleet reset to 5 FREE standby ambulances.', 'info');
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  // --- Rendering ---
  function renderAll() {
    renderTopDropdowns();
    renderHudAndStepper();
    renderFamilyPanel();
    renderHospitalPanel();
    renderDriverPanel();
    renderPolicePanel();
    renderFleetPanel();
    renderRightSideHospitalAndAudit();
    renderMapLayers();
  }

  function renderTopDropdowns() {
    const sel = $('sel108ActiveIncident');
    if (!sel) return;
    if (!state108.incidents.length) {
      sel.innerHTML = '<option value="">No Active Incidents Yet</option>';
      return;
    }
    sel.innerHTML = state108.incidents
      .map((inc) => {
        const icon = ['COMPLETED', 'CANCELLED'].includes(inc.status) ? '✓' : '🚨';
        return `<option value="${escapeHtml(inc.id)}">${icon} ${escapeHtml(inc.tracking_token)} • ${escapeHtml(inc.patient_name)} (${escapeHtml(inc.status)})</option>`;
      })
      .join('');
    if (state108.activeIncidentId) sel.value = state108.activeIncidentId;
  }

  function renderHudAndStepper() {
    const inc = getActiveIncident();
    const tokenEl = $('hud108Token');
    const stEl = $('hud108StatusBadge');
    const etaEl = $('hud108EtaBadge');
    const distEl = $('hud108DistBadge');
    const hospEl = $('hud108HospBadge');
    const polEl = $('hud108PoliceBadge');
    const algoEl = $('badge108Algo');

    if (!inc) {
      if (tokenEl) tokenEl.textContent = 'No Active Case';
      if (stEl) stEl.textContent = 'STANDBY';
      if (etaEl) etaEl.textContent = 'ETA: —';
      if (distEl) distEl.textContent = 'Dist: — km';
      if (hospEl) hospEl.textContent = '🏥 Hosp: —';
      if (polEl) polEl.textContent = '🚓 Police: —';
      document.querySelectorAll('#timeline108Stepper .step-item').forEach((el) => {
        el.classList.remove('done', 'current');
      });
      return;
    }

    if (tokenEl) tokenEl.textContent = `${inc.tracking_token} • ${inc.ambulance?.vehicle_number || inc.assigned_ambulance_id}`;
    if (stEl) stEl.textContent = inc.status;
    if (etaEl) etaEl.textContent = `ETA: ${formatEta(inc.eta_sec)}`;
    if (distEl) distEl.textContent = `Dist: ${Number(inc.distance_km || 0).toFixed(2)} km`;
    if (hospEl) hospEl.textContent = `🏥 ${inc.hospital_name} [${inc.hospital_ack_status}]`;
    if (polEl) polEl.textContent = `🚓 Corridor: ${inc.police_corridor_status}`;
    if (algoEl) algoEl.textContent = (inc.algorithm || 'astar').toUpperCase();

    const order = ['ASSIGNED', 'EN_ROUTE_TO_PATIENT', 'AT_SCENE', 'TRANSPORTING', 'ARRIVED_HOSPITAL', 'COMPLETED'];
    const normStatus = inc.status === 'DISPATCHED' ? 'ASSIGNED' : inc.status;
    const curIdx = order.indexOf(normStatus);
    document.querySelectorAll('#timeline108Stepper .step-item').forEach((el) => {
      const idx = order.indexOf(el.dataset.step);
      el.classList.toggle('done', idx >= 0 && (curIdx > idx || (curIdx === order.length - 1 && idx === curIdx)));
      el.classList.toggle('current', idx === curIdx && curIdx < order.length - 1);
    });
  }

  function renderFamilyPanel() {
    const inc = getActiveIncident();
    const urlEl = $('txt108FamilyShareUrl');
    const card = $('family108StatusCard');
    if (!card || !urlEl) return;

    if (!inc) {
      urlEl.textContent = 'Dispatch an emergency to generate live share link';
      card.innerHTML = '<div class="segment-item-placeholder">No active incident tracked yet.</div>';
      return;
    }

    const shareUrl = getDeepLinkUrl('family', { incident: inc.tracking_token });
    urlEl.textContent = shareUrl;

    const amb = inc.ambulance || {};
    card.innerHTML = `
      <div class="detail-row"><span class="detail-k">Tracking Token</span><span class="detail-v">${escapeHtml(inc.tracking_token)}</span></div>
      <div class="detail-row"><span class="detail-k">Mission Status</span><span class="detail-v">${escapeHtml(inc.status)}</span></div>
      <div class="detail-row"><span class="detail-k">Active Leg</span><span class="detail-v">${inc.active_leg === 'TO_HOSPITAL' ? 'Heading to Hospital ER' : 'Heading to Patient'}</span></div>
      <div class="detail-row"><span class="detail-k">Live ETA</span><span class="detail-v" style="color:#6ee7b7;">${formatEta(inc.eta_sec)} (${Number(inc.distance_km || 0).toFixed(2)} km)</span></div>
      <div class="detail-row"><span class="detail-k">Ambulance Unit</span><span class="detail-v">${escapeHtml(amb.vehicle_number || inc.assigned_ambulance_id)} (${escapeHtml(amb.vehicle_type || 'ALS')})</span></div>
      <div class="detail-row"><span class="detail-k">Driver / Contact</span><span class="detail-v">${escapeHtml(amb.driver_name || 'Assigned')} (${escapeHtml(amb.driver_phone || '108')})</span></div>
      <div class="detail-row"><span class="detail-k">Paramedic</span><span class="detail-v">${escapeHtml(amb.paramedic_name || 'EMT Team')}</span></div>
      <div class="detail-row"><span class="detail-k">Target Hospital</span><span class="detail-v">${escapeHtml(inc.hospital_name)}</span></div>
      <div class="detail-row"><span class="detail-k">Hospital Readiness</span><span class="detail-v">${escapeHtml(inc.hospital_ack_status)}</span></div>
      <div class="detail-row"><span class="detail-k">Traffic Police Corridor</span><span class="detail-v">${escapeHtml(inc.police_corridor_status)}</span></div>
    `;
  }

  function renderHospitalPanel() {
    const filterHosp = $('sel108HospitalFilter')?.value || '';
    const queueEl = $('hosp108InboundList');
    const pktEl = $('hosp108PatientPacket');
    if (!queueEl || !pktEl) return;

    const filtered = state108.incidents.filter((i) => !filterHosp || i.hospital_id === filterHosp);
    if (!filtered.length) {
      queueEl.innerHTML = '<div class="segment-item-placeholder">No inbound ambulances for this hospital filter.</div>';
    } else {
      queueEl.innerHTML = filtered
        .map(
          (inc) => `
          <div class="queue-card ${inc.id === state108.activeIncidentId ? 'selected' : ''}" data-inc-id="${escapeHtml(inc.id)}">
            <div class="queue-card-top">
              <span>${escapeHtml(inc.patient_name)} (${escapeHtml(inc.emergency_type)})</span>
              <span class="sev-pill ${escapeHtml(inc.severity)}">${escapeHtml(inc.severity)}</span>
            </div>
            <div class="queue-card-sub">
              🏥 ${escapeHtml(inc.hospital_name)} • 🚑 ${escapeHtml(inc.ambulance?.vehicle_number || inc.assigned_ambulance_id)} • ACK: <strong>${escapeHtml(inc.hospital_ack_status)}</strong>
            </div>
          </div>`
        )
        .join('');
    }

    const inc = getActiveIncident();
    if (!inc) {
      pktEl.innerHTML = '<div class="segment-item-placeholder">Select an inbound incident to inspect pre-arrival triage details & vitals.</div>';
      return;
    }

    const v = inc.vitals || {};
    pktEl.innerHTML = `
      <div class="detail-row"><span class="detail-k">Patient</span><span class="detail-v">${escapeHtml(inc.patient_name)} (${inc.patient_age ?? '?'}y ${escapeHtml(inc.patient_gender)})</span></div>
      <div class="detail-row"><span class="detail-k">Emergency &amp; Blood</span><span class="detail-v">${escapeHtml(inc.emergency_type)} • ${escapeHtml(inc.blood_group)}</span></div>
      <div class="detail-row"><span class="detail-k">Conscious / Breathing</span><span class="detail-v">${escapeHtml(inc.conscious)} / ${escapeHtml(inc.breathing)}</span></div>
      <div class="detail-row"><span class="detail-k">Hospital &amp; ER Status</span><span class="detail-v">${escapeHtml(inc.hospital_name)} [${escapeHtml(inc.hospital_ack_status)}]</span></div>
      <div class="detail-row"><span class="detail-k">Arrival ETA</span><span class="detail-v">${formatEta(inc.eta_sec)} (${Number(inc.distance_km || 0).toFixed(2)} km)</span></div>
      <div class="vitals-mini-grid">
        <div class="vital-box"><div class="vital-lbl">BP</div><div class="vital-val">${escapeHtml(v.bp || 'Pending')}</div></div>
        <div class="vital-box"><div class="vital-lbl">Pulse</div><div class="vital-val">${v.pulse_bpm ?? '—'} bpm</div></div>
        <div class="vital-box"><div class="vital-lbl">SpO₂</div><div class="vital-val">${v.spo2_pct ?? '—'}%</div></div>
      </div>
      <div style="margin-top:7px;font-size:0.74rem;color:#cbd5e1;">
        <strong>Symptoms / Notes:</strong> ${escapeHtml(inc.symptoms_notes || 'None')}<br>
        ${v.emt_notes ? `<strong>EMT Update:</strong> ${escapeHtml(v.emt_notes)}` : ''}
      </div>
    `;
  }

  function renderDriverPanel() {
    const sel = $('sel108DriverAmbulance');
    const summaryEl = $('driver108MissionSummary');
    if (!sel || !summaryEl) return;

    const inc = getActiveIncident();
    const preferredAmb = state108.lastKnownDriverAmbId || inc?.assigned_ambulance_id || state108.fleet[0]?.id || '';
    sel.innerHTML = state108.fleet
      .map(
        (a) =>
          `<option value="${escapeHtml(a.id)}">${escapeHtml(a.vehicle_number)} (${escapeHtml(a.vehicle_type)}) — ${escapeHtml(a.status)}</option>`
      )
      .join('');
    if (preferredAmb && state108.fleet.some((a) => a.id === preferredAmb)) {
      sel.value = preferredAmb;
    }

    if (!inc) {
      summaryEl.innerHTML = '<div class="segment-item-placeholder">No active dispatch mission yet.</div>';
      return;
    }
    const route = inc.active_leg === 'TO_HOSPITAL' ? inc.route_to_hospital : inc.route_to_patient;
    const nextDir = route?.directions?.[0]?.street || 'City Street';
    summaryEl.innerHTML = `
      <div class="detail-row"><span class="detail-k">Case / Token</span><span class="detail-v">${escapeHtml(inc.tracking_token)} (${escapeHtml(inc.status)})</span></div>
      <div class="detail-row"><span class="detail-k">Current Leg</span><span class="detail-v">${inc.active_leg === 'TO_HOSPITAL' ? 'LEG 2 -> HOSPITAL' : 'LEG 1 -> PATIENT PICKUP'}</span></div>
      <div class="detail-row"><span class="detail-k">Pickup Location</span><span class="detail-v">${escapeHtml(inc.pickup_address)}</span></div>
      <div class="detail-row"><span class="detail-k">Destination Hospital</span><span class="detail-v">${escapeHtml(inc.hospital_name)}</span></div>
      <div class="detail-row"><span class="detail-k">Next Turn / Street</span><span class="detail-v">${escapeHtml(nextDir)}</span></div>
      <div class="detail-row"><span class="detail-k">Live Speed / ETA</span><span class="detail-v">${Math.round(inc.ambulance?.speed_kmh || 0)} km/h • ${formatEta(inc.eta_sec)}</span></div>
    `;
  }

  function renderPolicePanel() {
    const alertsEl = $('police108AlertsList');
    const streetsEl = $('police108StreetsList');
    if (!alertsEl || !streetsEl) return;

    const alerted = state108.incidents.filter((i) => !['COMPLETED', 'CANCELLED'].includes(i.status));
    if (!alerted.length) {
      alertsEl.innerHTML = '<div class="segment-item-placeholder">No active emergency corridor alerts.</div>';
    } else {
      alertsEl.innerHTML = alerted
        .map(
          (inc) => `
          <div class="queue-card ${inc.id === state108.activeIncidentId ? 'selected' : ''}" data-inc-id="${escapeHtml(inc.id)}">
            <div class="queue-card-top">
              <span>🚓 ${escapeHtml(inc.ambulance?.vehicle_number || inc.assigned_ambulance_id)} -> ${escapeHtml(inc.hospital_name)}</span>
              <span class="sev-pill ${inc.police_corridor_status === 'CORRIDOR_CLEAR' ? 'FREE' : 'CRITICAL'}">${escapeHtml(inc.police_corridor_status)}</span>
            </div>
            <div class="queue-card-sub">Token ${escapeHtml(inc.tracking_token)} • ETA ${formatEta(inc.eta_sec)}</div>
          </div>`
        )
        .join('');
    }

    const inc = getActiveIncident();
    if (!inc || !(inc.police_corridor_streets || []).length) {
      streetsEl.innerHTML = '<div class="segment-item-placeholder">Select an active dispatch to inspect street bottlenecks.</div>';
      return;
    }

    streetsEl.innerHTML = inc.police_corridor_streets
      .slice(0, 10)
      .map(
        (s) => `
        <div class="segment-item">
          <div class="seg-left">
            <span class="seg-dot ${escapeHtml(s.congestion_level || 'normal')}"></span>
            <span class="seg-street">${escapeHtml(s.street)}</span>
          </div>
          <span class="seg-meta">${escapeHtml((s.congestion_level || 'normal').toUpperCase())}</span>
        </div>`
      )
      .join('');
  }

  function renderFleetPanel() {
    const rosterEl = $('fleet108RosterList');
    const incsEl = $('fleet108IncidentsList');
    if (!rosterEl || !incsEl) return;

    rosterEl.innerHTML = state108.fleet
      .map((a) => {
        const badgeCls = a.status === 'FREE' ? 'FREE' : 'BUSY';
        return `
        <div class="queue-card" data-amb-id="${escapeHtml(a.id)}">
          <div class="queue-card-top">
            <span>🚑 ${escapeHtml(a.vehicle_number)} • ${escapeHtml(a.vehicle_type)}</span>
            <span class="sev-pill ${badgeCls}">${escapeHtml(a.status)}</span>
          </div>
          <div class="queue-card-sub">Driver: ${escapeHtml(a.driver_name)} • Crew: ${escapeHtml(a.paramedic_name)}</div>
        </div>`;
      })
      .join('');

    if (!state108.incidents.length) {
      incsEl.innerHTML = '<div class="segment-item-placeholder">No 108 requests recorded in this city yet.</div>';
    } else {
      incsEl.innerHTML = state108.incidents
        .map(
          (inc) => `
          <div class="queue-card ${inc.id === state108.activeIncidentId ? 'selected' : ''}" data-inc-id="${escapeHtml(inc.id)}">
            <div class="queue-card-top">
              <span>${escapeHtml(inc.tracking_token)} • ${escapeHtml(inc.patient_name)}</span>
              <span class="sev-pill ${escapeHtml(inc.severity)}">${escapeHtml(inc.status)}</span>
            </div>
            <div class="queue-card-sub">${escapeHtml(inc.hospital_name)} • Police: ${escapeHtml(inc.police_corridor_status)}</div>
          </div>`
        )
        .join('');
    }
  }

  function renderRightSideHospitalAndAudit() {
    const inc = getActiveIncident();
    const ackBadge = $('summary108HospAck');
    const card = $('summary108HospitalCard');
    const feed = $('audit108Feed');

    if (ackBadge) ackBadge.textContent = inc ? inc.hospital_ack_status : 'STANDBY';
    if (card) {
      if (!inc) {
        card.innerHTML = '<div class="segment-item-placeholder">Pre-arrival patient details &amp; vitals appear here immediately after 108 dispatch.</div>';
      } else {
        const v = inc.vitals || {};
        card.innerHTML = `
          <div class="detail-row"><span class="detail-k">Patient</span><span class="detail-v">${escapeHtml(inc.patient_name)} (${escapeHtml(inc.severity)})</span></div>
          <div class="detail-row"><span class="detail-k">Emergency</span><span class="detail-v">${escapeHtml(inc.emergency_type)}</span></div>
          <div class="detail-row"><span class="detail-k">BP / Pulse / SpO₂</span><span class="detail-v">${escapeHtml(v.bp || '—')} • ${v.pulse_bpm ?? '—'} • ${v.spo2_pct ?? '—'}%</span></div>
          <div class="detail-row"><span class="detail-k">Hospital ER</span><span class="detail-v">${escapeHtml(inc.hospital_name)}</span></div>
          <div class="detail-row"><span class="detail-k">Police Corridor</span><span class="detail-v">${escapeHtml(inc.police_corridor_status)}</span></div>
        `;
      }
    }

    if (feed) {
      const events = inc?.audit_events || [];
      if (!events.length) {
        feed.innerHTML = `
          <div class="log-entry system">
            <span class="log-time">[System]</span>
            <span class="log-msg">WebSocket stream active. Ready for 108 emergency requests.</span>
          </div>`;
      } else {
        feed.innerHTML = events
          .slice()
          .reverse()
          .map(
            (ev) => `
            <div class="log-entry ${ev.actor_role === 'TRAFFIC_POLICE' ? 'replan' : ev.actor_role === 'HOSPITAL' ? 'success' : 'system'}">
              <span class="log-time">[${formatTime(ev.created_at)} ${escapeHtml(ev.actor_role)}]</span>
              <span class="log-msg">${escapeHtml(ev.message)}</span>
            </div>`
          )
          .join('');
      }
    }
  }

  function renderMapLayers() {
    if (!state108.map) return;
    state108.baseRoadsLayer.clearLayers();
    state108.routeLayer.clearLayers();
    state108.closuresLayer.clearLayers();
    state108.fleetLayer.clearLayers();
    state108.markersLayer.clearLayers();

    const inc = getActiveIncident();
    const blockedSet = new Set(inc?.blocked_edges || []);

    // Subtle city street mesh
    if (state108.cityGraph?.edges) {
      const drawn = new Set();
      for (const e of state108.cityGraph.edges) {
        const key = e.u < e.v ? `${e.u}-${e.v}` : `${e.v}-${e.u}`;
        if (drawn.has(key) && !e.oneway) continue;
        drawn.add(key);

        const isBlocked = blockedSet.has(e.id);
        const color = isBlocked ? CONGESTION_COLORS.blocked : '#334155';
        const line = L.polyline(e.geometry, {
          color,
          weight: isBlocked ? 5 : 2,
          opacity: isBlocked ? 0.95 : 0.45,
          dashArray: isBlocked ? '6, 6' : null,
        });
        line.addTo(state108.baseRoadsLayer);

        if (isBlocked) {
          const mid = e.geometry[Math.floor(e.geometry.length / 2)];
          if (mid) {
            L.marker(mid, { icon: makePinIcon('⛔', 'closure') })
              .bindPopup(`<strong>Road Closure:</strong> ${escapeHtml(e.name)}`)
              .addTo(state108.closuresLayer);
          }
        }
      }
    }

    // Hospitals
    state108.hospitals.forEach((h) => {
      const isTarget = inc && inc.hospital_id === h.id;
      L.marker([h.lat, h.lon], {
        icon: makePinIcon('🏥', isTarget ? 'hospital' : ''),
      })
        .bindPopup(`<strong>${escapeHtml(h.name)}</strong>${isTarget ? '<br>🎯 Target ER Hospital' : ''}`)
        .addTo(state108.markersLayer);
    });

    // Captured caller pickup location (when in caller mode or before request)
    if (state108.capturedPickup && (!inc || state108.selectedRole === 'caller')) {
      L.marker([state108.capturedPickup.lat, state108.capturedPickup.lon], {
        icon: makePinIcon('📍', 'emergency'),
      })
        .bindPopup(`<strong>Emergency Pickup Point:</strong><br>${escapeHtml(state108.capturedPickup.address)}`)
        .addTo(state108.markersLayer);
    }

    // Active incident pickup + routes
    if (inc) {
      L.marker([inc.pickup_lat, inc.pickup_lon], {
        icon: makePinIcon('📍', 'emergency'),
      })
        .bindPopup(`<strong>Patient:</strong> ${escapeHtml(inc.patient_name)}<br>${escapeHtml(inc.emergency_type)}`)
        .addTo(state108.markersLayer);

      const leg1Pts = inc.route_to_patient?.polyline || [];
      const leg2Pts = inc.route_to_hospital?.polyline || [];
      if (leg1Pts.length >= 2) {
        L.polyline(leg1Pts, {
          color: '#38bdf8',
          weight: inc.active_leg === 'TO_PATIENT' ? 6 : 3,
          opacity: inc.active_leg === 'TO_PATIENT' ? 0.92 : 0.45,
          dashArray: inc.active_leg === 'TO_PATIENT' ? '9, 7' : '4, 6',
        }).addTo(state108.routeLayer);
      }
      if (leg2Pts.length >= 2) {
        const leg2Color = inc.police_corridor_status === 'CORRIDOR_CLEAR' ? '#10b981' : '#f43f5e';
        L.polyline(leg2Pts, {
          color: leg2Color,
          weight: inc.active_leg === 'TO_HOSPITAL' ? 6 : 4,
          opacity: 0.92,
        }).addTo(state108.routeLayer);
      }
    }

    // Fleet ambulances live pins
    state108.fleet.forEach((amb) => {
      const isFree = amb.status === 'FREE';
      const isAssignedToCurrent = inc && inc.assigned_ambulance_id === amb.id;
      const cls = isAssignedToCurrent ? 'ambulance-live' : isFree ? 'fleet-free' : 'fleet-busy';
      L.marker([amb.lat, amb.lon], {
        icon: makePinIcon('🚑', cls),
        zIndexOffset: isAssignedToCurrent ? 900 : 300,
      })
        .bindPopup(
          `<strong>${escapeHtml(amb.vehicle_number)}</strong> (${escapeHtml(amb.vehicle_type)})<br>Status: <strong>${escapeHtml(amb.status)}</strong><br>Driver: ${escapeHtml(amb.driver_name)}`
        )
        .addTo(state108.fleetLayer);
    });
  }

  function fitMapToActiveMission() {
    if (!state108.map) return;
    const inc = getActiveIncident();
    if (!inc) {
      if (state108.cityGraph?.bounds) {
        const b = state108.cityGraph.bounds;
        state108.map.fitBounds(
          [
            [b.min_lat, b.min_lon],
            [b.max_lat, b.max_lon],
          ],
          { padding: [24, 24] }
        );
      }
      return;
    }

    const pts = [];
    (inc.route_to_patient?.polyline || []).forEach((p) => pts.push(p));
    (inc.route_to_hospital?.polyline || []).forEach((p) => pts.push(p));
    pts.push([inc.pickup_lat, inc.pickup_lon]);
    pts.push([inc.hospital_lat, inc.hospital_lon]);
    if (inc.ambulance) pts.push([inc.ambulance.lat, inc.ambulance.lon]);
    if (pts.length >= 2) {
      state108.map.fitBounds(L.latLngBounds(pts), { padding: [36, 36] });
    }
  }

  // --- Event Binding ---
  function bindEvents() {
    $('role108Nav')?.addEventListener('click', (e) => {
      const btn = e.target.closest('.role-tab');
      if (btn && btn.dataset.role) switchRole(btn.dataset.role);
    });

    $('sel108City')?.addEventListener('change', (e) => {
      state108.capturedPickup = null;
      state108.activeIncidentId = null;
      loadCityAndFleet(e.target.value, true);
    });

    $('sel108ActiveIncident')?.addEventListener('change', (e) => {
      state108.activeIncidentId = e.target.value || null;
      renderAll();
      fitMapToActiveMission();
    });

    $('btn108QuickReset')?.addEventListener('click', resetCityFleet);
    $('btn108FleetReset')?.addEventListener('click', resetCityFleet);

    // Caller events
    $('btn108UseGPS')?.addEventListener('click', captureCallerGps);
    $('btn108FillSample')?.addEventListener('click', fillSampleEmergency);
    $('btn108Geocode')?.addEventListener('click', geocodePickupAddress);
    $('inp108Address')?.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') geocodePickupAddress();
    });
    $('btn108SubmitRequest')?.addEventListener('click', submitEmergencyRequest);

    // Family events
    $('btn108TrackLookup')?.addEventListener('click', lookupTrackingToken);
    $('btn108CopyFamilyLink')?.addEventListener('click', () => {
      const inc = getActiveIncident();
      if (!inc) return;
      const url = getDeepLinkUrl('family', { incident: inc.tracking_token });
      navigator.clipboard?.writeText(url).catch(() => {});
      toast('Shareable Family Tracking URL copied to clipboard!', 'success');
    });
    $('btn108OpenFamilyTab')?.addEventListener('click', () => {
      const inc = getActiveIncident();
      window.open(getDeepLinkUrl('family', inc ? { incident: inc.tracking_token } : {}), '_blank');
    });

    // Hospital events
    $('sel108HospitalFilter')?.addEventListener('change', renderHospitalPanel);
    $('hosp108InboundList')?.addEventListener('click', (e) => {
      const card = e.target.closest('.queue-card[data-inc-id]');
      if (card) {
        state108.activeIncidentId = card.dataset.incId;
        renderAll();
        fitMapToActiveMission();
      }
    });
    $('btn108AckBed')?.addEventListener('click', () => sendHospitalAck('BED_CONFIRMED'));
    $('btn108AckIcu')?.addEventListener('click', () => sendHospitalAck('ICU_READY'));
    $('btn108AckDivert')?.addEventListener('click', () => sendHospitalAck('DIVERT_REQUESTED'));

    // Driver / EMT events
    $('sel108DriverAmbulance')?.addEventListener('change', (e) => {
      const ambId = e.target.value;
      state108.lastKnownDriverAmbId = ambId;
      const amb = state108.fleet.find((a) => a.id === ambId);
      if (amb?.current_incident_id) {
        state108.activeIncidentId = amb.current_incident_id;
      }
      renderAll();
    });
    $('btn108DriverAutoDrive')?.addEventListener('click', toggleAutoDrive);
    $('btn108DriverStepGps')?.addEventListener('click', stepGpsForward);
    $('btn108DriverRoadblock')?.addEventListener('click', () => reportRouteRoadblock('AMBULANCE'));
    $('btn108StatusEnRoute')?.addEventListener('click', () => advanceMissionStatus('en_route'));
    $('btn108StatusArrivedScene')?.addEventListener('click', () => advanceMissionStatus('arrived_scene'));
    $('btn108StatusPickedUp')?.addEventListener('click', () => advanceMissionStatus('patient_picked_up'));
    $('btn108StatusArrivedHospital')?.addEventListener('click', () => advanceMissionStatus('arrived_hospital'));
    $('btn108StatusComplete')?.addEventListener('click', () => advanceMissionStatus('complete'));
    $('btn108PushVitals')?.addEventListener('click', pushEmtVitals);

    // Police events
    $('police108AlertsList')?.addEventListener('click', (e) => {
      const card = e.target.closest('.queue-card[data-inc-id]');
      if (card) {
        state108.activeIncidentId = card.dataset.incId;
        renderAll();
        fitMapToActiveMission();
      }
    });
    $('btn108PoliceClearing')?.addEventListener('click', () => sendPoliceAction('CLEARING', false));
    $('btn108PoliceGreenWave')?.addEventListener('click', () => sendPoliceAction('CORRIDOR_CLEAR', true));
    $('btn108PoliceBlockStreet')?.addEventListener('click', () => reportRouteRoadblock('TRAFFIC_POLICE'));

    // Fleet tab + multi-window launchers
    ['btnLaunchTabFamily', 'btnLaunchTabHospital', 'btnLaunchTabPolice', 'btnLaunchTabDriver'].forEach((id) => {
      $(id)?.addEventListener('click', (e) => {
        const role = e.currentTarget.dataset.openRole;
        const inc = getActiveIncident();
        const extra = inc ? { incident: inc.tracking_token } : {};
        window.open(getDeepLinkUrl(role, extra), '_blank');
      });
    });

    $('fleet108RosterList')?.addEventListener('click', (e) => {
      const card = e.target.closest('.queue-card[data-amb-id]');
      if (!card) return;
      state108.lastKnownDriverAmbId = card.dataset.ambId;
      const amb = state108.fleet.find((a) => a.id === card.dataset.ambId);
      if (amb?.current_incident_id) state108.activeIncidentId = amb.current_incident_id;
      switchRole('driver');
    });

    $('fleet108IncidentsList')?.addEventListener('click', (e) => {
      const card = e.target.closest('.queue-card[data-inc-id]');
      if (card) {
        state108.activeIncidentId = card.dataset.incId;
        renderAll();
        fitMapToActiveMission();
      }
    });

    $('btn108FitBounds')?.addEventListener('click', fitMapToActiveMission);
  }

  // --- Lifecycle Activation ---
  async function onActivate() {
    initMapIfNeeded();
    setTimeout(() => state108.map?.invalidateSize(), 100);
    connectWebSocket();

    if (!state108.initialized) {
      state108.initialized = true;
      bindEvents();

      const params = new URLSearchParams(window.location.search);
      const roleParam = params.get('role');
      const incParam = params.get('incident');
      const hospParam = params.get('hospital_id');
      const ambParam = params.get('ambulance_id');

      if (ambParam) state108.lastKnownDriverAmbId = ambParam;
      await loadCityAndFleet(state108.cityId, true);

      if (incParam) {
        const hit = state108.incidents.find(
          (i) => i.tracking_token.toUpperCase() === incParam.toUpperCase() || i.id === incParam
        );
        if (hit) {
          state108.activeIncidentId = hit.id;
        } else {
          // Cross-city token lookup
          try {
            const all = await apiJson('/api/108/incidents');
            const remoteHit = (all.incidents || []).find(
              (i) => i.tracking_token.toUpperCase() === incParam.toUpperCase() || i.id === incParam
            );
            if (remoteHit) {
              await loadCityAndFleet(remoteHit.city_id, true);
              state108.activeIncidentId = remoteHit.id;
            }
          } catch {
            // ignore
          }
        }
      }

      if (hospParam && $('sel108HospitalFilter')) {
        $('sel108HospitalFilter').value = hospParam;
      }

      if (roleParam && ['caller', 'family', 'hospital', 'driver', 'police', 'fleet'].includes(roleParam)) {
        switchRole(roleParam);
      } else {
        renderAll();
      }
      fitMapToActiveMission();
    } else {
      await refreshState();
    }
  }

  window.Dispatch108App = {
    onActivate,
    switchRole,
    refreshState,
  };
})();
