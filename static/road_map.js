/**
 * Real-World OpenStreetMap Road Network Module (Option B)
 * Provides minimal-input 1-tap dispatch, live traffic visualization,
 * 9 custom AI search algorithms, animated street exploration,
 * dynamic roadblock replanning, and multi-algorithm comparison charts.
 */

(() => {
  'use strict';

  const ALGO_SHORT_LABELS = {
    astar: 'A*',
    bidirectional_astar: 'Bi-A*',
    weighted_astar: 'W-A*',
    dijkstra: 'Dijkstra',
    bidirectional_dijkstra: 'Bi-Dijk',
    greedy: 'Greedy',
    beam: 'Beam',
    bfs: 'BFS',
    dfs: 'DFS',
  };

  const CONGESTION_COLORS = {
    normal: '#10b981',
    slow: '#f59e0b',
    jam: '#ef4444',
  };

  const roadState = {
    initialized: false,
    map: null,
    tileLayer: null,
    baseRoadsLayer: null,
    exploredLayer: null,
    routeLayer: null,
    markersLayer: null,
    closuresLayer: null,
    agentMarker: null,

    cities: [],
    cityId: 'bengaluru_indiranagar',
    cityGraph: null,

    // Minimal-input endpoints (origin & hospital auto-selected when null)
    origin: null,          // null = Auto nearest EMS station
    accident: null,        // { lat, lon, node_id }
    hospitalId: '',        // '' = Auto fastest-ETA hospital
    includeWaypoint: true,

    algorithm: 'astar',
    trafficScenario: 'rush_hour',
    optimizeBy: 'time',
    blockedEdges: new Set(),

    // Interaction modes
    pickOriginMode: false,
    blockStreetMode: false,

    // Active solution & animation
    lastResult: null,
    exploredEdges: [],
    pathEdges: [],
    polyline: [],          // [[lat, lon], ...]
    waypointSplitIdx: 0,
    waypointReached: false,

    phase: 'idle',         // 'idle' | 'exploring' | 'tracing' | 'transit' | 'paused'
    exploreIdx: 0,
    traceIdx: 0,
    polyIdx: 0,
    subStep: 0.0,
    speed: 5,
    isInstant: false,
    rafId: null,
  };

  // --- DOM References ---
  const roadCitySelect = document.getElementById('roadCitySelect');
  const roadCustomLocationInput = document.getElementById('roadCustomLocationInput');
  const btnLoadLiveOsm = document.getElementById('btnLoadLiveOsm');
  const roadNetworkStats = document.getElementById('roadNetworkStats');

  const roadOriginSummary = document.getElementById('roadOriginSummary');
  const roadCurrentLocInput = document.getElementById('roadCurrentLocInput');
  const roadStreetSuggestions = document.getElementById('roadStreetSuggestions');
  const btnSetCurrentLoc = document.getElementById('btnSetCurrentLoc');
  const roadAccidentSummary = document.getElementById('roadAccidentSummary');
  const roadHospitalSummary = document.getElementById('roadHospitalSummary');
  const roadHospitalOverride = document.getElementById('roadHospitalOverride');
  const roadToggleWaypoint = document.getElementById('roadToggleWaypoint');

  const btnRoadUseGps = document.getElementById('btnRoadUseGps');
  const btnRoadPickOrigin = document.getElementById('btnRoadPickOrigin');
  const btnRoadAutoOrigin = document.getElementById('btnRoadAutoOrigin');

  const roadAlgorithmSelect = document.getElementById('roadAlgorithmSelect');
  const roadTrafficSelect = document.getElementById('roadTrafficSelect');
  const roadOptimizeSelect = document.getElementById('roadOptimizeSelect');

  const btnRoadDropBlock = document.getElementById('btnRoadDropBlock');
  const btnRoadBlockTool = document.getElementById('btnRoadBlockTool');
  const btnRoadClearBlocks = document.getElementById('btnRoadClearBlocks');
  const roadBlockedCount = document.getElementById('roadBlockedCount');

  const btnRoadRun = document.getElementById('btnRoadRun');
  const btnRoadPause = document.getElementById('btnRoadPause');
  const btnRoadStep = document.getElementById('btnRoadStep');
  const btnRoadStop = document.getElementById('btnRoadStop');
  const roadSpeedSlider = document.getElementById('roadSpeedSlider');
  const roadSpeedLabel = document.getElementById('roadSpeedLabel');
  const roadCheckInstant = document.getElementById('roadCheckInstant');

  const roadHudText = document.getElementById('roadHudText');
  const roadReplanBanner = document.getElementById('roadReplanBanner');
  const roadReplanText = document.getElementById('roadReplanText');

  const roadKpiEta = document.getElementById('roadKpiEta');
  const roadKpiDelay = document.getElementById('roadKpiDelay');
  const roadKpiDist = document.getElementById('roadKpiDist');
  const roadKpiHops = document.getElementById('roadKpiHops');
  const roadKpiNodes = document.getElementById('roadKpiNodes');
  const roadKpiTime = document.getElementById('roadKpiTime');
  const roadOptimalityTag = document.getElementById('roadOptimalityTag');
  const roadOptimalityDesc = document.getElementById('roadOptimalityDesc');

  const roadHospitalRankList = document.getElementById('roadHospitalRankList');
  const roadDirectionsList = document.getElementById('roadDirectionsList');
  const roadApproachDistanceBadge = document.getElementById('roadApproachDistanceBadge');
  const roadSurvivalBadge = document.getElementById('roadSurvivalBadge');
  const roadApproachSteps = document.getElementById('roadApproachSteps');
  const roadApproachDisclaimer = document.getElementById('roadApproachDisclaimer');
  const roadActivityLog = document.getElementById('roadActivityLog');
  const btnRoadClearLog = document.getElementById('btnRoadClearLog');

  // Shared Helpers
  function toast(msg, type = 'info') {
    if (window.PlannerUtils?.showToast) {
      window.PlannerUtils.showToast(msg, type);
    }
  }

  function logRoad(msg, type = 'info') {
    const now = new Date();
    const timeStr = now.toTimeString().split(' ')[0];
    const entry = document.createElement('div');
    entry.className = `log-entry ${type}`;
    entry.innerHTML = `<span class="log-time">[${timeStr}]</span> <span class="log-msg">${msg}</span>`;
    roadActivityLog.appendChild(entry);
    roadActivityLog.scrollTop = roadActivityLog.scrollHeight;
  }

  function formatEta(sec) {
    if (sec === null || sec === undefined || !isFinite(sec)) return 'Unreachable';
    if (sec < 60) return `${Math.round(sec)}s`;
    const mins = Math.floor(sec / 60);
    const rem = Math.round(sec % 60);
    return `${mins}m ${rem}s`;
  }

  function makeIcon(emoji, cls = '') {
    return L.divIcon({
      className: 'road-pin-marker',
      html: `<div class="pin-bubble ${cls}">${emoji}</div>`,
      iconSize: [32, 32],
      iconAnchor: [16, 16],
    });
  }

  function computeCongestionLevel(edge) {
    if (roadState.blockedEdges.has(edge.id)) return 'blocked';
    const rush = Number(edge.rush_factor || 1.5);
    let factor = rush;
    if (roadState.trafficScenario === 'free_flow') factor = 1.0;
    else if (roadState.trafficScenario === 'moderate') factor = 1.0 + 0.45 * Math.max(0, rush - 1.0);
    else if (roadState.trafficScenario === 'storm') factor = 1.35 * Math.max(1.0, rush);

    if (factor >= 2.2) return 'jam';
    if (factor >= 1.45) return 'slow';
    return 'normal';
  }

  // --- Map Initialization ---
  function initLeafletMap() {
    if (roadState.map) return;

    roadState.map = L.map('roadMap', {
      center: [12.97, 77.64],
      zoom: 15,
      zoomControl: true,
    });

    roadState.tileLayer = L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution: '&copy; OpenStreetMap contributors',
    });
    roadState.tileLayer.addTo(roadState.map);

    roadState.baseRoadsLayer = L.layerGroup().addTo(roadState.map);
    roadState.exploredLayer = L.layerGroup().addTo(roadState.map);
    roadState.routeLayer = L.layerGroup().addTo(roadState.map);
    roadState.closuresLayer = L.layerGroup().addTo(roadState.map);
    roadState.markersLayer = L.layerGroup().addTo(roadState.map);

    roadState.map.on('click', (e) => {
      if (roadState.blockStreetMode) {
        return; // Street click handlers handle road closures
      }
      if (roadState.pickOriginMode) {
        roadState.origin = { lat: e.latlng.lat, lon: e.latlng.lng };
        roadState.pickOriginMode = false;
        btnRoadPickOrigin.classList.remove('active');
        roadOriginSummary.textContent = `Custom (${e.latlng.lat.toFixed(4)}, ${e.latlng.lng.toFixed(4)})`;
        logRoad(`Custom ambulance origin placed at (${e.latlng.lat.toFixed(4)}, ${e.latlng.lng.toFixed(4)})`, 'system');
        drawCityMarkers();
        runRoadDispatch();
        return;
      }

      // Default 1-tap UX: click map to set Accident Pin & auto-dispatch!
      roadState.accident = { lat: e.latlng.lat, lon: e.latlng.lng };
      roadAccidentSummary.textContent = `(${e.latlng.lat.toFixed(4)}, ${e.latlng.lng.toFixed(4)})`;
      logRoad(`Emergency pin dropped at (${e.latlng.lat.toFixed(4)}, ${e.latlng.lng.toFixed(4)})`, 'system');
      runRoadDispatch();
    });
  }

  // --- Load Cities & Street Graph ---
  async function loadCityList() {
    try {
      const res = await fetch('/api/road/cities');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      roadState.cities = await res.json();

      roadCitySelect.innerHTML = roadState.cities
        .map((c) => `<option value="${c.id}">${c.name} (${c.node_count} nodes)</option>`)
        .join('');

      if (roadState.cities.length > 0) {
        const hasDefault = roadState.cities.some((c) => c.id === roadState.cityId);
        if (!hasDefault) roadState.cityId = roadState.cities[0].id;
        roadCitySelect.value = roadState.cityId;
        await loadCityGraph(roadState.cityId);
      }
    } catch (err) {
      logRoad(`Could not list cities: ${err.message}`, 'hazard');
    }
  }

  async function applyLoadedCityGraph(graph, preserveOrigin = null) {
    roadState.cityId = graph.id;
    roadState.cityGraph = graph;
    roadState.blockedEdges.clear();
    roadBlockedCount.textContent = '0';
    roadState.origin = preserveOrigin;
    roadState.hospitalId = '';
    roadState.accident = { ...graph.default_accident };

    roadNetworkStats.textContent = `${Object.keys(graph.nodes).length} intersections • ${graph.edges.length} road edges • ${graph.hospitals.length} hospitals`;
    roadOriginSummary.textContent = preserveOrigin
      ? (preserveOrigin.name || `(${preserveOrigin.lat.toFixed(4)}, ${preserveOrigin.lon.toFixed(4)})`)
      : 'Auto: Nearest EMS Station';
    roadAccidentSummary.textContent = `Default (${roadState.accident.lat.toFixed(4)}, ${roadState.accident.lon.toFixed(4)})`;
    roadHospitalSummary.textContent = 'Auto: Fastest Nearby';

    if (roadStreetSuggestions && Array.isArray(graph.street_anchors)) {
      roadStreetSuggestions.innerHTML = graph.street_anchors
        .map((a) => `<option value="${a.name}"></option>`)
        .join('');
    }

    roadHospitalOverride.innerHTML =
      `<option value="">✨ Auto-Select Fastest Nearby Hospital</option>` +
      graph.hospitals
        .map((h) => `<option value="${h.id}">🏥 ${h.name}</option>`)
        .join('');

    if (roadState.map) {
      roadState.map.setView([graph.center.lat, graph.center.lon], 15);
      const b = graph.bounds;
      roadState.map.fitBounds([
        [b.min_lat, b.min_lon],
        [b.max_lat, b.max_lon],
      ], { padding: [24, 24] });
    }

    resetRoadAnimation();
    renderBaseRoadNetwork();
    drawCityMarkers();
    logRoad(`Loaded OSM street graph: ${graph.name}`, 'system');
    await runRoadDispatch();
  }

  async function loadCityGraph(cityId) {
    try {
      const res = await fetch(`/api/road/cities/${encodeURIComponent(cityId)}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const graph = await res.json();
      await applyLoadedCityGraph(graph, null);
    } catch (err) {
      toast(`Failed to load city map: ${err.message}`, 'error');
      logRoad(`Failed loading city '${cityId}': ${err.message}`, 'hazard');
    }
  }

  function renderBaseRoadNetwork() {
    if (!roadState.baseRoadsLayer || !roadState.cityGraph) return;
    roadState.baseRoadsLayer.clearLayers();
    roadState.closuresLayer.clearLayers();

    // Render unique undirected geometry lines cleanly for crisp traffic view
    const drawnPairs = new Set();
    for (const edge of roadState.cityGraph.edges) {
      const pairKey = edge.u < edge.v ? `${edge.u}-${edge.v}` : `${edge.v}-${edge.u}`;
      if (drawnPairs.has(pairKey) && !edge.oneway) continue;
      drawnPairs.add(pairKey);

      const level = computeCongestionLevel(edge);
      const isBlocked = level === 'blocked';
      const color = isBlocked ? '#dc2626' : (CONGESTION_COLORS[level] || '#10b981');
      const opacity = isBlocked ? 0.9 : (level === 'normal' ? 0.35 : 0.65);
      const weight = isBlocked ? 5 : (edge.highway.includes('primary') || edge.highway.includes('trunk') ? 4.5 : 2.5);

      const line = L.polyline(edge.geometry, {
        color,
        weight,
        opacity,
        dashArray: isBlocked ? '6, 6' : null,
      });

      line.bindTooltip(
        `${edge.name} (${edge.highway}) • ${edge.length_m}m • ${isBlocked ? 'CLOSED' : level.toUpperCase()}`,
        { sticky: true }
      );

      line.on('click', (ev) => {
        if (roadState.blockStreetMode || ev.originalEvent?.shiftKey) {
          L.DomEvent.stopPropagation(ev);
          toggleEdgeClosure(edge);
        }
      });

      line.addTo(roadState.baseRoadsLayer);

      if (isBlocked && edge.geometry.length > 0) {
        const mid = edge.geometry[Math.floor(edge.geometry.length / 2)];
        L.marker(mid, { icon: makeIcon('⛔', 'closure') })
          .bindPopup(`<b>Road Closed:</b> ${edge.name}`)
          .addTo(roadState.closuresLayer);
      }
    }
  }

  function drawCityMarkers(activeResult = null) {
    if (!roadState.markersLayer || !roadState.cityGraph) return;
    roadState.markersLayer.clearLayers();

    // Dispatch stations (subtle hubs)
    for (const st of roadState.cityGraph.dispatch_stations) {
      const isSelectedOrigin = activeResult && activeResult.origin?.node_id === st.node_id;
      L.circleMarker([st.lat, st.lon], {
        radius: isSelectedOrigin ? 8 : 5,
        color: '#38bdf8',
        fillColor: isSelectedOrigin ? '#10b981' : '#0f172a',
        fillOpacity: 0.9,
        weight: 2,
      })
        .bindPopup(`<b>EMS Station:</b> ${st.name}`)
        .addTo(roadState.markersLayer);
    }

    // Hospitals
    const chosenHospId = activeResult?.hospital?.id || roadState.hospitalId;
    for (const h of roadState.cityGraph.hospitals) {
      const isChosen = h.id === chosenHospId;
      L.marker([h.lat, h.lon], {
        icon: makeIcon('🏥', isChosen ? 'hospital' : ''),
        zIndexOffset: isChosen ? 400 : 100,
      })
        .bindPopup(`<b>${h.name}</b><br>${isChosen ? '✅ Selected Fastest Destination' : 'Click to target in dropdown'}`)
        .addTo(roadState.markersLayer);
    }

    // Origin / Ambulance Start
    const originCoord = activeResult?.origin || roadState.origin || roadState.cityGraph.dispatch_stations[0];
    if (originCoord) {
      L.marker([originCoord.lat, originCoord.lon], {
        icon: makeIcon('🚑', ''),
        zIndexOffset: 300,
      })
        .bindPopup(`<b>Dispatch Origin:</b> ${originCoord.name || 'Ambulance'}`)
        .addTo(roadState.markersLayer);
    }

    // Accident Pin
    if (roadState.includeWaypoint && roadState.accident) {
      L.marker([roadState.accident.lat, roadState.accident.lon], {
        icon: makeIcon('📍', 'emergency'),
        zIndexOffset: 500,
      })
        .bindPopup('<b>Emergency / Accident Site</b><br>Click anywhere on map to move')
        .addTo(roadState.markersLayer);
    }
  }

  // --- Toggle Road Closure & Dynamic Replan ---
  async function toggleEdgeClosure(edge) {
    // Also toggle reverse twin if undirected so both directions close cleanly
    const twins = roadState.cityGraph.edges.filter(
      (e) => e.id === edge.id || (e.u === edge.v && e.v === edge.u && e.name === edge.name)
    );
    const currentlyBlocked = roadState.blockedEdges.has(edge.id);

    for (const tw of twins) {
      if (currentlyBlocked) roadState.blockedEdges.delete(tw.id);
      else roadState.blockedEdges.add(tw.id);
    }

    roadBlockedCount.textContent = String(roadState.blockedEdges.size);
    renderBaseRoadNetwork();

    if (currentlyBlocked) {
      logRoad(`Re-opened street: ${edge.name}`, 'system');
      toast(`Re-opened ${edge.name}`, 'info');
      return;
    }

    logRoad(`⛔ Road closed on ${edge.name} (${edge.id})`, 'hazard');
    toast(`Road blocked: ${edge.name}`, 'error');

    // Check if active route uses this closed street
    const usesClosed = roadState.pathEdges.some((pe) => roadState.blockedEdges.has(pe.id));
    if (usesClosed && roadState.lastResult) {
      await triggerInFlightRoadReplan(edge);
    }
  }

  async function triggerInFlightRoadReplan(closedEdge = null) {
    if (!roadState.lastResult || roadState.polyline.length === 0) {
      toast('Dispatch an ambulance route first!', 'info');
      return;
    }

    const alreadyFinished =
      roadState.phase === 'idle' && roadState.polyIdx >= Math.max(0, roadState.polyline.length - 1);

    // If no specific edge clicked, block an edge ahead on remaining route (or midpoint if finished)
    if (!closedEdge) {
      let targetIdx = 0;
      if (alreadyFinished) {
        targetIdx = Math.floor(roadState.pathEdges.length / 2);
      } else {
        targetIdx = Math.min(
          Math.max(1, Math.floor((roadState.polyIdx / Math.max(1, roadState.polyline.length)) * roadState.pathEdges.length) + 1),
          Math.max(0, roadState.pathEdges.length - 1)
        );
      }
      const targetEdge = roadState.pathEdges[targetIdx];
      if (!targetEdge) {
        toast('No active route segments left to block.', 'info');
        return;
      }
      const twins = roadState.cityGraph.edges.filter(
        (e) => e.id === targetEdge.id || (e.u === targetEdge.v && e.v === targetEdge.u && e.name === targetEdge.name)
      );
      for (const tw of twins) roadState.blockedEdges.add(tw.id);
      roadBlockedCount.textContent = String(roadState.blockedEdges.size);
      renderBaseRoadNetwork();
      closedEdge = targetEdge;
      logRoad(`🚧 Sudden roadblock dropped on ${targetEdge.name}!`, 'hazard');
    }

    if (alreadyFinished) {
      roadReplanBanner.classList.add('active');
      roadReplanText.textContent = `Blocked on ${closedEdge.name}! Re-dispatching detour from origin...`;
      await runRoadDispatch();
      setTimeout(() => roadReplanBanner.classList.remove('active'), 4000);
      return;
    }

    const currentPt = roadState.polyline[Math.min(roadState.polyIdx, roadState.polyline.length - 1)];
    roadState.phase = 'paused';
    cancelAnimationFrame(roadState.rafId);

    roadReplanBanner.classList.add('active');
    roadReplanText.textContent = `Blocked on ${closedEdge.name}! Replanning detour via ${roadState.algorithm.toUpperCase()}...`;

    try {
      const payload = {
        city_id: roadState.cityId,
        current_coord: { lat: currentPt[0], lon: currentPt[1] },
        accident: roadState.includeWaypoint ? roadState.accident : null,
        waypoint_reached: roadState.waypointReached || !roadState.includeWaypoint,
        hospital_id: roadState.lastResult.hospital.id,
        algorithm: roadState.algorithm,
        traffic_scenario: roadState.trafficScenario,
        optimize_by: roadState.optimizeBy,
        blocked_edges: Array.from(roadState.blockedEdges),
      };

      const res = await fetch('/api/road/replan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();

      if (!data.success) {
        roadReplanText.textContent = `⚠️ ${data.message}`;
        logRoad(`⚠️ Replan failed: ${data.message}`, 'hazard');
        toast(data.message, 'error');
        roadState.phase = 'idle';
        btnRoadRun.disabled = false;
        btnRoadPause.disabled = true;
        return;
      }

      // Stitch traveled prefix + newly computed detour
      const pastPolyline = roadState.polyline.slice(0, Math.max(1, roadState.polyIdx + 1));
      roadState.polyline = pastPolyline.concat(data.polyline);
      roadState.pathEdges = data.path_edges;
      roadState.lastResult = data;

      drawRouteEdges(data.path_edges);
      updateRoadMetricsUI(data);

      roadReplanText.textContent = `⚡ Detour active! Remaining ETA: ${formatEta(data.travel_time_sec)} (${data.execution_time_ms.toFixed(1)} ms)`;
      logRoad(`⚡ Dynamic detour via ${data.directions[0]?.street || 'alternate route'}: remaining ETA ${formatEta(data.travel_time_sec)}`, 'replan');
      toast('Live detour computed!', 'success');

      setTimeout(() => roadReplanBanner.classList.remove('active'), 4500);

      roadState.phase = 'transit';
      roadState.rafId = requestAnimationFrame(roadAnimationLoop);
    } catch (err) {
      toast(`Replan error: ${err.message}`, 'error');
      logRoad(`Replan error: ${err.message}`, 'hazard');
    }
  }

  // --- API: Smart Minimal-Input Dispatch ---
  async function runRoadDispatch(fitRoute = false) {
    if (!roadState.cityGraph || !roadState.accident) {
      toast('Click on the city map to set an emergency location first.', 'info');
      return;
    }

    resetRoadAnimation();
    btnRoadRun.disabled = true;

    const payload = {
      city_id: roadState.cityId,
      accident: { lat: roadState.accident.lat, lon: roadState.accident.lon },
      origin: roadState.origin ? { lat: roadState.origin.lat, lon: roadState.origin.lon } : null,
      hospital_id: roadState.hospitalId || null,
      include_accident_waypoint: roadState.includeWaypoint,
      algorithm: roadState.algorithm,
      traffic_scenario: roadState.trafficScenario,
      optimize_by: roadState.optimizeBy,
      blocked_edges: Array.from(roadState.blockedEdges),
    };

    try {
      const res = await fetch('/api/road/dispatch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `HTTP ${res.status}`);
      }
      const data = await res.json();
      roadState.lastResult = data;

      renderHospitalRankings(data.hospital_rankings || [], data.hospital?.id);
      drawCityMarkers(data);

      if (!data.success) {
        roadOptimalityTag.textContent = 'Blocked';
        roadOptimalityDesc.textContent = data.message;
        toast(data.message, 'error');
        logRoad(`❌ ${data.message}`, 'hazard');
        btnRoadRun.disabled = false;
        return;
      }

      const distKm = (data.distance_m / 1000).toFixed(2);
      roadOriginSummary.textContent = data.origin.name;
      if (data.accident_place) {
        roadAccidentSummary.textContent = data.accident_place;
      }
      roadHospitalSummary.textContent = `${data.hospital.name} (${distKm} km • ${formatEta(data.travel_time_sec)})`;
      roadHudText.innerHTML = `🚑 <strong>${data.origin.name}</strong> → ${roadState.includeWaypoint ? '📍 <strong>Accident</strong> → ' : ''}🏥 <strong>${data.hospital.name}</strong> • <strong>${distKm} km</strong> • ETA <strong>${formatEta(data.travel_time_sec)}</strong>`;

      updateRoadMetricsUI(data);

      roadState.exploredEdges = data.explored_edges || [];
      roadState.pathEdges = data.path_edges || [];
      roadState.polyline = data.polyline || [];
      roadState.waypointReached = !roadState.includeWaypoint;

      // Locate split index for waypoint notification during animation
      roadState.waypointSplitIdx = 0;
      if (roadState.includeWaypoint && data.accident) {
        let bestD = Infinity;
        roadState.polyline.forEach((pt, idx) => {
          const d = Math.hypot(pt[0] - data.accident.lat, pt[1] - data.accident.lon);
          if (d < bestD) {
            bestD = d;
            roadState.waypointSplitIdx = idx;
          }
        });
      }

      logRoad(
        `Route solved via ${data.algorithm.toUpperCase()}: ${(data.distance_m / 1000).toFixed(2)} km, ETA ${formatEta(data.travel_time_sec)}, ${data.nodes_expanded} intersections (${data.execution_time_ms.toFixed(2)} ms).`,
        'success'
      );

      if (fitRoute === true && roadState.map && roadState.polyline.length > 1) {
        roadState.map.fitBounds(L.latLngBounds(roadState.polyline), { padding: [55, 55], maxZoom: 16 });
      }

      startRoadAnimation();
    } catch (err) {
      toast(`Dispatch error: ${err.message}`, 'error');
      logRoad(`Dispatch failed: ${err.message}`, 'hazard');
      btnRoadRun.disabled = false;
    }
  }

  function updateRoadMetricsUI(data) {
    const roadKm = (data.distance_m / 1000).toFixed(2);
    const straightKm = data.straight_line_km !== undefined ? Number(data.straight_line_km).toFixed(2) : null;
    roadKpiEta.textContent = formatEta(data.travel_time_sec);
    roadKpiDelay.textContent =
      data.traffic_delay_sec > 1
        ? `+${Math.round(data.traffic_delay_sec)}s traffic delay (Free: ${formatEta(data.free_flow_time_sec)})`
        : `Free-flow (${formatEta(data.free_flow_time_sec)})`;
    roadKpiDist.textContent = `${roadKm} km`;
    roadKpiHops.textContent = straightKm
      ? `Direct: ${straightKm} km • ${data.hops} segments`
      : `${data.hops} street segments`;
    roadKpiNodes.textContent = String(data.nodes_expanded);
    roadKpiTime.textContent = `${data.execution_time_ms.toFixed(2)} ms`;

    roadOptimalityTag.textContent = data.algorithm.toUpperCase();
    roadOptimalityDesc.textContent = data.optimality_guarantee;

    // Update Emergency Approach & Survival Plan Panel
    if (data.approach_plan && roadApproachDistanceBadge && roadSurvivalBadge && roadApproachSteps) {
      const plan = data.approach_plan;
      roadApproachDistanceBadge.innerHTML = `
        <span>Between Places: <strong>${plan.distance_km.toFixed(2)} km</strong> road</span>
        <span style="color:var(--text-secondary);">(${plan.straight_line_km.toFixed(2)} km direct)</span>
      `;
      roadSurvivalBadge.textContent = plan.survival_label;
      roadSurvivalBadge.className = 'survival-window-pill ' + (
        plan.survival_status === 'HIGH_WINDOW'
          ? 'high'
          : plan.survival_status === 'ON_TARGET'
            ? 'moderate'
            : 'critical'
      );
      roadApproachSteps.innerHTML = (plan.approach_steps || [])
        .map((step) => `<div class="approach-step-card">${step}</div>`)
        .join('');
      if (roadApproachDisclaimer && plan.disclaimer) {
        roadApproachDisclaimer.innerHTML = `<em>*${plan.disclaimer}</em>`;
      }
    }

    if (data.directions && data.directions.length > 0) {
      roadDirectionsList.innerHTML = data.directions
        .map(
          (d) => `
          <div class="direction-row">
            <span class="direction-street"><span class="congestion-dot ${d.congestion_level}"></span> ${d.street}</span>
            <span class="direction-meta">${Math.round(d.length_m)}m • ${Math.round(d.travel_time_sec)}s</span>
          </div>`
        )
        .join('');
    }
  }

  function renderHospitalRankings(rankings, selectedId) {
    if (!rankings || rankings.length === 0) return;

    // Enrich dropdown with exact km and ETA for each nearby hospital
    const prevVal = roadHospitalOverride.value;
    roadHospitalOverride.innerHTML =
      `<option value="">✨ Auto-Select Fastest Nearby Hospital</option>` +
      rankings
        .map((h) => {
          const kmLabel = h.reachable ? `${(h.distance_m / 1000).toFixed(2)} km • ${formatEta(h.eta_sec)}` : 'Blocked';
          return `<option value="${h.hospital_id}">🏥 ${h.name} (${kmLabel})</option>`;
        })
        .join('');
    roadHospitalOverride.value = prevVal;

    roadHospitalRankList.innerHTML = rankings
      .slice(0, 4)
      .map(
        (h, i) => `
        <div class="hosp-rank-card ${h.hospital_id === selectedId ? 'selected' : ''}" data-hosp-id="${h.hospital_id}">
          <div class="hosp-rank-top">
            <span>${i === 0 ? '🏆 ' : ''}${h.name}</span>
            <span class="hosp-rank-eta">${h.reachable ? formatEta(h.eta_sec) : 'Blocked'}</span>
          </div>
          <div class="hosp-rank-meta">
            ${h.reachable ? `${(h.distance_m / 1000).toFixed(2)} km road (${(h.straight_line_m / 1000).toFixed(2)} km direct) • +${Math.round(h.traffic_delay_sec)}s delay` : 'No drivable route'}
          </div>
        </div>`
      )
      .join('');

    roadHospitalRankList.querySelectorAll('.hosp-rank-card').forEach((card) => {
      card.addEventListener('click', () => {
        const hid = card.getAttribute('data-hosp-id');
        roadState.hospitalId = hid;
        roadHospitalOverride.value = hid;
        runRoadDispatch(true);
      });
    });
  }

  function drawRouteEdges(edges) {
    roadState.routeLayer.clearLayers();
    if (!edges || edges.length === 0) return;

    // Dark outline casing for contrast
    for (const e of edges) {
      L.polyline(e.geometry, { color: '#090e17', weight: 9, opacity: 0.85 }).addTo(roadState.routeLayer);
    }

    // Congestion-colored core route segments (clickable to close road!)
    for (const e of edges) {
      const color = CONGESTION_COLORS[e.congestion_level] || '#38bdf8';
      const seg = L.polyline(e.geometry, { color, weight: 5, opacity: 0.95 });
      seg.bindTooltip(`Route: ${e.name} • ${Math.round(e.length_m)}m (${Math.round(e.travel_time_sec)}s) — Click to simulate roadblock`);
      seg.on('click', (ev) => {
        L.DomEvent.stopPropagation(ev);
        toggleEdgeClosure(e);
      });
      seg.addTo(roadState.routeLayer);
    }
  }

  // --- Road Animation Loop ---
  function resetRoadAnimation() {
    cancelAnimationFrame(roadState.rafId);
    roadState.phase = 'idle';
    roadState.exploreIdx = 0;
    roadState.traceIdx = 0;
    roadState.polyIdx = 0;
    roadState.subStep = 0.0;
    roadState.waypointReached = false;

    if (roadState.exploredLayer) roadState.exploredLayer.clearLayers();
    if (roadState.routeLayer) roadState.routeLayer.clearLayers();
    if (roadState.agentMarker && roadState.map) {
      roadState.map.removeLayer(roadState.agentMarker);
      roadState.agentMarker = null;
    }

    roadReplanBanner.classList.remove('active');
    btnRoadRun.disabled = false;
    btnRoadPause.disabled = true;
    btnRoadStep.disabled = true;
    btnRoadStop.disabled = true;
    btnRoadPause.innerHTML = '<span class="btn-action-icon">⏸</span> Pause';
  }

  function startRoadAnimation() {
    roadState.phase = 'exploring';
    roadState.exploreIdx = 0;
    roadState.traceIdx = 0;
    roadState.polyIdx = 0;
    roadState.subStep = 0.0;

    btnRoadRun.disabled = true;
    btnRoadPause.disabled = false;
    btnRoadStep.disabled = false;
    btnRoadStop.disabled = false;

    if (roadState.isInstant || roadState.polyline.length < 2) {
      for (const geom of roadState.exploredEdges) {
        L.polyline(geom, { color: '#38bdf8', weight: 2.5, opacity: 0.45 }).addTo(roadState.exploredLayer);
      }
      drawRouteEdges(roadState.pathEdges);
      const endPt = roadState.polyline[roadState.polyline.length - 1];
      if (endPt) {
        roadState.agentMarker = L.marker(endPt, { icon: makeIcon('🚑', 'ambulance-live'), zIndexOffset: 900 }).addTo(roadState.map);
      }
      roadState.phase = 'idle';
      btnRoadRun.disabled = false;
      btnRoadPause.disabled = true;
      btnRoadStep.disabled = true;
      return;
    }

    roadState.rafId = requestAnimationFrame(roadAnimationLoop);
  }

  function roadAnimationLoop() {
    if (roadState.phase === 'idle' || roadState.phase === 'paused') return;

    if (roadState.phase === 'exploring') {
      const batch = Math.max(2, Math.floor(roadState.speed * 4));
      const end = Math.min(roadState.exploreIdx + batch, roadState.exploredEdges.length);
      for (let i = roadState.exploreIdx; i < end; i++) {
        L.polyline(roadState.exploredEdges[i], { color: '#38bdf8', weight: 2.5, opacity: 0.45 }).addTo(roadState.exploredLayer);
      }
      roadState.exploreIdx = end;
      if (roadState.exploreIdx >= roadState.exploredEdges.length) {
        roadState.phase = 'tracing';
      }
      roadState.rafId = requestAnimationFrame(roadAnimationLoop);
      return;
    }

    if (roadState.phase === 'tracing') {
      drawRouteEdges(roadState.pathEdges);
      roadState.phase = 'transit';
      roadState.polyIdx = 0;
      roadState.subStep = 0.0;
      const startPt = roadState.polyline[0];
      if (startPt) {
        roadState.agentMarker = L.marker(startPt, { icon: makeIcon('🚑', 'ambulance-live'), zIndexOffset: 900 }).addTo(roadState.map);
      }
      roadState.rafId = requestAnimationFrame(roadAnimationLoop);
      return;
    }

    if (roadState.phase === 'transit') {
      if (roadState.polyIdx >= roadState.polyline.length - 1) {
        finishRoadTransit();
        return;
      }

      roadState.subStep += 0.08 * roadState.speed;
      while (roadState.subStep >= 1.0 && roadState.polyIdx < roadState.polyline.length - 1) {
        roadState.subStep -= 1.0;
        roadState.polyIdx++;

        if (roadState.includeWaypoint && !roadState.waypointReached && roadState.polyIdx >= roadState.waypointSplitIdx) {
          roadState.waypointReached = true;
          logRoad('📍 Ambulance arrived at Accident Site! Proceeding to Hospital...', 'success');
          toast('Reached Accident Site! En route to Hospital.', 'success');
        }
      }

      const p1 = roadState.polyline[Math.min(roadState.polyIdx, roadState.polyline.length - 1)];
      const p2 = roadState.polyline[Math.min(roadState.polyIdx + 1, roadState.polyline.length - 1)];
      const lat = p1[0] + (p2[0] - p1[0]) * roadState.subStep;
      const lon = p1[1] + (p2[1] - p1[1]) * roadState.subStep;
      if (roadState.agentMarker) roadState.agentMarker.setLatLng([lat, lon]);

      if (roadState.polyIdx >= roadState.polyline.length - 1) {
        finishRoadTransit();
        return;
      }
      roadState.rafId = requestAnimationFrame(roadAnimationLoop);
    }
  }

  function finishRoadTransit() {
    roadState.phase = 'idle';
    btnRoadRun.disabled = false;
    btnRoadPause.disabled = true;
    btnRoadStep.disabled = true;
    logRoad(`🏥 Ambulance arrived at ${roadState.lastResult?.hospital?.name || 'Hospital'}!`, 'success');
    toast('Ambulance arrived at destination hospital!', 'success');
  }

  // --- Compare All 9 Algorithms on Real Road Network ---
  async function runRoadComparison() {
    if (!roadState.cityGraph || !roadState.accident) {
      toast('Load a city map and emergency pin first.', 'info');
      return;
    }

    const btnCompare = document.getElementById('btnCompareModal');
    btnCompare.disabled = true;
    toast('Benchmarking all 9 AI algorithms on real OpenStreetMap streets...', 'info');

    try {
      const payload = {
        city_id: roadState.cityId,
        accident: { lat: roadState.accident.lat, lon: roadState.accident.lon },
        origin: roadState.origin ? { lat: roadState.origin.lat, lon: roadState.origin.lon } : null,
        hospital_id: roadState.hospitalId || null,
        include_accident_waypoint: roadState.includeWaypoint,
        traffic_scenario: roadState.trafficScenario,
        optimize_by: roadState.optimizeBy,
        blocked_edges: Array.from(roadState.blockedEdges),
      };

      const res = await fetch('/api/road/compare', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();

      // Populate Shared Comparison Modal
      document.getElementById('compareModalTitle').textContent = 'Real City Road Map: All 9 AI Algorithms Benchmark';
      document.getElementById('compareModalSubtitle').textContent =
        `${roadState.cityGraph.name} • Traffic: ${roadState.trafficScenario} • Objective: ${roadState.optimizeBy.toUpperCase()}`;

      document.getElementById('winnerCostLabel').textContent = '⏱️ Fastest ETA';
      document.getElementById('winnerStepsLabel').textContent = '📏 Shortest Distance';
      document.getElementById('compColCostHeader').textContent = 'Traffic ETA';
      document.getElementById('compColStepsHeader').textContent = 'Distance (m)';
      document.getElementById('chartCostTitle').textContent = 'Travel Time ETA (sec, Lower is better)';
      document.getElementById('chartStepsTitle').textContent = 'Route Distance (meters)';

      const results = data.results;
      const findByKey = (name) => Object.values(results).find((r) => r.algorithm_name === name);

      const bestEtaItem = findByKey(data.best_eta_algorithm);
      document.getElementById('winnerCostName').textContent = data.best_eta_algorithm || '—';
      document.getElementById('winnerCostVal').textContent = bestEtaItem ? formatEta(bestEtaItem.travel_time_sec) : '—';

      const fewestItem = findByKey(data.fewest_expanded_algorithm);
      document.getElementById('winnerNodesName').textContent = data.fewest_expanded_algorithm || '—';
      document.getElementById('winnerNodesVal').textContent = fewestItem ? `${fewestItem.nodes_expanded} nodes` : '—';

      const distItem = findByKey(data.best_distance_algorithm);
      document.getElementById('winnerStepsName').textContent = data.best_distance_algorithm || '—';
      document.getElementById('winnerStepsVal').textContent = distItem ? `${Math.round(distItem.distance_m)} m` : '—';

      const fastItem = findByKey(data.fastest_algorithm);
      document.getElementById('winnerTimeName').textContent = data.fastest_algorithm || '—';
      document.getElementById('winnerTimeVal').textContent = fastItem ? `${fastItem.execution_time_ms.toFixed(2)} ms` : '—';

      const tbody = document.getElementById('comparisonTableBody');
      tbody.innerHTML = Object.entries(results)
        .map(([key, item]) => {
          const isBestEta = data.best_eta_algorithm === item.algorithm_name;
          const isBestDist = data.best_distance_algorithm === item.algorithm_name;
          const isFewest = data.fewest_expanded_algorithm === item.algorithm_name;
          const isFastest = data.fastest_algorithm === item.algorithm_name;

          return `
            <tr>
              <td><strong>${item.algorithm_name}</strong></td>
              <td><span class="status-pill ${item.success ? 'online' : 'offline'}">${item.success ? 'Success' : 'Failed'}</span></td>
              <td>${item.success ? formatEta(item.travel_time_sec) : '—'} ${isBestEta ? '<span class="badge-winner">Fastest ETA</span>' : ''}</td>
              <td>${item.success ? `${Math.round(item.distance_m)} m` : '—'} ${isBestDist ? '<span class="badge-winner">Shortest</span>' : ''}</td>
              <td>${item.nodes_expanded} ${isFewest ? '<span class="badge-winner">Fewest</span>' : ''}</td>
              <td>${item.execution_time_ms.toFixed(2)} ms ${isFastest ? '<span class="badge-winner">Fastest</span>' : ''}</td>
              <td style="font-size:0.74rem; color:var(--text-secondary);">${item.optimality_guarantee}</td>
              <td>
                <button type="button" class="btn-preview-route" data-road-preview="${key}" ${!item.success ? 'disabled' : ''}>View Route</button>
              </td>
            </tr>`;
        })
        .join('');

      tbody.querySelectorAll('[data-road-preview]').forEach((btn) => {
        btn.addEventListener('click', (e) => {
          const k = e.currentTarget.getAttribute('data-road-preview');
          const item = results[k];
          if (item && item.success) {
            roadState.exploredLayer.clearLayers();
            drawRouteEdges(item.path_edges);
            roadState.pathEdges = item.path_edges;
            roadState.polyline = item.polyline;
            document.getElementById('compareModalOverlay').classList.remove('active');
            toast(`Viewing ${item.algorithm_name} route (${formatEta(item.travel_time_sec)}, ${Math.round(item.distance_m)}m).`, 'info');
          }
        });
      });

      document.getElementById('comparisonSummaryText').textContent = data.comparison_summary;

      // Open modal BEFORE measuring chart container widths so clientWidth > 0
      document.getElementById('compareModalOverlay').classList.add('active');

      if (window.PlannerUtils?.renderMultiBarCharts) {
        const keys = Object.keys(results);
        window.PlannerUtils.renderMultiBarCharts(
          keys.map((k) => ALGO_SHORT_LABELS[k] || k),
          keys.map((k) => results[k].travel_time_sec || 0),
          keys.map((k) => results[k].nodes_expanded || 0),
          keys.map((k) => Math.round(results[k].distance_m || 0)),
          keys.map((k) => results[k].execution_time_ms || 0),
          's',
          'm'
        );
      }

      logRoad('Benchmarked all 9 search algorithms on current street graph.', 'system');
    } catch (err) {
      toast(`Road comparison failed: ${err.message}`, 'error');
    } finally {
      btnCompare.disabled = false;
    }
  }

  // --- Wire Events ---
  function setupRoadEvents() {
    roadCitySelect.addEventListener('change', (e) => loadCityGraph(e.target.value));

    btnLoadLiveOsm.addEventListener('click', async () => {
      const q = roadCustomLocationInput.value.trim();
      if (!q) {
        toast('Enter a city or neighborhood name first.', 'info');
        return;
      }
      btnLoadLiveOsm.disabled = true;
      btnLoadLiveOsm.textContent = '...';
      toast(`Fetching live OpenStreetMap roads for "${q}"...`, 'info');
      try {
        const res = await fetch('/api/road/load-location', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ query: q }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail || `HTTP ${res.status}`);
        }
        const graph = await res.json();
        await loadCityList();
        roadCitySelect.value = graph.id;
        await loadCityGraph(graph.id);
        toast(`Loaded live OSM street network: ${graph.name}`, 'success');
      } catch (err) {
        toast(`Live OSM fetch failed: ${err.message}`, 'error');
      } finally {
        btnLoadLiveOsm.disabled = false;
        btnLoadLiveOsm.textContent = 'Fetch';
      }
    });

    roadAlgorithmSelect.addEventListener('change', (e) => {
      roadState.algorithm = e.target.value;
      runRoadDispatch();
    });

    roadTrafficSelect.addEventListener('change', (e) => {
      roadState.trafficScenario = e.target.value;
      renderBaseRoadNetwork();
      runRoadDispatch();
    });

    roadOptimizeSelect.addEventListener('change', (e) => {
      roadState.optimizeBy = e.target.value;
      runRoadDispatch();
    });

    roadToggleWaypoint.addEventListener('change', (e) => {
      roadState.includeWaypoint = e.target.checked;
      drawCityMarkers(roadState.lastResult);
      runRoadDispatch();
    });

    roadHospitalOverride.addEventListener('change', (e) => {
      roadState.hospitalId = e.target.value;
      runRoadDispatch(true);
    });

    btnRoadPickOrigin.addEventListener('click', () => {
      roadState.pickOriginMode = !roadState.pickOriginMode;
      roadState.blockStreetMode = false;
      btnRoadBlockTool.classList.remove('active');
      btnRoadPickOrigin.classList.toggle('active', roadState.pickOriginMode);
      toast(roadState.pickOriginMode ? 'Click anywhere on map to place custom Ambulance origin.' : 'Custom origin mode off.', 'info');
    });

    btnRoadAutoOrigin.addEventListener('click', () => {
      roadState.origin = null;
      roadState.pickOriginMode = false;
      btnRoadPickOrigin.classList.remove('active');
      roadOriginSummary.textContent = 'Auto: Nearest EMS Station';
      runRoadDispatch();
    });

    async function handleSetCurrentLocation() {
      const q = roadCurrentLocInput.value.trim();
      if (!q) {
        toast('Enter a street, landmark, or area name for Current Location.', 'info');
        return;
      }

      btnSetCurrentLoc.disabled = true;
      btnSetCurrentLoc.textContent = '...';
      try {
        const res = await fetch('/api/road/geocode-location', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ query: q, city_id: roadState.cityId }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail || `HTTP ${res.status}`);
        }
        const loc = await res.json();
        const originObj = { lat: loc.lat, lon: loc.lon, name: loc.name || q };

        if (loc.in_active_city) {
          roadState.origin = originObj;
          roadOriginSummary.textContent = originObj.name;
          logRoad(`Current Location set to: ${originObj.name}`, 'system');
          toast(`Current Location set to ${originObj.name}`, 'success');
          await runRoadDispatch(true);
        } else if (loc.graph) {
          await loadCityListOnly();
          roadCitySelect.value = loc.graph.id;
          await applyLoadedCityGraph(loc.graph, originObj);
          toast(`Loaded streets around ${originObj.name} and selected nearest nearby hospital.`, 'success');
        }
      } catch (err) {
        toast(`Could not resolve Current Location: ${err.message}`, 'error');
      } finally {
        btnSetCurrentLoc.disabled = false;
        btnSetCurrentLoc.textContent = 'Set';
      }
    }

    async function loadCityListOnly() {
      const res = await fetch('/api/road/cities');
      if (!res.ok) return;
      roadState.cities = await res.json();
      roadCitySelect.innerHTML = roadState.cities
        .map((c) => `<option value="${c.id}">${c.name} (${c.node_count} nodes)</option>`)
        .join('');
    }

    if (btnSetCurrentLoc && roadCurrentLocInput) {
      btnSetCurrentLoc.addEventListener('click', handleSetCurrentLocation);
      roadCurrentLocInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
          e.preventDefault();
          handleSetCurrentLocation();
        }
      });
    }

    btnRoadUseGps.addEventListener('click', () => {
      if (!navigator.geolocation) {
        toast('Browser geolocation is unavailable.', 'error');
        return;
      }
      btnRoadUseGps.disabled = true;
      toast('Reading your device GPS location...', 'info');
      navigator.geolocation.getCurrentPosition(
        async (pos) => {
          const lat = pos.coords.latitude;
          const lon = pos.coords.longitude;
          try {
            const res = await fetch('/api/road/load-coords', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ lat, lon, label: 'My GPS Location', city_id: roadState.cityId }),
            });
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const data = await res.json();
            const originObj = { lat, lon, name: `My GPS (${lat.toFixed(4)}, ${lon.toFixed(4)})` };
            if (data.in_active_city) {
              roadState.origin = originObj;
              roadOriginSummary.textContent = originObj.name;
              logRoad('Snapped GPS coordinates to current city street map.', 'system');
              await runRoadDispatch();
            } else if (data.graph) {
              await loadCityListOnly();
              roadCitySelect.value = data.graph.id;
              await applyLoadedCityGraph(data.graph, originObj);
              toast('Loaded live OpenStreetMap roads around your GPS location!', 'success');
            }
          } catch (err) {
            roadState.origin = { lat, lon };
            roadOriginSummary.textContent = `GPS (${lat.toFixed(4)}, ${lon.toFixed(4)})`;
            runRoadDispatch();
          } finally {
            btnRoadUseGps.disabled = false;
          }
        },
        (err) => {
          btnRoadUseGps.disabled = false;
          toast(`GPS permission denied/unavailable: ${err.message}`, 'error');
        },
        { timeout: 10000 }
      );
    });

    btnRoadBlockTool.addEventListener('click', () => {
      roadState.blockStreetMode = !roadState.blockStreetMode;
      roadState.pickOriginMode = false;
      btnRoadPickOrigin.classList.remove('active');
      btnRoadBlockTool.classList.toggle('active', roadState.blockStreetMode);
      toast(
        roadState.blockStreetMode
          ? 'Street-Block Tool ACTIVE: Click any street line on the map to close/reopen it.'
          : 'Street-Block Tool OFF.',
        'info'
      );
    });

    btnRoadDropBlock.addEventListener('click', () => triggerInFlightRoadReplan(null));

    btnRoadClearBlocks.addEventListener('click', () => {
      roadState.blockedEdges.clear();
      roadBlockedCount.textContent = '0';
      renderBaseRoadNetwork();
      runRoadDispatch();
      toast('All road closures cleared.', 'info');
    });

    btnRoadRun.addEventListener('click', runRoadDispatch);

    btnRoadPause.addEventListener('click', () => {
      if (roadState.phase === 'paused') {
        roadState.phase = 'transit';
        btnRoadPause.innerHTML = '<span class="btn-action-icon">⏸</span> Pause';
        roadState.rafId = requestAnimationFrame(roadAnimationLoop);
      } else {
        roadState.phase = 'paused';
        btnRoadPause.innerHTML = '<span class="btn-action-icon">▶</span> Resume';
        cancelAnimationFrame(roadState.rafId);
      }
    });

    btnRoadStep.addEventListener('click', () => {
      if (roadState.phase === 'exploring') {
        for (const geom of roadState.exploredEdges.slice(roadState.exploreIdx)) {
          L.polyline(geom, { color: '#38bdf8', weight: 2.5, opacity: 0.45 }).addTo(roadState.exploredLayer);
        }
        roadState.exploreIdx = roadState.exploredEdges.length;
        roadState.phase = 'tracing';
      } else if (roadState.phase === 'tracing') {
        drawRouteEdges(roadState.pathEdges);
        roadState.phase = 'transit';
        if (!roadState.agentMarker && roadState.polyline[0]) {
          roadState.agentMarker = L.marker(roadState.polyline[0], { icon: makeIcon('🚑', 'ambulance-live'), zIndexOffset: 900 }).addTo(roadState.map);
        }
      } else if (roadState.polyIdx < roadState.polyline.length - 1) {
        roadState.polyIdx = Math.min(roadState.polyIdx + 3, roadState.polyline.length - 1);
        const pt = roadState.polyline[roadState.polyIdx];
        if (roadState.agentMarker && pt) roadState.agentMarker.setLatLng(pt);
        if (roadState.polyIdx >= roadState.polyline.length - 1) finishRoadTransit();
      }
    });

    btnRoadStop.addEventListener('click', () => {
      resetRoadAnimation();
      drawCityMarkers(roadState.lastResult);
    });

    roadSpeedSlider.addEventListener('input', (e) => {
      roadState.speed = parseInt(e.target.value, 10);
      roadSpeedLabel.textContent = `${roadState.speed}x`;
    });

    roadCheckInstant.addEventListener('change', (e) => {
      roadState.isInstant = e.target.checked;
    });

    btnRoadClearLog.addEventListener('click', () => {
      roadActivityLog.innerHTML = `
        <div class="log-entry system">
          <span class="log-time">[Init]</span>
          <span class="log-msg">Log cleared. Ready.</span>
        </div>`;
    });
  }

  async function init() {
    if (roadState.initialized) return;
    roadState.initialized = true;
    initLeafletMap();
    setupRoadEvents();
    await loadCityList();
  }

  function onActivate() {
    if (!roadState.initialized) {
      init();
    } else if (roadState.map) {
      setTimeout(() => roadState.map.invalidateSize(), 60);
    }
  }

  window.RoadMapPlanner = {
    init,
    onActivate,
    runComparison: runRoadComparison,
  };
})();
