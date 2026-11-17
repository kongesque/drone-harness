import * as THREE from 'three';
import { OrbitControls } from '/lib/OrbitControls.js';
import { GLTFLoader } from '/lib/GLTFLoader.js';

const $ = (id) => document.getElementById(id);
const viewport = $('viewport');
const scene = new THREE.Scene();
scene.background = new THREE.Color('#1b2634');
scene.fog = new THREE.Fog('#1b2634', 12, 40);
const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 160);
camera.position.set(4.2, 3.4, 5.2);
let renderer;
try {
  renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.35;
  renderer.domElement.setAttribute('aria-label', 'Live 3D view of the drone. Drag to orbit and scroll to zoom.');
  viewport.append(renderer.domElement);
  $('renderer-status').textContent = '3D renderer ready';
  document.documentElement.dataset.renderer = 'webgl';
} catch (error) {
  $('render-error').hidden = false;
  $('render-error').textContent = '3D rendering could not start. Open this page in Chrome with hardware acceleration enabled.';
  $('renderer-status').textContent = '3D renderer unavailable';
  throw error;
}
const controls = new OrbitControls(camera, renderer.domElement);
controls.target.set(0, 0.7, 0);
controls.enableDamping = true;
controls.minDistance = 0.8;
controls.maxDistance = 30;
controls.maxPolarAngle = Math.PI / 2 - 0.02;
controls.update();
controls.saveState();
const resize = new ResizeObserver(() => {
  const width = viewport.clientWidth, height = viewport.clientHeight;
  renderer.setSize(width, height);
  camera.aspect = width / height;
  camera.updateProjectionMatrix();
});
resize.observe(viewport);

scene.add(new THREE.HemisphereLight('#d0e1ff', '#596458', 2.4));
const sun = new THREE.DirectionalLight('#fff3da', 3.8);
sun.position.set(-12, 22, 8);
sun.castShadow = true;
sun.shadow.mapSize.set(2048, 2048);
Object.assign(sun.shadow.camera, { left: -7, right: 7, top: 7, bottom: -7, near: 0.5, far: 65 });
sun.shadow.bias = -0.0004;
scene.add(sun);
const ground = new THREE.Mesh(new THREE.PlaneGeometry(200, 200), new THREE.MeshStandardMaterial({ color: '#2a3847', roughness: 1 }));
ground.rotation.x = -Math.PI / 2;
ground.position.y = -0.02;
ground.receiveShadow = true;
scene.add(ground);
const grid = new THREE.GridHelper(30, 30, '#597078', '#3b4c5d');
grid.position.y = 0.002;
grid.material.transparent = true;
grid.material.opacity = 0.6;
scene.add(grid);

const material = (color, metalness = 0.1) => new THREE.MeshStandardMaterial({ color, metalness, roughness: 0.48 });
function mesh(geometry, color, parent, position = [0, 0, 0]) {
  const object = new THREE.Mesh(geometry, typeof color === 'string' ? material(color) : color);
  object.position.set(...position);
  object.castShadow = true;
  object.receiveShadow = true;
  parent.add(object);
  return object;
}
const pad = mesh(new THREE.CylinderGeometry(0.34, 0.34, 0.02, 64), '#293e43', scene, [0, 0.01, 0]);
const ring = mesh(new THREE.TorusGeometry(0.29, 0.006, 8, 80), '#c6b28a', scene, [0, 0.022, 0]);
ring.rotation.x = Math.PI / 2;
for (const x of [-0.07, 0.07]) mesh(new THREE.BoxGeometry(0.03, 0.004, 0.2), '#b9bdaf', pad, [x, 0.012, 0]);
mesh(new THREE.BoxGeometry(0.14, 0.004, 0.03), '#b9bdaf', pad, [0, 0.012, 0]);

function label(text, x, z, color = '#91a6b9') {
  const canvas = document.createElement('canvas');
  canvas.width = 128; canvas.height = 64;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = color;
  ctx.font = '500 30px sans-serif';
  ctx.textAlign = 'center'; ctx.fillText(text, 64, 43);
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(canvas), transparent: true, depthTest: false }));
  sprite.position.set(x, 0.06, z); sprite.scale.set(0.5, 0.25, 1);
  scene.add(sprite);
}
label('FWD', 0, -2.5, '#b8d7cb'); label('RIGHT', 2.5, 0); label('BACK', 0, 2.5); label('LEFT', -2.5, 0);
const drone = new THREE.Group();
drone.visible = false;
scene.add(drone);
const propellers = [];
let rotorAngularSpeed = 0;
$('renderer-status').textContent = 'Loading Tello drone model…';
new GLTFLoader().load('/models/tello.glb', (gltf) => {
  const visual = gltf.scene;
  visual.updateMatrixWorld(true);
  const bounds = new THREE.Box3().setFromObject(visual);
  const size = bounds.getSize(new THREE.Vector3());
  const center = bounds.getCenter(new THREE.Vector3());
  // The real TT is ~0.1 m across; draw it at 0.36 m so it stays visible. Telemetry stays in metres.
  const scale = 0.36 / Math.max(size.x, size.z);
  visual.scale.setScalar(scale);
  visual.position.set(-center.x * scale, -bounds.min.y * scale - 0.07, -center.z * scale);
  visual.traverse((object) => {
    if (!object.isMesh) return;
    object.castShadow = true;
    object.receiveShadow = true;
  });
  // The four original blade meshes use baked Z-up vertices. Place a pivot at
  // each hub and preserve the mesh's world pose while reparenting it.
  visual.updateMatrixWorld(true);
  for (const name of ['_gltfNode_12', '_gltfNode_13', '_gltfNode_14', '_gltfNode_15']) {
    const blades = visual.getObjectByName(name);
    if (!blades?.isMesh) throw new Error(`Missing Tello propeller mesh: ${name}`);
    blades.geometry.computeBoundingBox();
    const hub = blades.geometry.boundingBox.getCenter(new THREE.Vector3());
    blades.localToWorld(hub);
    blades.parent.worldToLocal(hub);
    const pivot = new THREE.Group();
    pivot.name = `rotor_${propellers.length + 1}`;
    pivot.position.copy(hub);
    blades.parent.add(pivot);
    pivot.attach(blades);
    propellers.push(pivot);
  }
  renderer.domElement.dataset.rotorCount = String(propellers.length);
  drone.add(visual);
  document.documentElement.dataset.droneModel = 'tello';
  $('renderer-status').textContent = 'Tello 3D model ready';
}, undefined, (error) => {
  console.error('Tello model could not load.', error);
  document.documentElement.dataset.droneModel = 'error';
  $('render-error').hidden = false;
  $('render-error').textContent = 'The Tello drone model could not load. Reload this page to try again.';
  $('renderer-status').textContent = 'Tello model unavailable';
});

const trailGeometry = new THREE.BufferGeometry();
trailGeometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(2400 * 3), 3));
trailGeometry.setDrawRange(0, 0);
const trail = new THREE.Line(trailGeometry, new THREE.LineBasicMaterial({ color: '#9be6c6' }));
scene.add(trail);
const tetherGeometry = new THREE.BufferGeometry();
const tether = new THREE.Line(tetherGeometry, new THREE.LineDashedMaterial({ color: '#9cafc0', dashSize: 0.12, gapSize: 0.12, transparent: true, opacity: 0.35 }));
scene.add(tether);
const targetPosition = new THREE.Vector3(), targetRotation = new THREE.Quaternion();
let data = null, following = false, initialized = false, ended = false, pending = false, lastTrailKey = '', lastTime = performance.now();
function follow(value) {
  following = value;
  $('follow-camera').setAttribute('aria-pressed', String(value));
}
$('reset-camera').onclick = () => { follow(false); controls.reset(); };
$('top-camera').onclick = () => { follow(false); camera.position.set(0, 9, 0.001); controls.target.set(0, 0, 0); controls.update(); };
$('follow-camera').onclick = () => follow(!following);
controls.addEventListener('start', () => follow(false));
$('show-trail').onchange = (event) => { trail.visible = event.target.checked; };

const PHASES = { planning: 'Planning', reviewing: 'Reviewing', awaiting_reply: 'Needs reply', awaiting_approval: 'Approve plan',
  executing: 'Flying', completed: 'Completed', failed: 'Failed', cancelled: 'Stopped', rejected: 'Rejected' };
const STEP_LABELS = { pending: 'pending', running: 'running', verified: 'verified', unverified: 'confirmed',
  deviated: 'deviated', failed: 'failed', cancelled: 'stopped' };

function connection(text, tone = '') { $('connection').textContent = text; $('connection').className = `badge ${tone}`; }
async function post(path, body) {
  const response = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error || 'Request failed');
  return result;
}
function updateControls() {
  const live = data?.connected && data?.fresh && !ended;
  const idle = live && !data?.busy && !pending;
  document.querySelectorAll('[data-preset]').forEach((button) => { button.disabled = !idle || data?.flying; });
  $('mission-input').disabled = !live;
  $('mission-send').disabled = !idle;
  const benchmarkRunning = data?.benchmark?.status === 'running';
  $('land').disabled = benchmarkRunning ? Boolean(data.benchmark.cancel_requested) : (!live || (!data?.flying && !data?.busy));
  $('emergency').disabled = !live || !data?.flying;
  $('quit').disabled = ended;
}
document.querySelectorAll('[data-preset]').forEach((button) => {
  button.onclick = async () => {
    pending = true; updateControls();
    try { await post('/api/preset', { name: button.dataset.preset }); follow(true); }
    catch (error) { $('mission-feedback').textContent = error.message; }
    finally { pending = false; updateControls(); }
  };
});
$('mission-form').onsubmit = async (event) => {
  event.preventDefault(); pending = true; updateControls();
  try {
    await post('/api/mission', { text: $('mission-input').value });
    $('mission-feedback').textContent = '';
    $('mission-input').value = '';
    follow(true);
  } catch (error) { $('mission-feedback').textContent = error.message; }
  finally { pending = false; updateControls(); }
};
$('mission-input').addEventListener('keydown', (event) => {
  if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); $('mission-form').requestSubmit(); }
});
$('land').onclick = () => post('/api/safety', { action: 'land' }).catch((error) => { $('mission-detail').textContent = error.message; });
$('emergency').onclick = () => {
  if (!confirm('Stop the motors now? The drone will fall.')) return;
  post('/api/safety', { action: 'emergency' }).catch((error) => { $('mission-detail').textContent = error.message; });
};
$('quit').onclick = async () => {
  if (!confirm('Land if needed and end this session?')) return;
  try {
    await post('/api/shutdown', {});
    ended = true; updateControls(); connection('Ended');
    $('mission').textContent = 'Session ended';
    $('mission-detail').textContent = 'Start Drone Harness again to fly another session.';
  } catch (error) { $('mission-detail').textContent = error.message; }
};

let promptId = null;
function updatePrompt(prompt) {
  $('prompt-form').hidden = !prompt;
  if (!prompt) { promptId = null; return; }
  const approval = prompt.kind === 'approval';
  if (promptId !== prompt.id) {
    promptId = prompt.id;
    $('prompt-answer').value = '';
    $('prompt-feedback').textContent = '';
  }
  $('prompt-label').textContent = approval ? 'Approve this flight plan?' : 'The agent needs an answer';
  $('prompt-text').textContent = prompt.text;
  $('prompt-plan').hidden = !approval;
  $('prompt-plan').textContent = prompt.plan || '';
  $('prompt-answer').hidden = approval;
  $('prompt-answer').required = !approval;
  $('prompt-send').textContent = approval ? 'Approve and fly' : 'Send answer';
  $('prompt-reject').hidden = !approval;
  $('prompt-send').disabled = $('prompt-reject').disabled = Boolean(prompt.answered);
}
async function answer(body) {
  $('prompt-send').disabled = $('prompt-reject').disabled = true;
  try { await post('/api/reply', { id: promptId, ...body }); $('prompt-feedback').textContent = 'Sent.'; }
  catch (error) { $('prompt-feedback').textContent = error.message; $('prompt-send').disabled = $('prompt-reject').disabled = false; }
}
$('prompt-form').onsubmit = (event) => {
  event.preventDefault();
  answer(data?.prompt?.kind === 'approval' ? { approve: true } : { text: $('prompt-answer').value });
};
$('prompt-reject').onclick = () => answer({ approve: false });

let runKey = '', logKey = '';
function updateRun(run, log) {
  const phase = run ? (run.result || run.phase) : 'idle';
  $('agent-phase').textContent = run ? PHASES[phase] || phase : 'Idle';
  $('agent-phase').className = `badge ${['executing', 'completed'].includes(phase) ? 'live' : ['failed', 'rejected', 'cancelled', 'awaiting_approval', 'awaiting_reply'].includes(phase) ? 'warning' : ''}`;
  const key = JSON.stringify(run);
  if (key !== runKey) {
    runKey = key;
    $('agent-task-prompt').textContent = run?.text || 'Nothing yet. Enter a command or choose a preset.';
    $('agent-summary').textContent = run?.summary || (data?.llm ? '' : 'Natural language is off: add DEEPSEEK_API_KEY to .env. Presets and “/dsl tk(1);sq(1);ld;” still work.');
    $('agent-plan').textContent = run?.plan || 'No plan yet.';
    const steps = run?.steps || [];
    const running = steps.findIndex((step) => step.status === 'running');
    $('agent-step-heading').textContent = running >= 0 ? `Flight steps · ${running + 1}/${steps.length}` : 'Flight steps';
    $('agent-steps').replaceChildren(...steps.map((step, index) => {
      const item = document.createElement('li');
      item.dataset.status = step.status;
      const number = document.createElement('span'); number.className = 'step-number'; number.textContent = index + 1;
      const command = document.createElement('code'); command.textContent = step.command;
      const status = document.createElement('span'); status.className = 'step-status';
      status.textContent = (STEP_LABELS[step.status] || step.status) + (step.corrected ? ' · corrected' : '');
      item.append(number, command, status);
      if (step.reason) item.title = step.reason;
      return item;
    }));
  }
  const newLogKey = log.at(-1)?.seq ?? 0;
  if (newLogKey !== logKey) {
    logKey = newLogKey;
    $('agent-events').replaceChildren(...log.slice().reverse().map((event) => {
      const item = document.createElement('li'); item.dataset.kind = event.type;
      const time = document.createElement('time'); time.textContent = new Date(event.time * 1000).toLocaleTimeString([], { hour12: false });
      const text = document.createElement('span'); text.textContent = event.summary;
      item.append(time, text);
      return item;
    }));
  }
}

function updateBenchmark(b) {
  $('benchmark-panel').hidden = !b;
  document.querySelector('.presets').hidden = Boolean(b);
  $('mission-form').hidden = Boolean(b);
  document.querySelector('.aside-intro').hidden = Boolean(b);
  if (!b) return;
  if (!following) follow(true);
  document.querySelector('aside .panel-title h2').textContent = 'Baseline';
  $('benchmark-label').textContent = `${b.mode === 'one_shot' ? 'ONE-SHOT' : 'AGENTIC'} BASELINE · ${b.suite === 'full' ? 'FULL LENGTH' : 'TT SCALE'} · ${b.scenario_count} SCENARIOS × ${b.repetitions}`;
  $('benchmark-count').textContent = `${b.completed} / ${b.total} complete`;
  $('benchmark-progress').max = b.total; $('benchmark-progress').value = b.completed;
  $('benchmark-passed').textContent = b.passed; $('benchmark-failed').textContent = b.failed;
  // Strict: passed the oracle and the flown path followed a reference plan in order.
  $('benchmark-strict').textContent = b.strict_passed ?? '—';
  $('benchmark-categories').textContent = Object.entries(b.by_category || {})
    .map(([k, v]) => `${k} ${v.passed}/${v.total} (strict ${v.strict_passed ?? '—'})`).join(' · ');
  const c = b.current;
  $('benchmark-context').textContent = c ? `Run ${c.repetition}/${b.repetitions} · ${c.category} · episode ${c.index}/${b.total} · ${c.id}` :
    (b.error || `Baseline ${b.status}. Results: ${b.results_path}`);
  const minutes = Math.floor(b.elapsed_s / 60);
  const eta = b.completed ? Math.ceil(b.elapsed_s / b.completed * (b.total - b.completed) / 60) : null;
  $('benchmark-time').textContent = `${b.model} · ${minutes} min elapsed${b.status === 'running' && eta !== null ? ` · ~${eta} min left` : ''}${b.provider_errors ? ` · ${b.provider_errors} API errors` : ''}`;
  $('land').textContent = b.status === 'running' ? (b.cancel_requested ? 'Stopping baseline…' : 'Stop baseline and land') : 'Land now';
}

function updateStatus() {
  const sim = data.mode === 'sim';
  $('mode-label').textContent = sim ? 'BUILT-IN SIMULATOR' : 'ROBOMASTER TT · LIVE';
  document.querySelector('.simulation').classList.toggle('real', !sim);
  $('mode-eyebrow').textContent = sim ? 'TELLO SDK 3.0 · SIMULATED TT' : 'TELLO SDK 3.0 · REAL DRONE';
  $('mode-intro').textContent = sim ? 'A simulated RoboMaster TT on this computer. The same commands fly the real drone.' :
    'Commands go to the real RoboMaster TT over its Wi-Fi. Keep the flight area clear.';
  const limits = data.limits;
  $('limits').textContent = limits ? `≤ ${limits.max_height_m} m high · ≤ ${limits.max_radius_m} m out` : '—';
  $('tof').textContent = data.tof != null ? `${data.tof.toFixed(2)} m` : '—';
  $('temperature').textContent = data.temperature != null ? `${data.temperature.toFixed(0)} °C` : '—';
  $('armed').textContent = data.flying ? 'FLYING' : 'LANDED';
  $('armed').className = `badge ${data.flying ? 'flying' : ''}`;
  const run = data.run;
  $('mission').textContent = data.busy ? (PHASES[run?.phase] || 'Working') : data.flying ? 'Hovering' : 'Ready';
  $('mission-detail').textContent = data.busy ? (run?.summary || 'Working on your request.') :
    data.flying ? 'Hovering and waiting for your next command. Land when you are done.' :
    `On the ground. Battery ${data.battery ?? '—'}%. Enter a command or choose a test flight.`;
}

async function poll() {
  if (ended) return;
  try {
    const response = await fetch('/api/state', { cache: 'no-store' });
    if (!response.ok) throw new Error('State unavailable');
    data = await response.json();
    const live = data.connected && data.fresh;
    connection(live ? (data.flying ? 'In flight' : 'Live telemetry') : 'No state packets', live ? 'live' : 'warning');
    $('altitude').textContent = live ? Math.max(0, data.height).toFixed(2) : '—';
    $('speed').textContent = live ? data.speed.toFixed(2) : '—';
    $('heading').textContent = live && data.yaw != null ? `${Math.round(data.yaw)}°` : '—';
    $('battery').textContent = live && data.battery != null ? `${data.battery}%` : '—';
    $('telemetry-health').textContent = live ? 'Live · 5 Hz display' : 'Waiting for state packets';
    updateStatus();
    updateBenchmark(data.benchmark);
    updateRun(data.run, data.log);
    updatePrompt(data.prompt);
    renderer.domElement.dataset.rotorState = rotorAngularSpeed > 0.1 ? 'spinning' : 'stopped';
    if (live) {
      targetPosition.set(data.position[0], Math.max(0, data.position[1]) + 0.075, data.position[2]);
      const [roll, pitch, yaw] = data.attitude;
      targetRotation.setFromEuler(new THREE.Euler(pitch, -yaw, -roll, 'YXZ'));
      if (!initialized) { drone.position.copy(targetPosition); drone.quaternion.copy(targetRotation); initialized = true; }
      drone.visible = true;
      const trailKey = data.trail.length + '/' + JSON.stringify(data.trail.at(-1));
      if (trailKey !== lastTrailKey) {
        const positions = trailGeometry.getAttribute('position');
        data.trail.forEach(([x, y, z], index) => positions.setXYZ(index, x, Math.max(0, y) + 0.02, z));
        positions.needsUpdate = true;
        trailGeometry.setDrawRange(0, data.trail.length);
        trailGeometry.computeBoundingSphere();
        lastTrailKey = trailKey;
      }
      tetherGeometry.setFromPoints([new THREE.Vector3(data.position[0], 0.01, data.position[2]), targetPosition]);
      tether.computeLineDistances();
    }
  } catch {
    if (data) { data.connected = false; data.fresh = false; }
    connection('Reconnecting', 'warning');
    $('telemetry-health').textContent = 'Connection lost';
    $('mission-detail').textContent = 'The Drone Harness server is not responding. Start it again if you closed it.';
    for (const id of ['altitude', 'speed', 'heading', 'battery']) $(id).textContent = '—';
  } finally { updateControls(); if (!ended) setTimeout(poll, 200); }
}
poll();
renderer.setAnimationLoop((time) => {
  const dt = Math.min((time - lastTime) / 1000, 0.1); lastTime = time;
  // Visual only: the TT reports flight state, not motor RPM.
  const targetRotorSpeed = data?.fresh && data?.connected && data?.flying ? 110 : 0;
  rotorAngularSpeed += (targetRotorSpeed - rotorAngularSpeed) * (1 - Math.exp(-7 * dt));
  if (rotorAngularSpeed < 0.01) rotorAngularSpeed = 0;
  propellers.forEach((pivot, index) => {
    const direction = index % 2 ? -1 : 1;
    pivot.rotation.z = (pivot.rotation.z + direction * rotorAngularSpeed * dt) % (Math.PI * 2);
  });
  if (data?.fresh) {
    drone.position.lerp(targetPosition, 1 - Math.exp(-12 * dt));
    drone.quaternion.slerp(targetRotation, 1 - Math.exp(-12 * dt));
  }
  if (following && initialized) {
    const shift = drone.position.clone().sub(controls.target);
    controls.target.addScaledVector(shift, 1 - Math.exp(-4 * dt));
    camera.position.addScaledVector(shift, 1 - Math.exp(-4 * dt));
  }
  controls.update();
  renderer.render(scene, camera);
});
