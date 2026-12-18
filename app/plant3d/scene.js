// 3D plant view. Streamlit sends the hourly readings and detected events once; playback runs here,
// so moving through time causes no Python rerun. Clicking a unit returns its meter to Streamlit.
import * as THREE from "./vendor/three.bundle.min.js";
import { SoftwareRenderer } from "./software.js?v=5";
import { buildUnit, setDetail, WATER } from "./units.js?v=3";

const $ = (id) => document.getElementById(id);
const send = (type, data = {}) => window.parent.postMessage({ isStreamlitMessage: true, type, ...data }, "*");

const STAGE_HEIGHT = 500;
const FRAME_HEIGHT = STAGE_HEIGHT + 64 + 28;
const SPACING_X = 11.4; // world units between neighbouring config positions
const SPACING_Z = 8.8;
const PAD_HALF = 3.1;
const PIPE_Y = 1.2;
const HOURS_PER_SECOND = 8;
const SPEEDS = [1, 3, 8];
const CALM = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

const number = new Intl.NumberFormat("tr-TR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const flowText = (value) => (value == null ? "veri yok" : `${number.format(value)} m³/h`);

let data = null; // last render arguments
let dataKey = "";
let hour = 0;
let playing = false;
let speed = 0;
let clicks = 0;
let plant = null;

// ---------- three.js setup ----------
let renderer;
try {
  renderer = new THREE.WebGLRenderer({ canvas: $("scene"), antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
} catch {
  renderer = new SoftwareRenderer($("scene")); // same scene without WebGL
  setDetail(0.7);
}
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(26, 1, 1, 400);
const controls = new THREE.OrbitControls(camera, $("scene"));
Object.assign(controls, { enableDamping: true, enableZoom: false, enablePan: false, minPolarAngle: 0.25, maxPolarAngle: 1.35 });
scene.add(new THREE.HemisphereLight(0xffffff, 0xc3d2dc, 2.1));
const sun = new THREE.DirectionalLight(0xfff6e8, 2.3);
sun.position.set(-18, 34, 16);
sun.castShadow = true;
sun.shadow.mapSize.set(2048, 2048);
sun.shadow.radius = 4;
sun.shadow.normalBias = 0.05;
Object.assign(sun.shadow.camera, { left: -34, right: 34, top: 26, bottom: -26, near: 1, far: 90 });
scene.add(sun);
const ground = new THREE.Mesh(new THREE.PlaneGeometry(160, 120), new THREE.ShadowMaterial({ color: 0x23475c, opacity: 0.2 }));
ground.rotation.x = -Math.PI / 2;
ground.receiveShadow = true;
scene.add(ground);

// Light bands on white: multiplied by the pipe color, they show direction and speed.
const bandCanvas = document.createElement("canvas");
bandCanvas.width = 4;
bandCanvas.height = 64;
const bandContext = bandCanvas.getContext("2d");
const bandGradient = bandContext.createLinearGradient(0, 0, 0, 64);
for (const [stop, color] of [[0, "#6f7f95"], [0.42, "#ffffff"], [0.62, "#ffffff"], [1, "#6f7f95"]]) bandGradient.addColorStop(stop, color);
bandContext.fillStyle = bandGradient;
bandContext.fillRect(0, 0, 4, 64);

const UP = new THREE.Vector3(0, 1, 0);
const JOINT = new THREE.MeshStandardMaterial({ color: 0xb9c8d3, roughness: 0.5, metalness: 0.2 });

function makePipe(parent, from, to, radius) {
  const length = from.distanceTo(to);
  const map = new THREE.CanvasTexture(bandCanvas);
  map.wrapT = THREE.RepeatWrapping;
  map.repeat.set(1, Math.max(1, length / 2));
  const material = new THREE.MeshStandardMaterial({ color: WATER, map, roughness: 0.35 });
  const mesh = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius, length, 20, 1, true), material);
  mesh.position.copy(from).add(to).multiplyScalar(0.5);
  mesh.quaternion.setFromUnitVectors(UP, to.clone().sub(from).normalize());
  mesh.castShadow = true;
  parent.add(mesh);
  for (const end of [from, to]) {
    const joint = new THREE.Mesh(new THREE.SphereGeometry(radius * 1.25, 20, 14), JOINT);
    joint.position.copy(end);
    joint.castShadow = true;
    parent.add(joint);
  }
  return { material, map, from, to, radius, flow: () => 0 };
}

function makeDrops(parent, pick) {
  const count = 70;
  const mesh = new THREE.InstancedMesh(
    new THREE.SphereGeometry(0.19, 10, 8),
    new THREE.MeshStandardMaterial({ color: WATER, roughness: 0.2 }),
    count,
  );
  mesh.frustumCulled = false;
  mesh.visible = false;
  parent.add(mesh);
  const drops = Array.from({ length: count }, (_, i) => ({
    at: pick(i, count).add(new THREE.Vector3(0.75 * Math.sin(i * 7.3), 0, 0.75 * Math.cos(i * 4.1))),
    phase: (i * 0.618) % 1,
  }));
  const matrix = new THREE.Matrix4();
  return (visible, time) => {
    mesh.visible = visible;
    if (!visible) return;
    drops.forEach(({ at, phase }, i) => {
      const life = (time * 1.1 + phase) % 1;
      matrix.makeScale(1, 1.4, 1).setPosition(at.x, Math.max(0.05, at.y * (1 - life * life)), at.z);
      mesh.setMatrixAt(i, matrix);
    });
    mesh.instanceMatrix.needsUpdate = true;
  };
}

// ---------- plant ----------
function buildPlant() {
  const root = new THREE.Group();
  const xs = data.nodes.map((n) => n.pos[0]);
  const ys = data.nodes.map((n) => n.pos[1]);
  const midX = (Math.min(...xs) + Math.max(...xs)) / 2;
  const midY = (Math.min(...ys) + Math.max(...ys)) / 2;
  const nodes = new Map();

  for (const spec of data.nodes) {
    const at = new THREE.Vector3((spec.pos[0] - midX) * SPACING_X, 0, -(spec.pos[1] - midY) * SPACING_Z);
    const unit = buildUnit(spec.id);
    unit.group.position.copy(at);
    unit.group.userData.meter = spec.meter;
    const ring = new THREE.Mesh(
      new THREE.RingGeometry(PAD_HALF - 0.28, PAD_HALF, 64),
      new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true }),
    );
    ring.rotation.x = -Math.PI / 2;
    ring.position.set(at.x, 0.04, at.z);
    root.add(unit.group, ring);
    const spill = makeDrops(root, (i, count) => {
      const angle = (i / count) * Math.PI * 2;
      return new THREE.Vector3(at.x + Math.cos(angle) * 2.5, 1.1, at.z + Math.sin(angle) * 2.5);
    });
    const label = document.createElement("button");
    label.className = "label";
    label.innerHTML = "<b></b><span></span>";
    label.onclick = () => choose(spec.meter);
    $("labels").append(label);
    nodes.set(spec.meter, {
      ...spec, at, unit, ring, spill, label,
      tag: new THREE.Vector3(at.x, 0, at.z + PAD_HALF - 0.5), // labels sit in front, so they never hide the unit
      peak: Math.max(1, ...data.flows[spec.meter].filter((v) => v != null)),
    });
  }

  const typical = (meter) => {
    const values = data.flows[meter].filter((v) => v != null);
    return values.reduce((sum, v) => sum + v, 0) / Math.max(1, values.length);
  };
  const largest = Math.max(...data.nodes.map((n) => typical(n.meter)), 1);
  const radius = (flow) => 0.13 + 0.3 * Math.sqrt(Math.abs(flow) / largest);
  const now = (meter) => data.flows[meter][hour];

  // A zone is one manifold: its inlet meters feed a header, its outlet meters draw from it.
  const zones = data.zones.map((zone) => {
    const inputs = zone.inputs.map((m) => nodes.get(m));
    const outputs = zone.outputs.map((m) => nodes.get(m));
    const left = Math.max(...inputs.map((n) => n.at.x)) + PAD_HALF;
    const right = Math.min(...outputs.map((n) => n.at.x)) - PAD_HALF;
    const x = (left + right) / 2;
    const point = (px, pz) => new THREE.Vector3(px, PIPE_Y, pz);
    const pipes = [];
    const connect = (from, to, size, flow) => {
      if (from.distanceTo(to) < 0.01) return;
      pipes.push(Object.assign(makePipe(root, from, to, radius(size)), { flow }));
    };
    for (const n of inputs) connect(point(n.at.x + PAD_HALF - 0.6, n.at.z), point(x, n.at.z), typical(n.meter), () => now(n.meter));
    for (const n of outputs) connect(point(x, n.at.z), point(n.at.x - PAD_HALF + 0.6, n.at.z), typical(n.meter), () => now(n.meter));
    const taps = [...inputs.map((n) => [n, 1]), ...outputs.map((n) => [n, -1])].sort((a, b) => a[0].at.z - b[0].at.z);
    for (let i = 0; i + 1 < taps.length; i++) {
      const before = taps.slice(0, i + 1);
      const net = (read) => before.reduce((sum, [n, sign]) => sum + sign * (read(n.meter) ?? 0), 0);
      connect(point(x, taps[i][0].at.z), point(x, taps[i + 1][0].at.z), net(typical), () => net(now));
    }
    // Meters locate a leak only to the zone, so drops fall along all of its pipes.
    const total = pipes.reduce((sum, p) => sum + p.from.distanceTo(p.to), 0);
    const spill = makeDrops(root, (i, count) => {
      let along = ((i + 0.5) / count) * total;
      for (const p of pipes) {
        const length = p.from.distanceTo(p.to);
        if (along <= length) return p.from.clone().lerp(p.to, along / length);
        along -= length;
      }
      return pipes[0].from.clone();
    });
    return { ...zone, pipes, spill };
  });
  scene.add(root);
  return { root, nodes, zones };
}

function disposePlant() {
  if (!plant) return;
  scene.remove(plant.root);
  plant.root.traverse((item) => {
    item.geometry?.dispose();
    if (item.isMesh && item.material.map) item.material.map.dispose();
  });
  $("labels").replaceChildren();
}

// Closest view in which every unit and its label fit, for any frame shape.
function resetView() {
  const direction = new THREE.Vector3(-0.07, 1.2, 1).normalize();
  const points = [...plant.nodes.values()].flatMap(({ at }) =>
    [-PAD_HALF, PAD_HALF].flatMap((dx) => [
      new THREE.Vector3(at.x + dx, 3.2, at.z - 1.5),
      new THREE.Vector3(at.x + dx, 0, at.z + PAD_HALF + 1.9), // room for the label
    ]),
  );
  const target = new THREE.Vector3(0, 0, 0);
  const range = (axis) => {
    const values = points.map((p) => p.clone().project(camera)[axis]);
    return [Math.min(...values), Math.max(...values)];
  };
  let distance = 30;
  for (; distance < 250; distance += 1) {
    // Two passes: center the projected plant, then test its size.
    for (let pass = 0; pass < 2; pass++) {
      camera.position.copy(target).addScaledVector(direction, distance);
      camera.lookAt(target);
      camera.updateMatrixWorld();
      const half = distance * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
      const [left, right] = range("x");
      const [bottom, top] = range("y");
      target.x += ((left + right) / 2) * half * camera.aspect;
      target.z -= ((bottom + top) / 2) * half / direction.y;
    }
    const [left, right] = range("x");
    const [bottom, top] = range("y");
    if (right - left < 1.92 && top - bottom < 1.9) break;
  }
  camera.position.copy(target).addScaledVector(direction, distance);
  controls.target.copy(target);
  Object.assign(controls, { minDistance: distance * 0.35, maxDistance: distance * 1.4 });
  controls.update();
}

function zoom(factor) {
  const offset = camera.position.clone().sub(controls.target);
  offset.setLength(THREE.MathUtils.clamp(offset.length() * factor, controls.minDistance, controls.maxDistance));
  camera.position.copy(controls.target).add(offset);
}

function resize() {
  const width = $("stage").clientWidth;
  if (!width) return;
  renderer.setSize(width, STAGE_HEIGHT, false);
  camera.aspect = width / STAGE_HEIGHT;
  camera.updateProjectionMatrix();
  if (plant) resetView();
  if (data) drawTimeline();
}

// ---------- state at the current hour ----------
const activeEvents = () => data.events.filter((e) => e.start <= hour && hour <= e.end);

function showHour() {
  const time = new Date(data.start_ms + hour * 3600e3);
  $("date").textContent = time.toLocaleString("tr-TR", {
    timeZone: data.timezone, day: "numeric", month: "long", weekday: "long", hour: "2-digit", minute: "2-digit",
  });
  const active = activeEvents();
  $("status").replaceChildren(
    ...(active.length
      ? active.map((event) => {
          const chip = document.createElement("div");
          chip.className = "chip";
          chip.style.setProperty("--kind", data.kinds[event.kind].color);
          chip.textContent = `${data.kinds[event.kind].icon} ${data.kinds[event.kind].label}: ${event.label}`;
          return chip;
        })
      : ["Bu saatte alarm yok"]),
  );
  $("seek").value = hour;
  $("seek").setAttribute("aria-valuetext", $("date").textContent);
  moveCursor();
  if (!plant) return;

  for (const node of plant.nodes.values()) {
    const event = active.find((e) => e.location === node.id);
    const kind = event && data.kinds[event.kind];
    node.alarm = kind;
    node.leaking = event?.kind === "leak";
    node.label.classList.toggle("alarm", Boolean(kind));
    node.label.classList.toggle("selected", node.meter === data.selected);
    node.label.style.setProperty("--kind", kind?.color ?? "");
    node.label.firstChild.textContent = kind ? `${kind.icon} ${node.label_text}` : node.label_text;
    node.label.lastChild.textContent = `${node.meter} · ${flowText(data.flows[node.meter][hour])}`;
    node.ring.material.color.set(kind?.color ?? (node.meter === data.selected ? WATER : 0xffffff));
  }
  for (const zone of plant.zones) {
    const event = active.find((e) => e.location === zone.id);
    zone.leaking = Boolean(event);
    for (const pipe of zone.pipes) pipe.material.color.set(event ? data.kinds[event.kind].color : WATER);
  }
}

function seek(target) {
  hour = THREE.MathUtils.clamp(Math.round(target), 0, data.hours - 1);
  showHour();
}

function choose(meter) {
  clicks += 1;
  data.selected = meter;
  showHour();
  send("streamlit:setComponentValue", { value: { meter, clicks }, dataType: "json" });
}

// ---------- timeline ----------
function drawTimeline() {
  const width = $("track").clientWidth;
  const x = (h) => (h / Math.max(1, data.hours - 1)) * width;
  const intake = Array.from({ length: data.hours }, (_, h) => {
    const values = data.intake.map((m) => data.flows[m][h]);
    return values.includes(null) ? null : values.reduce((a, b) => a + b, 0);
  });
  const peak = Math.max(1, ...intake);
  let line = "";
  let pen = "M";
  intake.forEach((value, h) => {
    if (value == null) return void (pen = "M");
    line += `${pen}${x(h).toFixed(1)},${(28 - (value / peak) * 24).toFixed(1)}`;
    pen = "L";
  });
  const bands = data.events
    .map((e) => `<rect x="${x(e.start)}" y="32" width="${Math.max(4, x(e.end) - x(e.start))}" height="8" rx="2" fill="${data.kinds[e.kind].color}"/>`)
    .join("");
  const ticks = [];
  const step = Math.max(1, Math.ceil(data.hours / 24 / Math.max(2, Math.floor(width / 90))));
  for (let day = 0; day * 24 < data.hours; day += step) {
    const text = new Date(data.start_ms + day * 86400e3).toLocaleDateString("tr-TR", { timeZone: data.timezone, day: "numeric", month: "short" });
    ticks.push(`<text x="${x(day * 24)}" y="53">${text}</text>`);
  }
  $("timeline").innerHTML =
    `<path d="${line}" fill="none" stroke="#8fb9e8" stroke-width="1.25"/>` +
    `<rect x="0" y="32" width="${width}" height="8" rx="2" fill="#e4ebef"/>${bands}${ticks.join("")}` +
    `<line id="cursor" y1="0" y2="42" stroke="#14303f" stroke-width="2"/>`;
  moveCursor();
}

function moveCursor() {
  const x = (hour / Math.max(1, data.hours - 1)) * $("track").clientWidth;
  $("cursor")?.setAttribute("transform", `translate(${x},0)`);
}

function setPlaying(value) {
  playing = value;
  $("play").textContent = playing ? "❚❚" : "▶";
  $("play").setAttribute("aria-label", playing ? "Duraklat" : "Oynat");
}

// ---------- animation ----------
const projected = new THREE.Vector3();
let previous = performance.now();
let played = 0;

function frame(timestamp) {
  requestAnimationFrame(frame);
  const step = Math.min(0.1, (timestamp - previous) / 1000);
  previous = timestamp;
  if (!data) return;
  if (playing) {
    played += step * HOURS_PER_SECOND * SPEEDS[speed];
    if (played >= 1) {
      const target = hour + Math.floor(played);
      played %= 1;
      seek(target);
      if (target >= data.hours - 1) setPlaying(false);
    }
  }
  if (!plant) return;
  const time = CALM ? 0.4 : timestamp / 1000;
  controls.update();
  for (const node of plant.nodes.values()) {
    node.unit.animate(time, Math.min(1, (data.flows[node.meter][hour] ?? 0) / node.peak));
    node.ring.material.opacity = node.alarm && !CALM ? 0.65 + 0.35 * Math.sin(time * 5) : 0.95;
    node.spill(node.leaking, time);
  }
  for (const zone of plant.zones) {
    for (const pipe of zone.pipes) if (!CALM) pipe.map.offset.y -= step * 0.045 * (pipe.flow() ?? 0);
    zone.spill(zone.leaking, time);
  }
  renderer.render(scene, camera, plant);
  const width = $("stage").clientWidth;
  for (const node of plant.nodes.values()) {
    projected.copy(node.tag).project(camera);
    const x = ((projected.x + 1) / 2) * width;
    const y = ((1 - projected.y) / 2) * STAGE_HEIGHT;
    node.label.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) translate(-50%, 0)`;
    node.label.style.zIndex = Math.round((1 - projected.z) * 1e5);
  }
}

// ---------- input ----------
const raycaster = new THREE.Raycaster();
function meterAt(event) {
  if (!plant) return null;
  const area = $("scene").getBoundingClientRect();
  raycaster.setFromCamera(
    new THREE.Vector2(((event.clientX - area.left) / area.width) * 2 - 1, 1 - ((event.clientY - area.top) / area.height) * 2),
    camera,
  );
  let hit = raycaster.intersectObjects([...plant.nodes.values()].map((n) => n.unit.group), true)[0]?.object;
  while (hit && !hit.userData.meter) hit = hit.parent;
  return hit?.userData.meter ?? null;
}
let pressed = null;
$("scene").addEventListener("pointerdown", (event) => (pressed = [event.clientX, event.clientY]));
$("scene").addEventListener("pointermove", (event) => $("scene").classList.toggle("pointing", Boolean(meterAt(event))));
$("scene").addEventListener("click", (event) => {
  const dragged = pressed && Math.hypot(event.clientX - pressed[0], event.clientY - pressed[1]) > 5;
  const meter = dragged ? null : meterAt(event);
  if (meter) choose(meter);
});
$("zoom-in").onclick = () => zoom(0.8);
$("zoom-out").onclick = () => zoom(1.25);
$("reset").onclick = () => resetView();
$("seek").addEventListener("input", (event) => { setPlaying(false); seek(Number(event.target.value)); });
$("play").onclick = () => {
  if (!playing && hour >= data.hours - 1) seek(0);
  setPlaying(!playing);
};
$("speed").onclick = () => {
  speed = (speed + 1) % SPEEDS.length;
  $("speed").textContent = `${SPEEDS[speed]}×`;
};
$("next").onclick = () => {
  if (!data.events.length) return;
  setPlaying(false);
  seek((data.events.find((e) => e.start > hour) ?? data.events[0]).start);
};

// ---------- Streamlit ----------
window.addEventListener("message", (message) => {
  if (message.data?.type !== "streamlit:render") return;
  const { selected, ...payload } = message.data.args.plant;
  const key = JSON.stringify(payload);
  data = { ...payload, selected };
  if (key !== dataKey) {
    dataKey = key;
    hour = data.hours - 1; // the twin opens at the latest reading
    setPlaying(false);
    $("stage").style.height = `${STAGE_HEIGHT}px`;
    $("seek").max = data.hours - 1;
    $("next").disabled = !data.events.length;
    $("legend").innerHTML =
      `<span><i style="--kind:#8fb9e8"></i>Toplam çekim</span>` +
      Object.values(data.kinds).map((k) => `<span><i style="--kind:${k.color}"></i>${k.icon} ${k.label}</span>`).join("");
    disposePlant();
    plant = buildPlant();
    resize();
  }
  showHour();
  send("streamlit:setFrameHeight", { height: FRAME_HEIGHT });
});
new ResizeObserver(resize).observe($("stage"));
requestAnimationFrame(frame);
send("streamlit:componentReady", { apiVersion: 1 });
