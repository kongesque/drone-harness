import * as THREE from 'three';
import { OrbitControls } from '/lib/OrbitControls.js';
import { GLTFLoader } from '/lib/GLTFLoader.js';

const $ = (id) => document.getElementById(id);
const viewport = $('viewport');
const scene = new THREE.Scene();
scene.background = new THREE.Color('#1b2634');
scene.fog = new THREE.Fog('#1b2634', 28, 85);
const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 160);
camera.position.set(12, 10, 14);
let renderer;
try {
  renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.35;
  renderer.domElement.setAttribute('aria-label', 'Live 3D flight simulation. Drag to orbit and scroll to zoom.');
  viewport.append(renderer.domElement);
  $('renderer-status').textContent = '3D renderer ready · live simulator telemetry';
  document.documentElement.dataset.renderer = 'webgl';
} catch (error) {
  $('render-error').hidden = false;
  $('render-error').textContent = '3D rendering could not start. Open this page in Chrome with hardware acceleration enabled.';
  $('renderer-status').textContent = '3D renderer unavailable';
  throw error;
}
const controls = new OrbitControls(camera, renderer.domElement);
controls.target.set(0, 1.8, 0);
controls.enableDamping = true;
controls.minDistance = 3;
controls.maxDistance = 65;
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
Object.assign(sun.shadow.camera, { left: -18, right: 18, top: 18, bottom: -18, near: 0.5, far: 65 });
sun.shadow.bias = -0.0004;
scene.add(sun);
const ground = new THREE.Mesh(new THREE.PlaneGeometry(200, 200), new THREE.MeshStandardMaterial({ color: '#2a3847', roughness: 1 }));
ground.rotation.x = -Math.PI / 2;
ground.position.y = -0.02;
ground.receiveShadow = true;
scene.add(ground);
const grid = new THREE.GridHelper(100, 100, '#597078', '#3b4c5d');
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
const pad = mesh(new THREE.CylinderGeometry(1.12, 1.12, 0.04, 64), '#293e43', scene, [0, 0.01, 0]);
const ring = mesh(new THREE.TorusGeometry(0.96, 0.012, 8, 80), '#c6b28a', scene, [0, 0.04, 0]);
ring.rotation.x = Math.PI / 2;
for (const x of [-0.22, 0.22]) mesh(new THREE.BoxGeometry(0.09, 0.008, 0.65), '#b9bdaf', pad, [x, 0.027, 0]);
mesh(new THREE.BoxGeometry(0.45, 0.008, 0.09), '#b9bdaf', pad, [0, 0.027, 0]);

function label(text, x, z, color = '#91a6b9') {
  const canvas = document.createElement('canvas');
  canvas.width = 128; canvas.height = 64;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = color;
  ctx.font = '500 30px sans-serif';
  ctx.textAlign = 'center'; ctx.fillText(text, 64, 43);
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(canvas), transparent: true, depthTest: false }));
  sprite.position.set(x, 0.12, z); sprite.scale.set(1.3, 0.65, 1);
  scene.add(sprite);
}
label('N', 0, -7, '#b8d7cb'); label('E', 7, 0); label('S', 0, 7); label('W', -7, 0);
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
  // Match the previous display footprint. Telemetry and simulated physics stay in meters.
  const scale = 1.34 / Math.max(size.x, size.z);
  visual.scale.setScalar(scale);
  visual.position.set(-center.x * scale, -bounds.min.y * scale - 0.25, -center.z * scale);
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
  $('renderer-status').textContent = 'Tello 3D model ready · live simulator telemetry';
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
let data = null, following = false, initialized = false, stopped = false, pending = false, benchmarkSeen = false, lastTrailKey = '', lastTime = performance.now();
function follow(value) {
  following = value;
  $('follow-camera').setAttribute('aria-pressed', String(value));
}
$('reset-camera').onclick = () => { follow(false); controls.reset(); };
$('top-camera').onclick = () => { follow(false); camera.position.set(0, 22, 0.001); controls.target.set(0, 0, 0); controls.update(); };
$('follow-camera').onclick = () => follow(!following);
controls.addEventListener('start', () => follow(false));
$('show-trail').onchange = (event) => { trail.visible = event.target.checked; };

function connection(text, tone = '') { $('connection').textContent = text; $('connection').className = `badge ${tone}`; }
function updateControls() {
  const canFly = data?.ready && data?.fresh && data?.connected && !data?.busy && !data?.armed && !data?.agent && !pending && !stopped;
  document.querySelectorAll('[data-command]').forEach((button) => { button.disabled = !canFly; });
  $('mission-input').disabled = !data?.interactive || data?.busy || pending;
  $('mission-send').disabled = !data?.interactive || !data?.ready || !data?.fresh || !data?.connected || data?.busy || pending;
  const benchmark = data?.benchmark;
  $('stop').disabled = !data?.ready || data?.busy || (data?.agent && !benchmark && !data?.interactive) || pending || stopped;
  $('cancel-baseline').disabled = !benchmark || benchmark.status !== 'running' || benchmark.cancel_requested || pending;
}
async function submit(command) {
  pending = true; updateControls();
  try {
    const response = await fetch('/api/command', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ command }) });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'The flight could not start.');
    if (command === 'stop') {
      stopped = true; connection('Stopped'); $('mission').textContent = 'Simulator stopped';
      $('mission-detail').textContent = 'Open View Flight.command to start a new session.';
    }
  } catch (error) { $('mission-detail').textContent = error.message; }
  finally { pending = false; updateControls(); }
}
document.querySelectorAll('[data-command]').forEach((button) => { button.onclick = () => submit(button.dataset.command); });
$('mission-form').onsubmit = async (event) => {
  event.preventDefault(); pending = true; updateControls();
  try {
    const response = await fetch('/api/mission', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({text:$('mission-input').value})});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Could not start mission');
    $('mission-feedback').textContent = 'Command accepted. Follow the plan and steps in Agent activity.';
  } catch (error) { $('mission-feedback').textContent = error.message; }
  finally { pending = false; updateControls(); }
};
$('stop').onclick = () => submit('stop');
$('cancel-baseline').onclick = () => submit('cancel_baseline');
function updateBenchmark(benchmark) {
  $('benchmark-panel').hidden = !benchmark;
  document.querySelector('.presets').hidden = Boolean(benchmark);
  if (!benchmark) return;
  if (!benchmarkSeen) { follow(true); benchmarkSeen = true; }
  const full = benchmark.mode === 'full';
  document.querySelector('aside .panel-title h2').textContent = full ? 'Full agentic evaluation' : 'Baseline evaluation';
  $('benchmark-label').textContent = `${full ? 'FULL AGENTIC' : 'ONE-SHOT BASELINE'} · ${benchmark.scenario_count ?? 75} SCENARIOS × ${benchmark.repetitions ?? 5}`;
  document.querySelector('.aside-intro').textContent = full ?
    `${benchmark.planner_review ? 'Plan review, clarification, flight state' : 'Flight state'}, history, verified steps, and up to two recovery replans. All flights stay in the local simulator.` :
    'One plan per task. No review or replanning. All flights stay in the local simulator.';
  $('cancel-baseline').textContent = full ? 'Stop evaluation and land' : 'Stop baseline and land';
  $('benchmark-count').textContent = `${benchmark.completed} / ${benchmark.total} complete`;
  $('benchmark-progress').value = benchmark.completed;
  $('benchmark-progress').max = benchmark.total;
  $('benchmark-passed').textContent = benchmark.passed;
  $('benchmark-failed').textContent = benchmark.failed;
  const current = benchmark.current;
  $('benchmark-context').textContent = current ? `Run ${current.repetition}/${benchmark.repetitions ?? 5} · ${current.category} · test ${current.index}/${benchmark.total}` : benchmark.status;
  const minutes = Math.floor(benchmark.elapsed_s / 60);
  const eta = benchmark.completed > 0 ? Math.ceil((benchmark.elapsed_s / benchmark.completed) * (benchmark.total - benchmark.completed) / 60) : null;
  $('benchmark-time').textContent = `${benchmark.model} · ${minutes} min elapsed${benchmark.status === 'running' && eta !== null ? ` · ~${eta} min remaining` : ''}${benchmark.resume_count ? ' · resumed' : ''}`;
  $('mission').textContent = benchmark.status === 'running' ? (benchmark.cancel_requested ? 'Stopping baseline…' : `Flight ${current?.index ?? 1} / ${benchmark.total}`) : `Baseline ${benchmark.status}`;
  $('mission-detail').textContent = benchmark.error || current?.command || `${benchmark.passed} passed; ${benchmark.failed} failed. Results are ready to download.`;
}
let activityKey = '';
function updateActivity(activity, benchmark) {
  $('agent-panel').hidden = !benchmark;
  document.body.classList.toggle('has-activity', Boolean(benchmark));
  if (!benchmark) return;
  const key = `${benchmark.current?.index}/${activity?.revision}/${benchmark.status}`;
  if (key === activityKey) return;
  activityKey = key;
  $('agent-task-prompt').textContent = benchmark.current?.command || 'No active test. Evaluation results are saved.';
  const terminal = benchmark.status !== 'running';
  const phase = terminal ? benchmark.status : activity?.phase || 'setup';
  const labels = { setup: 'Preparing', planning: 'Planning', reviewing: 'Reviewing', clarification: 'Needs reply', planned: 'Plan ready', executing: 'Executing',
    checking: 'Checking', recovery: 'Recovery', completed: 'Completed', cancelled: 'Stopped', failed: 'Failed', error: 'API error' };
  $('agent-phase').textContent = labels[phase] || phase;
  $('agent-phase').className = `badge ${['executing', 'completed', 'planned'].includes(phase) ? 'live' : ['failed', 'error', 'recovery'].includes(phase) ? 'warning' : ''}`;
  $('agent-summary').textContent = terminal ? benchmark.error || `Evaluation ${benchmark.status}. Results are saved.` :
    activity?.summary || 'Preparing the simulated vehicle for the current task.';
  const context = activity?.context;
  $('agent-context').textContent = context ?
    `${context.enabled ? `${context.conversation_messages} context message${context.conversation_messages === 1 ? '' : 's'} · ${context.completed_steps} prior steps` : 'Runtime context disabled'} · ${context.replans}/${context.max_replans} replans used` : '';
  $('agent-plan').textContent = activity?.plan || 'Waiting for a plan…';
  const steps = activity?.steps || [];
  const running = steps.findIndex((step) => step.status === 'running');
  $('agent-step-heading').textContent = running >= 0 ? `Flight steps · ${running + 1}/${steps.length}` : 'Flight steps';
  $('agent-steps').replaceChildren(...steps.map((step, index) => {
    const item = document.createElement('li');
    item.dataset.status = step.status;
    const number = document.createElement('span'); number.className = 'step-number'; number.textContent = index + 1;
    const command = document.createElement('code'); command.textContent = step.command;
    const status = document.createElement('span'); status.className = 'step-status';
    status.textContent = step.recovered ? 'recovered' : step.status === 'passed' && step.verified ? 'verified' : step.status;
    item.append(number, command, status);
    if (step.reason) item.title = step.reason;
    return item;
  }));
  $('agent-events').replaceChildren(...(activity?.events || []).slice().reverse().map((event) => {
    const item = document.createElement('li'); item.dataset.kind = event.kind;
    const time = document.createElement('time'); time.textContent = new Date(event.time * 1000).toLocaleTimeString([], {hour12:false});
    const text = document.createElement('span'); text.textContent = data?.interactive && event.kind === 'steps_finished' ? 'Flight steps finished.' : event.summary;
    item.append(time, text);
    return item;
  }));
}
let clarificationId = null;
function updateClarification(question) {
  $('clarification-form').hidden = !question?.pending;
  if (!question?.pending) { clarificationId = null; return; }
  if (clarificationId !== question.id) {
    clarificationId = question.id;
    $('clarification-answer').value = '';
    $('clarification-feedback').textContent = '';
  }
  $('clarification-question').textContent = question.question;
  $('clarification-send').disabled = Boolean(question.submitted);
  if (question.submitted) $('clarification-feedback').textContent = 'Answer sent. Waiting for the agent…';
}
$('clarification-form').onsubmit = async (event) => {
  event.preventDefault();
  $('clarification-send').disabled = true;
  try {
    const response = await fetch('/api/clarification', {method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({id:clarificationId,text:$('clarification-answer').value})});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    $('clarification-feedback').textContent = 'Answer sent. Waiting for the agent…';
  } catch (error) {
    $('clarification-feedback').textContent = error.message;
    $('clarification-send').disabled = false;
  }
};
async function poll() {
  if (stopped) return;
  try {
    const response = await fetch('/api/state', { cache: 'no-store' });
    if (!response.ok) throw new Error('Telemetry unavailable');
    data = await response.json();
    const fresh = data.connected && data.fresh;
    connection(fresh ? (data.armed ? 'In flight' : 'Live telemetry') : (data.connected ? 'Acquiring GPS' : 'Connecting'), fresh ? 'live' : 'warning');
    $('altitude').textContent = fresh ? Math.max(0, data.position[1]).toFixed(2) : '—';
    $('speed').textContent = fresh ? data.speed.toFixed(2) : '—';
    $('heading').textContent = fresh ? `${((data.attitude[2] * 180 / Math.PI + 360) % 360).toFixed(0)}°` : '—';
    $('battery').textContent = data.connected && data.battery !== null ? `${data.battery}%` : '—';
    $('mode').textContent = data.mode;
    $('armed').textContent = data.armed ? 'ARMED' : 'DISARMED';
    $('armed').className = `badge ${data.armed ? 'flying' : ''}`;
    $('mission').textContent = data.agent ? 'Terminal mission control' : data.mission;
    $('mission-detail').textContent = data.agent ? 'Enter natural-language tasks in Terminal. This view follows the flight live.' :
      !data.ready ? 'Waiting for GPS and autopilot initialization. This usually takes about 40 seconds.' :
      data.busy ? 'Executing in ArduPilot. Position and attitude are streamed live below.' :
      data.result === true ? 'All flight steps verified. The drone has landed. Choose another flight whenever you’re ready.' :
      data.result === false ? 'A flight check failed. Inspect the simulation log before trying again.' : 'Simulator ready. Choose a flight to see it in motion.';
    $('telemetry-health').textContent = fresh ? 'Live · 5 Hz display' : 'Waiting for fresh data';
    updateBenchmark(data.benchmark);
    $('mission-form').hidden = !data.interactive;
    if (data.interactive) {
      if (!benchmarkSeen) { follow(true); benchmarkSeen = true; }
      document.querySelector('.presets').hidden = true;
      document.querySelector('aside .panel-title h2').textContent = 'Interactive flight';
      document.querySelector('.aside-intro').textContent = 'Give the agent a flight command. Plans are reviewed and each step is checked in the local simulator.';
      $('mission').textContent = data.mission;
      $('mission-detail').textContent = data.busy ? 'The agent is working on your command.' : 'Ready for your next command. Current flight state and conversation history are retained.';
    }
    document.querySelector('.agent-task .eyebrow').textContent = data.interactive ? 'YOUR COMMAND' : 'TEST PROMPT';
    updateActivity(data.activity, data.benchmark || (data.interactive ? {status:'running',current:{index:data.interactive_index,command:data.interactive_task || 'Enter your first flight command.'}} : null));
    updateClarification(data.clarification);
    // Expose the actual mesh phases for browser diagnostics, sampled with telemetry.
    renderer.domElement.dataset.rotorAngles = JSON.stringify(propellers.map((pivot) => pivot.rotation.z));
    renderer.domElement.dataset.rotorState = rotorAngularSpeed > 0.1 ? 'spinning' : 'stopped';
    if (data.position && fresh) {
      targetPosition.set(data.position[0], Math.max(0, data.position[1]) + 0.27, data.position[2]);
      const [roll, pitch, yaw] = data.attitude;
      targetRotation.setFromEuler(new THREE.Euler(pitch, -yaw, -roll, 'YXZ'));
      if (!initialized) { drone.position.copy(targetPosition); drone.quaternion.copy(targetRotation); initialized = true; }
      drone.visible = true;
      const trailKey = data.trail.length + '/' + JSON.stringify(data.trail.at(-1));
      if (trailKey !== lastTrailKey) {
        const positions = trailGeometry.getAttribute('position');
        data.trail.forEach(([east, up, south], index) => positions.setXYZ(index, east, Math.max(0, up) + 0.06, south));
        positions.needsUpdate = true;
        trailGeometry.setDrawRange(0, data.trail.length);
        trailGeometry.computeBoundingSphere();
        lastTrailKey = trailKey;
      }
      tetherGeometry.setFromPoints([new THREE.Vector3(data.position[0], 0.02, data.position[2]), targetPosition]);
      tether.computeLineDistances();
    }
  } catch {
    if (data) { data.connected = false; data.fresh = false; }
    connection('Reconnecting', 'warning');
    $('telemetry-health').textContent = 'Connection lost';
    $('mission-detail').textContent = 'Waiting for the local simulator to reconnect.';
    if (data?.benchmark) {
      $('agent-phase').textContent = 'Reconnecting';
      $('agent-phase').className = 'badge warning';
      $('agent-summary').textContent = 'Waiting for the simulator service. Saved benchmark results are retained.';
      activityKey = '';
    }
    for (const id of ['altitude', 'speed', 'heading', 'battery']) $(id).textContent = '—';
  } finally { updateControls(); if (!stopped) setTimeout(poll, 200); }
}
poll();
renderer.setAnimationLoop((time) => {
  const dt = Math.min((time - lastTime) / 1000, 0.1); lastTime = time;
  // Visual speed only: this telemetry stream carries arming state, not motor RPM.
  const targetRotorSpeed = data?.fresh && data?.connected && data?.armed ? 110 : 0;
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
