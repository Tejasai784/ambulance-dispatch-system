/**
 * Dynamic Emergency Ambulance & Medical Warehouse Robot Path Planner
 * Full-featured Frontend Client Engine
 * - Interactive 25x25 Canvas Grid with click-and-drag painting
 * - Real-time animated search exploration, path tracing, and agent transit
 * - In-flight dynamic obstacle spawning and instant API replanning
 * - Benchmark comparison dashboard with custom canvas charts
 * - Mode switching: Ambulance Dispatch vs Medical Warehouse
 */

(() => {
  'use strict';

  // --- Constants & Config ---
  const GRID_SIZE = 25;
  const DEFAULT_SEED = 42;

  // Mode Configuration Specs
  const MODE_CONFIG = {
    ambulance: {
      brandIcon: '🚑',
      brandSubtitle: 'Emergency Ambulance & Medical Dispatch System • Informed & Uninformed 2D Grid Search',
      startName: 'Dispatch Station',
      startIcon: '🚑',
      waypointName: 'Accident Site',
      waypointIcon: '📍',
      goalName: 'Emergency Hospital',
      goalIcon: '🏥',
      costLowName: 'Clear Road (1)',
      costMedName: 'Moderate Traffic (3)',
      costHighName: 'Heavy Congestion (7)',
      costHighValue: 7.0,
      wallName: 'Roadblock (∞)',
      hazardName: 'Roadblock Collision',
      defaultPreset: 'urban_rush_hour'
    },
    warehouse: {
      brandIcon: '🤖',
      brandSubtitle: 'Autonomous Warehouse Robot Navigation • Informed & Uninformed 2D Grid Search',
      startName: 'Charging Dock',
      startIcon: '🔌',
      waypointName: 'Medicine/Blood Rack',
      waypointIcon: '📦',
      goalName: 'Emergency Triage Bay',
      goalIcon: '🩺',
      costLowName: 'Open Aisle (1)',
      costMedName: 'Narrow Zone (3)',
      costHighName: 'Busy Corridor (5)',
      costHighValue: 5.0,
      wallName: 'Storage Rack (∞)',
      hazardName: 'Stopped Forklift',
      defaultPreset: 'medical_warehouse'
    }
  };

  // --- Application State ---
  const state = {
    mode: 'ambulance',           // 'ambulance' | 'warehouse'
    algorithm: 'astar',          // 'astar' | 'dijkstra' | 'greedy' | 'bfs'
    movement: '4-dir',           // '4-dir' | '8-dir'
    waypointEnabled: true,
    
    // Grid Model (25x25)
    grid: Array.from({ length: GRID_SIZE }, () => Array(GRID_SIZE).fill(1.0)),
    signals: new Set(),          // Set of "r,c" strings
    
    // Key Target Coordinates
    start: { r: 2, c: 2 },
    waypoint: { r: 12, c: 12 },
    goal: { r: 22, c: 22 },
    
    // Active Drawing Tool
    currentTool: 'wall',         // 'start' | 'waypoint' | 'goal' | 'wall' | 'cost-low' | 'cost-med' | 'cost-high' | 'signal' | 'eraser' | 'dynamic_obstacle'
    isDrawing: false,
    hoveredCell: null,
    
    // Search Execution State
    solved: false,
    path: [],                    // Array of {r, c}
    exploredNodes: [],           // Array of {r, c} in expansion order
    activePathSet: new Set(),    // Fast lookup
    metrics: null,
    
    // Animation & Playback
    animationPhase: 'idle',      // 'idle' | 'exploring' | 'tracing' | 'transit' | 'paused'
    exploreProgress: 0,
    traceProgress: 0,
    agentIndex: 0,               // Current cell index along state.path
    agentSubStep: 0.0,           // 0.0 to 1.0 interpolation between cells
    speed: 5,                    // 1 to 10
    isInstant: false,
    animationFrameId: null,
    lastFrameTime: 0,
    
    // Dynamic Obstacle State
    dynamicObstacle: null,       // {r, c}
    waypointReached: false,
    
    // Comparison Benchmark Cache
    comparisonData: null
  };

  // --- DOM References ---
  const canvas = document.getElementById('gridCanvas');
  const ctx = canvas.getContext('2d');
  const canvasViewport = document.getElementById('canvasViewport');

  // Headers & Toggles
  const brandIconEl = document.getElementById('brandIcon');
  const brandSubtitleEl = document.getElementById('brandSubtitle');
  const disclaimerTextEl = document.getElementById('disclaimerText');
  const btnMode108System = document.getElementById('btnMode108System');
  const btnModeRoadMap = document.getElementById('btnModeRoadMap');
  const btnModeAmbulance = document.getElementById('btnModeAmbulance');
  const btnModeWarehouse = document.getElementById('btnModeWarehouse');
  const dispatch108Section = document.getElementById('dispatch108Section');
  const roadWorkspaceSection = document.getElementById('roadWorkspaceSection');
  const gridWorkspaceSection = document.getElementById('gridWorkspaceSection');
  const serverStatusPill = document.getElementById('serverStatusPill');

  // Search Param Controls
  const algorithmSelect = document.getElementById('algorithmSelect');
  const movementRadios = document.querySelectorAll('input[name="movementType"]');
  const movementHint = document.getElementById('movementHint');
  const toggleWaypoint = document.getElementById('toggleWaypoint');
  const waypointToggleLabel = document.getElementById('waypointToggleLabel');

  // Presets & Seed
  const presetButtons = document.querySelectorAll('.preset-btn');
  const randomSeedInput = document.getElementById('randomSeedInput');
  const btnRollSeed = document.getElementById('btnRollSeed');
  const btnApplySeed = document.getElementById('btnApplySeed');

  // Tools
  const toolButtons = document.querySelectorAll('.tool-btn, .btn-tool-hazard');
  const currentToolTag = document.getElementById('currentToolTag');
  const toolStartIcon = document.getElementById('toolStartIcon');
  const toolStartLabel = document.getElementById('toolStartLabel');
  const toolWaypointIcon = document.getElementById('toolWaypointIcon');
  const toolWaypointLabel = document.getElementById('toolWaypointLabel');
  const toolGoalIcon = document.getElementById('toolGoalIcon');
  const toolGoalLabel = document.getElementById('toolGoalLabel');
  const toolCostLowLabel = document.getElementById('toolCostLowLabel');
  const toolCostMedLabel = document.getElementById('toolCostMedLabel');
  const toolCostHighLabel = document.getElementById('toolCostHighLabel');
  const toolWallLabel = document.getElementById('toolWallLabel');
  const btnSpawnDynamic = document.getElementById('btnSpawnDynamic');

  // Utilities
  const btnClearPath = document.getElementById('btnClearPath');
  const btnClearWalls = document.getElementById('btnClearWalls');
  const btnResetGrid = document.getElementById('btnResetGrid');

  // Playback Controls
  const btnRun = document.getElementById('btnRun');
  const btnPause = document.getElementById('btnPause');
  const btnStep = document.getElementById('btnStep');
  const btnStop = document.getElementById('btnStop');
  const speedSlider = document.getElementById('speedSlider');
  const speedLabel = document.getElementById('speedLabel');
  const checkInstant = document.getElementById('checkInstant');

  // HUD & Inspector
  const hudMissionRoute = document.getElementById('hudMissionRoute');
  const replanAlertBanner = document.getElementById('replanAlertBanner');
  const replanAlertText = document.getElementById('replanAlertText');
  const cellInspectorPill = document.getElementById('cellInspectorPill');
  const inspectCoords = document.getElementById('inspectCoords');
  const inspectType = document.getElementById('inspectType');
  const inspectCost = document.getElementById('inspectCost');

  // Legend
  const legendStartIcon = document.getElementById('legendStartIcon');
  const legendStartLabel = document.getElementById('legendStartLabel');
  const legendWaypointIcon = document.getElementById('legendWaypointIcon');
  const legendWaypointLabel = document.getElementById('legendWaypointLabel');
  const legendGoalIcon = document.getElementById('legendGoalIcon');
  const legendGoalLabel = document.getElementById('legendGoalLabel');
  const legendLowLabel = document.getElementById('legendLowLabel');
  const legendMedLabel = document.getElementById('legendMedLabel');
  const legendHighLabel = document.getElementById('legendHighLabel');
  const legendWallLabel = document.getElementById('legendWallLabel');

  // KPIs
  const kpiTotalCost = document.getElementById('kpiTotalCost');
  const kpiSteps = document.getElementById('kpiSteps');
  const kpiNodesExpanded = document.getElementById('kpiNodesExpanded');
  const kpiExecTime = document.getElementById('kpiExecTime');
  const optimalityTag = document.getElementById('optimalityTag');
  const optimalityDesc = document.getElementById('optimalityDesc');
  const segmentList = document.getElementById('segmentList');
  const signalCount = document.getElementById('signalCount');
  const signalTimeSaved = document.getElementById('signalTimeSaved');
  const activityLog = document.getElementById('activityLog');
  const btnClearLog = document.getElementById('btnClearLog');

  // Modals
  const btnCompareModal = document.getElementById('btnCompareModal');
  const compareModalOverlay = document.getElementById('compareModalOverlay');
  const btnCloseCompareModal = document.getElementById('btnCloseCompareModal');
  const btnCloseCompareFooter = document.getElementById('btnCloseCompareFooter');
  const btnRerunCompare = document.getElementById('btnRerunCompare');
  const comparisonTableBody = document.getElementById('comparisonTableBody');
  const comparisonSummaryText = document.getElementById('comparisonSummaryText');
  const winnerCostName = document.getElementById('winnerCostName');
  const winnerCostVal = document.getElementById('winnerCostVal');
  const winnerNodesName = document.getElementById('winnerNodesName');
  const winnerNodesVal = document.getElementById('winnerNodesVal');
  const winnerStepsName = document.getElementById('winnerStepsName');
  const winnerStepsVal = document.getElementById('winnerStepsVal');
  const winnerTimeName = document.getElementById('winnerTimeName');
  const winnerTimeVal = document.getElementById('winnerTimeVal');

  const btnHelpModal = document.getElementById('btnHelpModal');
  const helpModalOverlay = document.getElementById('helpModalOverlay');
  const btnCloseHelpModal = document.getElementById('btnCloseHelpModal');
  const btnCloseHelpFooter = document.getElementById('btnCloseHelpFooter');

  const toastContainer = document.getElementById('toastContainer');

  // --- Toast Notifications ---
  function showToast(message, type = 'info') {
    const toast = document.createElement('div');
    toast.className = `toast ${type === 'error' ? 'toast-error' : type === 'success' ? 'toast-success' : ''}`;
    toast.innerHTML = `<span>${type === 'error' ? '⚠️' : type === 'success' ? '✅' : 'ℹ️'}</span> <span>${message}</span>`;
    toastContainer.appendChild(toast);
    setTimeout(() => {
      toast.style.opacity = '0';
      toast.style.transform = 'translateY(10px)';
      toast.style.transition = 'all 0.3s ease';
      setTimeout(() => toast.remove(), 300);
    }, 3500);
  }

  // --- Activity Log Logger ---
  function logActivity(message, type = 'info') {
    const now = new Date();
    const timeStr = now.toTimeString().split(' ')[0];
    const entry = document.createElement('div');
    entry.className = `log-entry ${type}`;
    entry.innerHTML = `<span class="log-time">[${timeStr}]</span> <span class="log-msg">${message}</span>`;
    activityLog.appendChild(entry);
    activityLog.scrollTop = activityLog.scrollHeight;
  }

  // --- High-DPI Canvas Setup ---
  function setupCanvasDPI() {
    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    const size = Math.floor(rect.width || 750);
    canvas.width = size * dpr;
    canvas.height = size * dpr;
    ctx.resetTransform();
    ctx.scale(dpr, dpr);
    renderGrid();
  }

  window.addEventListener('resize', () => {
    setupCanvasDPI();
  });

  // --- UI Theme & Mode Synchronization ---
  function updateModeUI() {
    const cfg = MODE_CONFIG[state.mode];
    document.body.className = `mode-${state.mode}`;

    brandIconEl.textContent = cfg.brandIcon;
    brandSubtitleEl.textContent = cfg.brandSubtitle;

    toolStartIcon.textContent = cfg.startIcon;
    toolStartLabel.textContent = cfg.startName;
    toolWaypointIcon.textContent = cfg.waypointIcon;
    toolWaypointLabel.textContent = cfg.waypointName;
    toolGoalIcon.textContent = cfg.goalIcon;
    toolGoalLabel.textContent = cfg.goalName;

    toolCostLowLabel.textContent = cfg.costLowName;
    toolCostMedLabel.textContent = cfg.costMedName;
    toolCostHighLabel.textContent = cfg.costHighName;
    toolWallLabel.textContent = cfg.wallName;

    legendStartIcon.textContent = cfg.startIcon;
    legendStartLabel.textContent = cfg.startName;
    legendWaypointIcon.textContent = cfg.waypointIcon;
    legendWaypointLabel.textContent = cfg.waypointName;
    legendGoalIcon.textContent = cfg.goalIcon;
    legendGoalLabel.textContent = cfg.goalName;
    legendLowLabel.textContent = cfg.costLowName;
    legendMedLabel.textContent = cfg.costMedName;
    legendHighLabel.textContent = cfg.costHighName;
    legendWallLabel.textContent = cfg.wallName;

    waypointToggleLabel.textContent = `Include Intermediate Waypoint (${cfg.waypointName})`;

    updateHudRoute();
    renderGrid();
  }

  function updateHudRoute() {
    const cfg = MODE_CONFIG[state.mode];
    const wpStr = state.waypointEnabled
      ? ` → <strong>${cfg.waypointName}:</strong> (${state.waypoint.r}, ${state.waypoint.c})`
      : '';
    hudMissionRoute.innerHTML = `<strong>${cfg.startName}:</strong> (${state.start.r}, ${state.start.c})${wpStr} → <strong>${cfg.goalName}:</strong> (${state.goal.r}, ${state.goal.c})`;
  }

  // --- Presets Loading ---
  async function loadPreset(presetId, seed = null) {
    try {
      let url = `/api/presets/${presetId}?mode=${state.mode}`;
      if (seed !== null) {
        url += `&seed=${seed}`;
      }
      const res = await fetch(url);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();

      state.grid = data.grid.map(row => [...row]);
      state.start = { ...data.start };
      state.waypoint = { ...data.waypoint };
      state.goal = { ...data.goal };
      state.signals = new Set((data.signals || []).map(s => `${s.r},${s.c}`));

      if (data.mode && data.mode !== state.mode) {
        state.mode = data.mode;
        btnModeAmbulance.classList.toggle('active', state.mode === 'ambulance');
        btnModeWarehouse.classList.toggle('active', state.mode === 'warehouse');
        updateModeUI();
      }

      resetPathAndSimulation();
      logActivity(`Loaded scenario preset: "${data.name}"`, 'system');
      showToast(`Preset loaded: ${data.name}`, 'info');
      updateHudRoute();
      renderGrid();
    } catch (err) {
      console.error('Preset load error:', err);
      showToast(`Failed to load preset: ${err.message}`, 'error');
    }
  }

  // --- Canvas Rendering Pipeline ---
  function renderGrid() {
    const rect = canvas.getBoundingClientRect();
    const width = rect.width || 750;
    const height = rect.height || 750;
    const cellSize = width / GRID_SIZE;

    ctx.clearRect(0, 0, width, height);

    // 1. Draw Cell Backgrounds & Terrain Costs
    for (let r = 0; r < GRID_SIZE; r++) {
      for (let c = 0; c < GRID_SIZE; c++) {
        const cost = state.grid[r][c];
        const x = c * cellSize;
        const y = r * cellSize;

        // Base cell color
        if (cost === -1) {
          // Obstacle / Wall
          ctx.fillStyle = '#0f172a';
          ctx.fillRect(x, y, cellSize, cellSize);

          // Subtle diagonal hatch pattern for obstacles
          ctx.strokeStyle = '#1e293b';
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(x, y + cellSize);
          ctx.lineTo(x + cellSize, y);
          ctx.stroke();
        } else if (cost === 1.0) {
          ctx.fillStyle = '#161f30';
          ctx.fillRect(x, y, cellSize, cellSize);
        } else if (cost === 3.0) {
          ctx.fillStyle = 'rgba(217, 119, 6, 0.28)';
          ctx.fillRect(x, y, cellSize, cellSize);
        } else if (cost >= 5.0) {
          if (state.mode === 'ambulance') {
            ctx.fillStyle = 'rgba(185, 28, 28, 0.40)'; // Heavy traffic
          } else {
            ctx.fillStyle = 'rgba(147, 51, 234, 0.35)'; // Busy corridor
          }
          ctx.fillRect(x, y, cellSize, cellSize);
        }

        // Traffic Signal Indicator
        if (state.signals.has(`${r},${c}`)) {
          ctx.fillStyle = 'rgba(16, 185, 129, 0.25)';
          ctx.fillRect(x, y, cellSize, cellSize);

          ctx.font = `${Math.floor(cellSize * 0.45)}px sans-serif`;
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillText('🚦', x + cellSize / 2, y + cellSize / 2);
        }

        // Subtle Cell Borders
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.05)';
        ctx.lineWidth = 0.5;
        ctx.strokeRect(x, y, cellSize, cellSize);
      }
    }

    // 2. Draw Explored / Closed Nodes (Frontier ripples)
    if (state.exploredNodes.length > 0 && state.exploreProgress > 0) {
      const limit = Math.min(state.exploreProgress, state.exploredNodes.length);
      for (let i = 0; i < limit; i++) {
        const node = state.exploredNodes[i];
        const x = node.c * cellSize;
        const y = node.r * cellSize;

        // Gradient fade for expansion wave
        const alpha = 0.25 + 0.35 * (i / limit);
        ctx.fillStyle = `rgba(2, 132, 199, ${alpha})`;
        ctx.fillRect(x + 1, y + 1, cellSize - 2, cellSize - 2);
      }
    }

    // 3. Draw Active Route Line (Path trace)
    if (state.path.length > 1 && state.traceProgress > 1) {
      const traceLimit = Math.min(state.traceProgress, state.path.length);

      // Route underlay glow
      ctx.strokeStyle = 'rgba(251, 191, 36, 0.4)';
      ctx.lineWidth = cellSize * 0.45;
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';
      ctx.beginPath();
      for (let i = 0; i < traceLimit; i++) {
        const pt = state.path[i];
        const px = pt.c * cellSize + cellSize / 2;
        const py = pt.r * cellSize + cellSize / 2;
        if (i === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      }
      ctx.stroke();

      // Sharp route core line
      ctx.strokeStyle = '#fbbf24';
      ctx.lineWidth = Math.max(3, cellSize * 0.18);
      ctx.beginPath();
      for (let i = 0; i < traceLimit; i++) {
        const pt = state.path[i];
        const px = pt.c * cellSize + cellSize / 2;
        const py = pt.r * cellSize + cellSize / 2;
        if (i === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      }
      ctx.stroke();

      // Waypoint reached marker / green corridor highlights
      for (let i = 0; i < traceLimit; i++) {
        const pt = state.path[i];
        if (state.signals.has(`${pt.r},${pt.c}`)) {
          // Green corridor pulse
          ctx.strokeStyle = '#10b981';
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.arc(pt.c * cellSize + cellSize / 2, pt.r * cellSize + cellSize / 2, cellSize * 0.35, 0, Math.PI * 2);
          ctx.stroke();
        }
      }
    }

    // 4. Draw Dynamic Obstacle (if spawned)
    if (state.dynamicObstacle) {
      const dx = state.dynamicObstacle.c * cellSize;
      const dy = state.dynamicObstacle.r * cellSize;

      ctx.fillStyle = 'rgba(239, 68, 68, 0.6)';
      ctx.fillRect(dx, dy, cellSize, cellSize);

      ctx.strokeStyle = '#ef4444';
      ctx.lineWidth = 2;
      ctx.strokeRect(dx + 1, dy + 1, cellSize - 2, cellSize - 2);

      ctx.font = `${Math.floor(cellSize * 0.65)}px sans-serif`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText('💥', dx + cellSize / 2, dy + cellSize / 2);
    }

    // 5. Draw Key Endpoints: Start, Waypoint, Goal
    const cfg = MODE_CONFIG[state.mode];

    // Helper for rendering badges
    function drawTargetBadge(cell, icon, bgGlow, ringColor) {
      const cx = cell.c * cellSize + cellSize / 2;
      const cy = cell.r * cellSize + cellSize / 2;
      const rad = cellSize * 0.42;

      // Glow halo
      ctx.fillStyle = bgGlow;
      ctx.beginPath();
      ctx.arc(cx, cy, rad, 0, Math.PI * 2);
      ctx.fill();

      // Ring border
      ctx.strokeStyle = ringColor;
      ctx.lineWidth = 2;
      ctx.stroke();

      // Icon
      ctx.font = `${Math.floor(cellSize * 0.52)}px sans-serif`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(icon, cx, cy);
    }

    // Goal
    drawTargetBadge(state.goal, cfg.goalIcon, 'rgba(239, 68, 68, 0.35)', '#ef4444');

    // Waypoint (if enabled)
    if (state.waypointEnabled) {
      drawTargetBadge(state.waypoint, cfg.waypointIcon, 'rgba(6, 182, 212, 0.35)', '#06b6d4');
    }

    // Start
    drawTargetBadge(state.start, cfg.startIcon, 'rgba(16, 185, 129, 0.35)', '#10b981');

    // 6. Draw Moving Agent Avatar (Ambulance or Robot)
    if (state.animationPhase === 'transit' || state.animationPhase === 'paused') {
      drawAgent(cellSize);
    }

    // 7. Hover Cell Highlight
    if (state.hoveredCell) {
      const hx = state.hoveredCell.c * cellSize;
      const hy = state.hoveredCell.r * cellSize;
      ctx.strokeStyle = '#38bdf8';
      ctx.lineWidth = 2;
      ctx.strokeRect(hx + 1, hy + 1, cellSize - 2, cellSize - 2);
    }
  }

  // --- Agent Drawing with Interpolation & Sirens ---
  function drawAgent(cellSize) {
    if (!state.path || state.path.length === 0) return;

    const currIdx = Math.min(state.agentIndex, state.path.length - 1);
    const nextIdx = Math.min(currIdx + 1, state.path.length - 1);

    const c1 = state.path[currIdx];
    const c2 = state.path[nextIdx];

    const t = state.agentSubStep;
    const ax = ((1 - t) * c1.c + t * c2.c) * cellSize + cellSize / 2;
    const ay = ((1 - t) * c1.r + t * c2.r) * cellSize + cellSize / 2;

    // Glowing navigation aura
    const auraRadius = cellSize * 0.55;
    const auraGrad = ctx.createRadialGradient(ax, ay, cellSize * 0.1, ax, ay, auraRadius);
    auraGrad.addColorStop(0, 'rgba(56, 189, 248, 0.9)');
    auraGrad.addColorStop(1, 'rgba(56, 189, 248, 0)');
    ctx.fillStyle = auraGrad;
    ctx.beginPath();
    ctx.arc(ax, ay, auraRadius, 0, Math.PI * 2);
    ctx.fill();

    // Pulse ring
    ctx.strokeStyle = '#38bdf8';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(ax, ay, cellSize * 0.45, 0, Math.PI * 2);
    ctx.stroke();

    // Agent Avatar Icon
    const icon = state.mode === 'ambulance' ? '🚑' : '🤖';
    ctx.font = `${Math.floor(cellSize * 0.65)}px sans-serif`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(icon, ax, ay);
  }

  // --- Animation Playback Engine ---
  function startAnimation() {
    state.animationPhase = 'exploring';
    state.exploreProgress = 0;
    state.traceProgress = 0;
    state.agentIndex = 0;
    state.agentSubStep = 0.0;
    state.waypointReached = false;

    btnRun.disabled = true;
    btnPause.disabled = false;
    btnStep.disabled = false;
    btnStop.disabled = false;
    btnPause.innerHTML = '<span class="btn-action-icon">⏸</span> Pause';

    if (state.isInstant) {
      state.exploreProgress = state.exploredNodes.length;
      state.traceProgress = state.path.length;
      state.agentIndex = state.path.length - 1;
      state.agentSubStep = 1.0;
      state.animationPhase = 'transit';
      renderGrid();
      onAgentReachedDestination();
      return;
    }

    state.lastFrameTime = performance.now();
    cancelAnimationFrame(state.animationFrameId);
    state.animationFrameId = requestAnimationFrame(animationLoop);
  }

  function animationLoop(timestamp) {
    if (state.animationPhase === 'paused' || state.animationPhase === 'idle') {
      return;
    }

    const dt = timestamp - state.lastFrameTime;
    state.lastFrameTime = timestamp;

    const speedScale = state.speed; // 1 to 10

    // Phase 1: Explore nodes animation
    if (state.animationPhase === 'exploring') {
      const stepIncrement = Math.max(1, Math.floor(speedScale * 2));
      state.exploreProgress += stepIncrement;

      if (state.exploreProgress >= state.exploredNodes.length) {
        state.exploreProgress = state.exploredNodes.length;
        state.animationPhase = 'tracing';
      }
      renderGrid();
      state.animationFrameId = requestAnimationFrame(animationLoop);
      return;
    }

    // Phase 2: Route trace line animation
    if (state.animationPhase === 'tracing') {
      const traceIncrement = Math.max(1, Math.floor(speedScale * 0.8));
      state.traceProgress += traceIncrement;

      if (state.traceProgress >= state.path.length) {
        state.traceProgress = state.path.length;
        state.animationPhase = 'transit';
        state.agentIndex = 0;
        state.agentSubStep = 0.0;
      }
      renderGrid();
      state.animationFrameId = requestAnimationFrame(animationLoop);
      return;
    }

    // Phase 3: Moving Agent in Transit
    if (state.animationPhase === 'transit') {
      const stepFraction = 0.05 * speedScale;
      state.agentSubStep += stepFraction;

      if (state.agentSubStep >= 1.0) {
        state.agentSubStep = 0.0;
        state.agentIndex++;

        // Check if waypoint reached
        if (state.waypointEnabled && !state.waypointReached) {
          const currPt = state.path[state.agentIndex];
          if (currPt && currPt.r === state.waypoint.r && currPt.c === state.waypoint.c) {
            state.waypointReached = true;
            logActivity(`📍 Reached ${MODE_CONFIG[state.mode].waypointName}! Continuing to final destination...`, 'success');
            showToast(`Waypoint visited!`, 'success');
          }
        }

        // Destination reached
        if (state.agentIndex >= state.path.length - 1) {
          state.agentIndex = state.path.length - 1;
          state.agentSubStep = 1.0;
          renderGrid();
          onAgentReachedDestination();
          return;
        }
      }

      renderGrid();
      state.animationFrameId = requestAnimationFrame(animationLoop);
    }
  }

  function onAgentReachedDestination() {
    state.animationPhase = 'idle';
    btnRun.disabled = false;
    btnPause.disabled = true;
    btnStep.disabled = true;
    logActivity(`🎯 Destination reached successfully! Full route completed.`, 'success');
    showToast(`Arrival at ${MODE_CONFIG[state.mode].goalName}! Mission accomplished.`, 'success');
  }

  function pauseAnimation() {
    if (state.animationPhase === 'paused') {
      state.animationPhase = 'transit';
      btnPause.innerHTML = '<span class="btn-action-icon">⏸</span> Pause';
      state.lastFrameTime = performance.now();
      state.animationFrameId = requestAnimationFrame(animationLoop);
      logActivity(`Simulation resumed.`, 'system');
    } else {
      state.animationPhase = 'paused';
      btnPause.innerHTML = '<span class="btn-action-icon">▶</span> Resume';
      cancelAnimationFrame(state.animationFrameId);
      logActivity(`Simulation paused at cell (${state.path[state.agentIndex]?.r}, ${state.path[state.agentIndex]?.c}).`, 'system');
    }
  }

  function stepForward() {
    if (state.animationPhase === 'exploring') {
      state.exploreProgress = Math.min(state.exploreProgress + 5, state.exploredNodes.length);
      if (state.exploreProgress >= state.exploredNodes.length) state.animationPhase = 'tracing';
    } else if (state.animationPhase === 'tracing') {
      state.traceProgress = Math.min(state.traceProgress + 2, state.path.length);
      if (state.traceProgress >= state.path.length) state.animationPhase = 'transit';
    } else {
      if (state.agentIndex < state.path.length - 1) {
        state.agentIndex++;
        state.agentSubStep = 0.0;
        if (state.agentIndex >= state.path.length - 1) {
          onAgentReachedDestination();
        }
      }
    }
    renderGrid();
  }

  function resetPathAndSimulation() {
    cancelAnimationFrame(state.animationFrameId);
    state.animationPhase = 'idle';
    state.path = [];
    state.exploredNodes = [];
    state.activePathSet.clear();
    state.dynamicObstacle = null;
    state.exploreProgress = 0;
    state.traceProgress = 0;
    state.agentIndex = 0;
    state.agentSubStep = 0.0;
    state.waypointReached = false;

    replanAlertBanner.classList.remove('active');

    btnRun.disabled = false;
    btnPause.disabled = true;
    btnStep.disabled = true;
    btnStop.disabled = true;
    btnPause.innerHTML = '<span class="btn-action-icon">⏸</span> Pause';

    kpiTotalCost.textContent = '—';
    kpiSteps.textContent = '—';
    kpiNodesExpanded.textContent = '—';
    kpiExecTime.textContent = '—';
    optimalityTag.textContent = 'Ready';
    optimalityDesc.textContent = 'Click "Run Pathfinding" to execute search and animate.';
    signalCount.textContent = '0';
    signalTimeSaved.textContent = '0s';

    segmentList.innerHTML = `
      <div class="segment-item-placeholder">
        Run pathfinding to evaluate individual leg traversal statistics.
      </div>
    `;

    renderGrid();
  }

  // --- API: Solve Route (`POST /api/solve`) ---
  async function runSolve() {
    resetPathAndSimulation();

    const payload = {
      grid: state.grid,
      start: state.start,
      goal: state.goal,
      waypoint: state.waypointEnabled ? state.waypoint : null,
      algorithm: state.algorithm,
      movement: state.movement,
      mode: state.mode,
      signals: Array.from(state.signals).map(s => {
        const [r, c] = s.split(',').map(Number);
        return { r, c };
      })
    };

    logActivity(`Searching path via ${state.algorithm.toUpperCase()} (${state.movement})...`, 'system');
    btnRun.disabled = true;

    try {
      const res = await fetch('/api/solve', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Server error ${res.status}`);
      }

      const data = await res.json();
      state.metrics = data;

      if (!data.success) {
        logActivity(`❌ ${data.message}`, 'hazard');
        showToast(data.message, 'error');
        optimalityTag.textContent = 'Unreachable';
        optimalityDesc.textContent = data.message;
        state.exploredNodes = data.explored_nodes;
        state.exploreProgress = data.explored_nodes.length;
        renderGrid();
        btnRun.disabled = false;
        return;
      }

      // Successful solve
      state.path = data.path;
      state.exploredNodes = data.explored_nodes;
      state.activePathSet = new Set(data.path.map(p => `${p.r},${p.c}`));

      // Update KPIs
      kpiTotalCost.textContent = data.total_cost.toFixed(1);
      kpiSteps.textContent = data.steps;
      kpiNodesExpanded.textContent = data.nodes_expanded;
      kpiExecTime.textContent = `${data.execution_time_ms.toFixed(2)} ms`;

      optimalityTag.textContent = state.algorithm.toUpperCase();
      optimalityDesc.textContent = data.optimality_guarantee;

      // Signals encountered
      let signalsOnPath = 0;
      data.path.forEach(pt => {
        if (state.signals.has(`${pt.r},${pt.c}`)) signalsOnPath++;
      });
      signalCount.textContent = signalsOnPath;
      signalTimeSaved.textContent = `${signalsOnPath * 15}s`;

      // Update Segments Breakdown
      if (data.segments && data.segments.length > 0) {
        segmentList.innerHTML = data.segments.map((seg, idx) => `
          <div class="segment-card">
            <div class="segment-title">${seg.segment_name}</div>
            <div class="segment-stats">
              <span>Cost: <strong>${seg.cost}</strong></span>
              <span>Steps: <strong>${seg.steps}</strong></span>
              <span>Nodes: <strong>${seg.nodes_expanded}</strong></span>
              <span>Time: <strong>${seg.execution_time_ms.toFixed(1)}ms</strong></span>
            </div>
          </div>
        `).join('');
      }

      logActivity(`Path found! Cost: ${data.total_cost}, Steps: ${data.steps}, Nodes: ${data.nodes_expanded}, Time: ${data.execution_time_ms.toFixed(2)}ms`, 'success');
      showToast(`Route computed via ${state.algorithm.toUpperCase()}`, 'success');

      startAnimation();
    } catch (err) {
      console.error('Solve error:', err);
      logActivity(`Search failed: ${err.message}`, 'hazard');
      showToast(`Search failed: ${err.message}`, 'error');
      btnRun.disabled = false;
    }
  }

  // --- Dynamic Obstacle & In-Flight Replanning (`POST /api/replan`) ---
  async function triggerDynamicObstacle(targetCell = null) {
    if (!state.path || state.path.length === 0) {
      showToast('Run pathfinding first before dropping a dynamic obstacle!', 'info');
      return;
    }

    let obstacleCell = targetCell;

    // If no explicit coordinate was clicked, auto-pick a cell ahead on the current route
    if (!obstacleCell) {
      const remainingSteps = state.path.slice(state.agentIndex + 1);
      if (remainingSteps.length === 0) {
        showToast('Agent has already reached the destination.', 'info');
        return;
      }
      // Pick a cell 3-5 steps ahead or the middle remaining cell
      const pickAhead = Math.min(Math.max(2, Math.floor(remainingSteps.length / 2)), remainingSteps.length - 1);
      obstacleCell = remainingSteps[pickAhead];
    }

    const { r, c } = obstacleCell;

    // Guard: Do not place on agent current position
    const currentAgentCell = state.path[state.agentIndex] || state.start;
    if (r === currentAgentCell.r && c === currentAgentCell.c) {
      showToast('Cannot drop obstacle directly on top of the moving agent!', 'error');
      return;
    }

    // Guard: Do not place on goal
    if (r === state.goal.r && c === state.goal.c) {
      showToast('Cannot drop obstacle directly on the goal destination!', 'error');
      return;
    }

    // Guard: Do not place on active waypoint
    if (state.waypointEnabled && !state.waypointReached && r === state.waypoint.r && c === state.waypoint.c) {
      showToast('Cannot drop obstacle directly on the waypoint target!', 'error');
      return;
    }

    // Apply obstacle to grid
    state.grid[r][c] = -1.0;
    state.dynamicObstacle = { r, c };

    logActivity(`💥 Dynamic Hazard introduced at (${r}, ${c})! [${MODE_CONFIG[state.mode].hazardName}]`, 'hazard');
    showToast(`Hazard appeared at (${r}, ${c})! Checking route...`, 'error');

    // Check if remaining route traverses this obstacle
    const remainingPath = state.path.slice(state.agentIndex);
    const intersects = remainingPath.some(pt => pt.r === r && pt.c === c);

    if (!intersects) {
      logActivity(`Dynamic hazard did not block remaining path. Agent continues undisturbed.`, 'system');
      renderGrid();
      return;
    }

    // Path is blocked! Trigger in-flight replan
    replanAlertBanner.classList.add('active');
    replanAlertText.textContent = `Route obstructed at (${r}, ${c})! Computing live re-route...`;

    // Pause animation while replanning
    const previousPhase = state.animationPhase;
    state.animationPhase = 'paused';

    const replanPayload = {
      grid: state.grid,
      current_position: currentAgentCell,
      goal: state.goal,
      waypoint: state.waypointEnabled ? state.waypoint : null,
      waypoint_reached: state.waypointReached,
      algorithm: state.algorithm,
      movement: state.movement,
      mode: state.mode,
      obstacle_added: { r, c },
      signals: Array.from(state.signals).map(s => {
        const [sr, sc] = s.split(',').map(Number);
        return { r: sr, c: sc };
      })
    };

    try {
      const res = await fetch('/api/replan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(replanPayload)
      });

      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `HTTP ${res.status}`);
      }

      const data = await res.json();

      if (!data.success) {
        // Destination completely blocked
        replanAlertText.textContent = `⚠️ All routes to destination are blocked! Agent halted.`;
        logActivity(`⚠️ Replanning failed: ${data.message}`, 'hazard');
        showToast('All alternate routes blocked! Agent stopped.', 'error');
        state.animationPhase = 'idle';
        btnRun.disabled = false;
        btnPause.disabled = true;
        renderGrid();
        return;
      }

      // Re-route successfully calculated!
      // Stitch past path + new remaining path
      const pastPath = state.path.slice(0, state.agentIndex);
      state.path = pastPath.concat(data.path);
      state.activePathSet = new Set(state.path.map(p => `${p.r},${p.c}`));

      kpiTotalCost.textContent = data.total_cost.toFixed(1);
      kpiSteps.textContent = state.path.length - 1;

      replanAlertText.textContent = `⚡ Live Re-route Found! Added Cost: ${data.total_cost} (${data.execution_time_ms.toFixed(1)}ms)`;
      logActivity(`⚡ Dynamic re-route established from (${currentAgentCell.r}, ${currentAgentCell.c}). Remaining cost: ${data.total_cost}`, 'replan');
      showToast(`Dynamic Re-route Established!`, 'success');

      // Auto-hide banner after 4 seconds
      setTimeout(() => {
        replanAlertBanner.classList.remove('active');
      }, 4000);

      // Resume agent movement along new route
      state.animationPhase = 'transit';
      state.lastFrameTime = performance.now();
      state.animationFrameId = requestAnimationFrame(animationLoop);
    } catch (err) {
      console.error('Replan error:', err);
      replanAlertText.textContent = `Replan error: ${err.message}`;
      showToast(`Dynamic replanning error: ${err.message}`, 'error');
    }
  }

  // --- API: Algorithm Comparison Dashboard (`POST /api/compare`) ---
  async function runComparison() {
    btnCompareModal.disabled = true;
    showToast('Executing concurrent benchmark of all 9 search algorithms...', 'info');

    const payload = {
      grid: state.grid,
      start: state.start,
      goal: state.goal,
      waypoint: state.waypointEnabled ? state.waypoint : null,
      movement: state.movement,
      mode: state.mode
    };

    try {
      const res = await fetch('/api/compare', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });

      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `HTTP ${res.status}`);
      }

      const data = await res.json();
      state.comparisonData = data;

      document.getElementById('compareModalTitle').textContent = 'Benchmark Comparison: All 9 AI Search Algorithms';
      document.getElementById('compareModalSubtitle').textContent =
        `Actual metrics calculated from concurrent execution on the identical 25×25 grid state (${state.movement}).`;
      document.getElementById('winnerCostLabel').textContent = '🏆 Lowest Traversal Cost';
      document.getElementById('winnerStepsLabel').textContent = '👣 Shortest Step Count';
      document.getElementById('compColCostHeader').textContent = 'Total Cost';
      document.getElementById('compColStepsHeader').textContent = 'Steps (Hops)';
      document.getElementById('chartCostTitle').textContent = 'Path Traversal Cost (Lower is better)';
      document.getElementById('chartStepsTitle').textContent = 'Path Steps / Hops (Hop length)';

      // Populate winners cleanly
      const resultEntries = Object.values(data.results);
      const bestCostItem = resultEntries.find(r => r.algorithm_name === data.best_cost_algorithm);
      winnerCostName.textContent = data.best_cost_algorithm || '—';
      winnerCostVal.textContent = bestCostItem ? bestCostItem.total_cost.toFixed(1) : '—';

      const fewestItem = resultEntries.find(r => r.algorithm_name === data.fewest_expanded_algorithm);
      winnerNodesName.textContent = data.fewest_expanded_algorithm || '—';
      winnerNodesVal.textContent = fewestItem ? `${fewestItem.nodes_expanded} nodes` : '—';

      const stepsItem = resultEntries.find(r => r.algorithm_name === data.shortest_steps_algorithm);
      winnerStepsName.textContent = data.shortest_steps_algorithm || '—';
      winnerStepsVal.textContent = stepsItem ? `${stepsItem.steps} steps` : '—';

      const fastItem = resultEntries.find(r => r.algorithm_name === data.fastest_algorithm);
      winnerTimeName.textContent = data.fastest_algorithm || '—';
      winnerTimeVal.textContent = fastItem ? `${fastItem.execution_time_ms.toFixed(2)} ms` : '—';

      // Populate comparison table
      comparisonTableBody.innerHTML = Object.entries(data.results).map(([key, item]) => {
        const isBestCost = data.best_cost_algorithm === item.algorithm_name;
        const isFewestNodes = data.fewest_expanded_algorithm === item.algorithm_name;
        const isShortestSteps = data.shortest_steps_algorithm === item.algorithm_name;
        const isFastest = data.fastest_algorithm === item.algorithm_name;

        return `
          <tr>
            <td><strong>${item.algorithm_name}</strong></td>
            <td><span class="status-pill ${item.success ? 'online' : 'offline'}">${item.success ? 'Success' : 'Failed'}</span></td>
            <td>
              ${item.success ? item.total_cost.toFixed(1) : '—'}
              ${isBestCost ? '<span class="badge-winner">Lowest Cost</span>' : ''}
            </td>
            <td>
              ${item.success ? item.steps : '—'}
              ${isShortestSteps ? '<span class="badge-winner">Min Hops</span>' : ''}
            </td>
            <td>
              ${item.nodes_expanded}
              ${isFewestNodes ? '<span class="badge-winner">Fewest</span>' : ''}
            </td>
            <td>
              ${item.execution_time_ms.toFixed(2)} ms
              ${isFastest ? '<span class="badge-winner">Fastest</span>' : ''}
            </td>
            <td style="font-size:0.75rem; color:var(--text-secondary);">${item.optimality_guarantee}</td>
            <td>
              <button type="button" class="btn-preview-route" data-preview-algo="${key}" ${!item.success ? 'disabled' : ''}>View Route</button>
            </td>
          </tr>
        `;
      }).join('');

      // Attach route preview handlers
      document.querySelectorAll('.btn-preview-route').forEach(btn => {
        btn.addEventListener('click', (e) => {
          const algoKey = e.currentTarget.getAttribute('data-preview-algo');
          const previewItem = data.results[algoKey];
          if (previewItem && previewItem.path && previewItem.path.length > 0) {
            state.path = previewItem.path;
            state.activePathSet = new Set(previewItem.path.map(p => `${p.r},${p.c}`));
            state.traceProgress = previewItem.path.length;
            renderGrid();
            compareModalOverlay.classList.remove('active');
            showToast(`Rendering ${previewItem.algorithm_name} route on canvas.`, 'info');
          }
        });
      });

      // Comparison Summary
      comparisonSummaryText.textContent = data.comparison_summary;

      // Open modal BEFORE measuring chart container widths so clientWidth > 0
      compareModalOverlay.classList.add('active');

      // Draw Comparison Charts
      drawComparisonCharts(data.results);

      logActivity(`Ran benchmark comparison of all ${Object.keys(data.results).length} algorithms.`, 'system');
    } catch (err) {
      console.error('Comparison error:', err);
      showToast(`Comparison failed: ${err.message}`, 'error');
    } finally {
      btnCompareModal.disabled = false;
    }
  }

  // --- Render High-Fidelity Canvas Bar Charts (Supports 4 or 9+ algorithms cleanly) ---
  function renderMultiBarCharts(labels, costs, nodes, steps, times, costUnit = '', stepUnit = '') {
    const palette = ['#38bdf8', '#22d3ee', '#818cf8', '#10b981', '#34d399', '#f59e0b', '#fb923c', '#a855f7', '#f43f5e'];

    function renderBarChart(canvasId, values, unit) {
      const chartCanvas = document.getElementById(canvasId);
      if (!chartCanvas) return;
      const cCtx = chartCanvas.getContext('2d');
      const dpr = window.devicePixelRatio || 1;
      const parentW = chartCanvas.parentElement ? chartCanvas.parentElement.clientWidth : 0;
      const w = Math.max(360, parentW > 40 ? parentW - 28 : 440);
      const h = 180;
      chartCanvas.width = w * dpr;
      chartCanvas.height = h * dpr;
      cCtx.resetTransform();
      cCtx.scale(dpr, dpr);

      cCtx.clearRect(0, 0, w, h);

      const n = Math.max(1, labels.length);
      const maxVal = Math.max(...values, 1);
      const leftPad = 24;
      const rightPad = 10;
      const plotW = w - leftPad - rightPad;
      const slotW = plotW / n;
      const barWidth = Math.max(12, Math.floor(slotW * 0.62));
      const chartBottom = h - 30;
      const chartTop = 22;
      const maxBarHeight = chartBottom - chartTop;

      // Draw Axes
      cCtx.strokeStyle = '#2d3b52';
      cCtx.lineWidth = 1;
      cCtx.beginPath();
      cCtx.moveTo(leftPad, chartTop);
      cCtx.lineTo(leftPad, chartBottom);
      cCtx.lineTo(w - rightPad, chartBottom);
      cCtx.stroke();

      labels.forEach((lbl, idx) => {
        const val = values[idx] || 0;
        const barH = (val / maxVal) * maxBarHeight;
        const x = leftPad + idx * slotW + (slotW - barWidth) / 2;
        const y = chartBottom - barH;

        cCtx.fillStyle = palette[idx % palette.length];
        cCtx.fillRect(x, y, barWidth, barH);

        cCtx.fillStyle = '#f0f4f8';
        cCtx.font = '9px "JetBrains Mono", monospace';
        cCtx.textAlign = 'center';
        const displayVal = typeof val === 'number' && val % 1 !== 0 ? val.toFixed(1) : val;
        cCtx.fillText(`${displayVal}${unit}`, x + barWidth / 2, Math.max(12, y - 5));

        cCtx.fillStyle = '#9cb0c9';
        cCtx.font = '10px Inter, sans-serif';
        cCtx.fillText(lbl, x + barWidth / 2, chartBottom + 16);
      });
    }

    renderBarChart('chartCost', costs, costUnit);
    renderBarChart('chartNodes', nodes, '');
    renderBarChart('chartSteps', steps, stepUnit);
    renderBarChart('chartTime', times, 'ms');
  }

  function drawComparisonCharts(results) {
    const shortLabels = {
      astar: 'A*',
      bidirectional_astar: 'Bi-A*',
      weighted_astar: 'W-A*',
      dijkstra: 'Dijk',
      bidirectional_dijkstra: 'Bi-Dijk',
      greedy: 'Greedy',
      beam: 'Beam',
      bfs: 'BFS',
      dfs: 'DFS'
    };
    const keys = Object.keys(results);
    renderMultiBarCharts(
      keys.map(k => shortLabels[k] || k),
      keys.map(k => results[k]?.total_cost || 0),
      keys.map(k => results[k]?.nodes_expanded || 0),
      keys.map(k => results[k]?.steps || 0),
      keys.map(k => results[k]?.execution_time_ms || 0),
      '',
      ''
    );
  }

  window.PlannerUtils = {
    showToast,
    renderMultiBarCharts
  };

  // --- Canvas Interaction: Mouse / Touch Events ---
  function getCellFromMouseEvent(e) {
    const rect = canvas.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    const cellSize = rect.width / GRID_SIZE;
    const c = Math.floor(x / cellSize);
    const r = Math.floor(y / cellSize);
    if (r >= 0 && r < GRID_SIZE && c >= 0 && c < GRID_SIZE) {
      return { r, c };
    }
    return null;
  }

  function applyToolToCell(r, c) {
    const tool = state.currentTool;

    // Disallow placing endpoints on top of obstacles
    if (tool === 'start') {
      state.grid[r][c] = 1.0;
      state.start = { r, c };
      updateHudRoute();
      logActivity(`Moved Start Origin to (${r}, ${c})`, 'system');
      renderGrid();
      return;
    }

    if (tool === 'waypoint') {
      state.grid[r][c] = 1.0;
      state.waypoint = { r, c };
      state.waypointEnabled = true;
      toggleWaypoint.checked = true;
      updateHudRoute();
      logActivity(`Moved Waypoint to (${r}, ${c})`, 'system');
      renderGrid();
      return;
    }

    if (tool === 'goal') {
      state.grid[r][c] = 1.0;
      state.goal = { r, c };
      updateHudRoute();
      logActivity(`Moved Goal Destination to (${r}, ${c})`, 'system');
      renderGrid();
      return;
    }

    if (tool === 'dynamic_obstacle') {
      triggerDynamicObstacle({ r, c });
      return;
    }

    // Do not overwrite key targets with obstacles
    const isStart = r === state.start.r && c === state.start.c;
    const isGoal = r === state.goal.r && c === state.goal.c;
    const isWp = state.waypointEnabled && r === state.waypoint.r && c === state.waypoint.c;

    if (tool === 'wall' && (isStart || isGoal || isWp)) {
      showToast('Cannot build a wall on top of start, waypoint, or goal!', 'error');
      return;
    }

    if (tool === 'wall') {
      state.grid[r][c] = -1.0;
      state.signals.delete(`${r},${c}`);
    } else if (tool === 'cost-low') {
      state.grid[r][c] = 1.0;
      state.signals.delete(`${r},${c}`);
    } else if (tool === 'cost-med') {
      state.grid[r][c] = 3.0;
      state.signals.delete(`${r},${c}`);
    } else if (tool === 'cost-high') {
      state.grid[r][c] = MODE_CONFIG[state.mode].costHighValue;
      state.signals.delete(`${r},${c}`);
    } else if (tool === 'signal') {
      state.grid[r][c] = 1.0;
      state.signals.add(`${r},${c}`);
    } else if (tool === 'eraser') {
      state.grid[r][c] = 1.0;
      state.signals.delete(`${r},${c}`);
    }

    renderGrid();
  }

  // Canvas Mouse Listeners
  canvas.addEventListener('mousedown', (e) => {
    state.isDrawing = true;
    const cell = getCellFromMouseEvent(e);
    if (cell) applyToolToCell(cell.r, cell.c);
  });

  window.addEventListener('mouseup', () => {
    state.isDrawing = false;
  });

  canvas.addEventListener('mousemove', (e) => {
    const cell = getCellFromMouseEvent(e);
    state.hoveredCell = cell;

    if (cell) {
      inspectCoords.textContent = `Cell (${cell.r}, ${cell.c})`;
      const cost = state.grid[cell.r][cell.c];
      const isSig = state.signals.has(`${cell.r},${cell.c}`);

      let typeStr = 'Clear Road';
      if (cost === -1) typeStr = state.mode === 'ambulance' ? 'Roadblock (Obstacle)' : 'Storage Rack';
      else if (isSig) typeStr = 'Traffic Signal';
      else if (cost === 3.0) typeStr = state.mode === 'ambulance' ? 'Moderate Traffic' : 'Narrow Zone';
      else if (cost >= 5.0) typeStr = state.mode === 'ambulance' ? 'Heavy Congestion' : 'Busy Corridor';
      else typeStr = state.mode === 'ambulance' ? 'Clear Road' : 'Open Aisle';

      inspectType.textContent = typeStr;
      inspectCost.textContent = cost === -1 ? 'Cost: ∞ (Blocked)' : `Cost: ${cost.toFixed(1)}`;
      cellInspectorPill.style.display = 'block';

      if (state.isDrawing) {
        applyToolToCell(cell.r, cell.c);
      }
    } else {
      cellInspectorPill.style.display = 'none';
    }
    renderGrid();
  });

  canvas.addEventListener('mouseleave', () => {
    state.hoveredCell = null;
    cellInspectorPill.style.display = 'none';
    renderGrid();
  });

  // --- View & Mode Switching ---
  function switchTo108View() {
    document.body.dataset.view = '108';
    document.body.className = 'mode-ambulance view-108';
    btnMode108System?.classList.add('active');
    btnModeRoadMap.classList.remove('active');
    btnModeAmbulance.classList.remove('active');
    btnModeWarehouse.classList.remove('active');

    dispatch108Section?.classList.remove('is-hidden');
    roadWorkspaceSection.classList.add('is-hidden');
    gridWorkspaceSection.classList.add('is-hidden');

    brandIconEl.textContent = '🚨';
    brandSubtitleEl.textContent = '108 Multi-Role Emergency Dispatch, Live GPS Tracking & Hospital Pre-Arrival Coordination';
    disclaimerTextEl.innerHTML =
      '<strong>108 Multi-Role Dispatch &amp; Live Tracking System:</strong> Real-time coordination across Caller 108 Intake, Nearest Free Ambulance Assignment, Family Live Tracker, Pre-Arrival Hospital ER Triage, Driver/EMT Telemetry &amp; Traffic Police Green-Corridor Control.';

    window.Dispatch108App?.onActivate();
  }

  function switchToRoadMapView() {
    document.body.dataset.view = 'road';
    document.body.className = 'mode-ambulance view-road';
    btnMode108System?.classList.remove('active');
    btnModeRoadMap.classList.add('active');
    btnModeAmbulance.classList.remove('active');
    btnModeWarehouse.classList.remove('active');

    dispatch108Section?.classList.add('is-hidden');
    roadWorkspaceSection.classList.remove('is-hidden');
    gridWorkspaceSection.classList.add('is-hidden');

    brandIconEl.textContent = '🗺️';
    brandSubtitleEl.textContent = 'Real-World OpenStreetMap Traffic Routing & 2D Grid AI Search • 9 Algorithms';
    disclaimerTextEl.innerHTML =
      '<strong>Smart Minimal-Input City Routing (Option B):</strong> Click anywhere on the real OpenStreetMap street network to set an emergency. Dispatch Hub & fastest-ETA Hospital are selected automatically with 9 custom Python search algorithms.';

    window.RoadMapPlanner?.onActivate();
  }

  function switchToGridView(mode) {
    document.body.dataset.view = 'grid';
    state.mode = mode;
    btnMode108System?.classList.remove('active');
    btnModeRoadMap.classList.remove('active');
    btnModeAmbulance.classList.toggle('active', mode === 'ambulance');
    btnModeWarehouse.classList.toggle('active', mode === 'warehouse');

    dispatch108Section?.classList.add('is-hidden');
    roadWorkspaceSection.classList.add('is-hidden');
    gridWorkspaceSection.classList.remove('is-hidden');

    disclaimerTextEl.innerHTML =
      '<strong>Academic Simulation:</strong> Educational pathfinding demonstrator on a 25×25 weighted lattice. Green corridor signals and signal-delay savings are modeled for comparative heuristic visualization.';

    updateModeUI();
    setupCanvasDPI();
    loadPreset(MODE_CONFIG[mode].defaultPreset);
  }

  function triggerActiveComparison() {
    if ((document.body.dataset.view === 'road' || document.body.dataset.view === '108') && window.RoadMapPlanner) {
      if (document.body.dataset.view === '108') {
        switchToRoadMapView();
      }
      window.RoadMapPlanner.runComparison();
    } else {
      runComparison();
    }
  }

  // --- Event Bindings & Controls Setup ---
  function setupEventListeners() {
    // Mode Switcher
    btnMode108System?.addEventListener('click', switchTo108View);
    btnModeRoadMap.addEventListener('click', switchToRoadMapView);

    btnModeAmbulance.addEventListener('click', () => {
      switchToGridView('ambulance');
    });

    btnModeWarehouse.addEventListener('click', () => {
      switchToGridView('warehouse');
    });

    // Algorithm Selector
    algorithmSelect.addEventListener('change', (e) => {
      state.algorithm = e.target.value;
      logActivity(`Selected algorithm: ${state.algorithm.toUpperCase()}`, 'system');
    });

    // Movement Topology
    movementRadios.forEach(radio => {
      radio.addEventListener('change', (e) => {
        state.movement = e.target.value;
        if (state.movement === '8-dir') {
          movementHint.innerHTML = 'Octile distance heuristic. Strict <strong>corner-cutting prevention</strong> active.';
        } else {
          movementHint.innerHTML = 'Manhattan distance heuristic. Diagonals strictly prevented.';
        }
        logActivity(`Movement topology set to: ${state.movement}`, 'system');
      });
    });

    // Waypoint Toggle
    toggleWaypoint.addEventListener('change', (e) => {
      state.waypointEnabled = e.target.checked;
      updateHudRoute();
      renderGrid();
      logActivity(`Intermediate waypoint ${state.waypointEnabled ? 'ENABLED' : 'DISABLED'}`, 'system');
    });

    // Presets
    presetButtons.forEach(btn => {
      btn.addEventListener('click', () => {
        presetButtons.forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        const pId = btn.getAttribute('data-preset');
        const seedVal = pId === 'random_weighted' ? parseInt(randomSeedInput.value, 10) || 42 : null;
        loadPreset(pId, seedVal);
      });
    });

    btnRollSeed.addEventListener('click', () => {
      const nextSeed = Math.floor(Math.random() * 900000) + 10000;
      randomSeedInput.value = nextSeed;
      loadPreset('random_weighted', nextSeed);
    });

    btnApplySeed.addEventListener('click', () => {
      const seedVal = parseInt(randomSeedInput.value, 10) || 42;
      loadPreset('random_weighted', seedVal);
    });

    // Tool Buttons
    toolButtons.forEach(btn => {
      btn.addEventListener('click', () => {
        toolButtons.forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        state.currentTool = btn.getAttribute('data-tool');
        currentToolTag.textContent = `Tool: ${btn.querySelector('.tool-name')?.textContent || state.currentTool}`;
      });
    });

    btnSpawnDynamic.addEventListener('click', () => {
      triggerDynamicObstacle();
    });

    // Grid Clear Utilities
    btnClearPath.addEventListener('click', () => {
      resetPathAndSimulation();
      showToast('Path and exploration cleared.', 'info');
    });

    btnClearWalls.addEventListener('click', () => {
      for (let r = 0; r < GRID_SIZE; r++) {
        for (let c = 0; c < GRID_SIZE; c++) {
          state.grid[r][c] = 1.0;
        }
      }
      state.signals.clear();
      resetPathAndSimulation();
      showToast('Obstacles and terrain weights reset to clear.', 'info');
    });

    btnResetGrid.addEventListener('click', () => {
      const activePreset = document.querySelector('.preset-btn.active')?.getAttribute('data-preset') || 'urban_rush_hour';
      loadPreset(activePreset);
    });

    // Playback Buttons
    btnRun.addEventListener('click', runSolve);
    btnPause.addEventListener('click', pauseAnimation);
    btnStep.addEventListener('click', stepForward);
    btnStop.addEventListener('click', resetPathAndSimulation);

    speedSlider.addEventListener('input', (e) => {
      state.speed = parseInt(e.target.value, 10);
      speedLabel.textContent = `${state.speed}x`;
    });

    checkInstant.addEventListener('change', (e) => {
      state.isInstant = e.target.checked;
    });

    // Comparison Modal
    btnCompareModal.addEventListener('click', triggerActiveComparison);
    btnRerunCompare.addEventListener('click', triggerActiveComparison);
    btnCloseCompareModal.addEventListener('click', () => compareModalOverlay.classList.remove('active'));
    btnCloseCompareFooter.addEventListener('click', () => compareModalOverlay.classList.remove('active'));

    // Help Modal
    btnHelpModal.addEventListener('click', () => helpModalOverlay.classList.add('active'));
    btnCloseHelpModal.addEventListener('click', () => helpModalOverlay.classList.remove('active'));
    btnCloseHelpFooter.addEventListener('click', () => helpModalOverlay.classList.remove('active'));

    // Clear Log
    btnClearLog.addEventListener('click', () => {
      activityLog.innerHTML = `
        <div class="log-entry system">
          <span class="log-time">[Init]</span>
          <span class="log-msg">Log cleared. Ready.</span>
        </div>
      `;
    });

    // Keyboard Shortcuts
    window.addEventListener('keydown', (e) => {
      if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT' || e.target.tagName === 'TEXTAREA') return;

      if (e.key === 'c' || e.key === 'C') {
        triggerActiveComparison();
        return;
      }

      if (document.body.dataset.view === 'road' || document.body.dataset.view === '108') return;

      if (e.key === ' ' || e.code === 'Space') {
        e.preventDefault();
        if (state.animationPhase === 'transit' || state.animationPhase === 'exploring') {
          pauseAnimation();
        } else if (state.animationPhase === 'paused') {
          pauseAnimation();
        } else {
          runSolve();
        }
      } else if (e.key === 'r' || e.key === 'R') {
        resetPathAndSimulation();
      }
    });
  }

  // --- Initial Startup ---
  async function initializeApp() {
    setupEventListeners();

    // Check backend health
    try {
      const res = await fetch('/api/health');
      if (res.ok) {
        const data = await res.json();
        serverStatusPill.classList.add('online');
        serverStatusPill.innerHTML = '<span class="status-dot"></span> Backend Online';
        logActivity(`Connected to FastAPI backend (${data.service}).`, 'system');
      }
    } catch {
      serverStatusPill.classList.remove('online');
      serverStatusPill.innerHTML = '⚠️ Backend Offline';
      logActivity(`Could not reach backend API at /api/health`, 'hazard');
    }

    // Prepare 25x25 grid state in background and activate requested workspace (108 Multi-Role default)
    await loadPreset('urban_rush_hour');
    const viewParam = new URLSearchParams(window.location.search).get('view');
    if (viewParam === 'road') {
      switchToRoadMapView();
    } else if (viewParam === 'grid') {
      switchToGridView('ambulance');
    } else {
      switchTo108View();
    }
  }

  // Launch once DOM is ready
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initializeApp);
  } else {
    initializeApp();
  }

})();
