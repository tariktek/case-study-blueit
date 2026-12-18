// Low-poly models of the plant units. Shapes are illustrative, not to scale.
import * as THREE from "./vendor/three.bundle.min.js";

export const WATER = 0x257de0;

let detail = 1;
/** Scale the number of segments on round shapes; the software renderer uses fewer. */
export const setDetail = (value) => (detail = value);
const seg = (count) => Math.max(6, Math.round(count * detail));

const mat = (color, options = {}) => new THREE.MeshStandardMaterial({ color, roughness: 0.75, metalness: 0.05, ...options });
const SHELL = mat(0xf6f9fb);
const STEEL = mat(0xc9d5de, { roughness: 0.45, metalness: 0.25 });
const DARK = mat(0x3d5a6b);
const CONCRETE = mat(0xdde5ea, { roughness: 0.95 });
const POOL = mat(0x4a9be8, { roughness: 0.15, transparent: true, opacity: 0.9 });

function add(group, geometry, material, x, y, z) {
  const mesh = new THREE.Mesh(geometry, material);
  mesh.position.set(x, y, z);
  mesh.castShadow = mesh.receiveShadow = true;
  group.add(mesh);
  return mesh;
}
const box = (g, m, x, y, z, w, h, d) => add(g, new THREE.BoxGeometry(w, h, d), m, x, y + h / 2, z);
const tank = (g, m, x, y, z, r, h, top = r) => add(g, new THREE.CylinderGeometry(top, r, h, seg(40)), m, x, y + h / 2, z);

function lyingTank(g, m, x, y, z, r, length, axis = "x") {
  const mesh = add(g, new THREE.CapsuleGeometry(r, length - 2 * r, seg(10), seg(32)), m, x, y, z);
  mesh.rotation[axis === "x" ? "z" : "x"] = Math.PI / 2;
  return mesh;
}

let puffTexture;
function steam(group, x, y, z, size) {
  if (!puffTexture) {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 64;
    const ctx = canvas.getContext("2d");
    const fade = ctx.createRadialGradient(32, 32, 0, 32, 32, 32);
    fade.addColorStop(0, "rgba(255,255,255,1)");
    fade.addColorStop(1, "rgba(255,255,255,0)");
    ctx.fillStyle = fade;
    ctx.fillRect(0, 0, 64, 64);
    puffTexture = new THREE.CanvasTexture(canvas);
  }
  const puffs = Array.from({ length: 9 }, (_, i) => {
    const sprite = new THREE.Sprite(
      new THREE.SpriteMaterial({ map: puffTexture, color: 0x9fb4c3, transparent: true, depthWrite: false }),
    );
    group.add(sprite);
    return { sprite, phase: i / 9, sway: Math.sin(i * 5.1) };
  });
  return (time, load) => {
    for (const { sprite, phase, sway } of puffs) {
      const life = (time * 0.22 + phase) % 1;
      sprite.position.set(x + life * (0.9 + 0.4 * sway), y + life * 3.2, z + 0.3 * sway * life);
      sprite.scale.setScalar(size * (0.5 + 1.3 * life));
      sprite.material.opacity = 0.42 * load * Math.sin(Math.PI * Math.min(1, life * 1.05));
    }
  };
}

// Every builder fills a group and may return animate(time, load), load = flow relative to its maximum.
const BUILDERS = {
  MAINS(g) {
    box(g, SHELL, 0, 0, 0, 2.6, 1.9, 2.4);
    box(g, DARK, 0, 1.9, 0, 2.9, 0.18, 2.7);
    box(g, DARK, 0, 0, 1.21, 0.7, 1.2, 0.04);
    const wheel = add(g, new THREE.TorusGeometry(0.42, 0.08, seg(10), seg(32)), mat(WATER), 2, 1.75, 0);
    wheel.rotation.x = Math.PI / 2;
    tank(g, STEEL, 2, 0.9, 0, 0.09, 0.85);
  },
  WELL(g) {
    tank(g, CONCRETE, 0, 0, 0, 1.45, 0.55);
    tank(g, POOL, 0, 0.5, 0, 1.15, 0.08);
    for (const [x, z] of [[-1, -0.6], [-1, 0.6], [1, -0.6], [1, 0.6]]) {
      const leg = tank(g, DARK, x * 0.62, 0.4, z, 0.07, 2.9);
      leg.rotation.z = x * 0.22;
    }
    box(g, DARK, 0, 3.15, 0, 1, 0.16, 1.5);
    tank(g, STEEL, 0, 0.4, 0, 0.1, 2.8);
    tank(g, mat(WATER), 0, 1.9, 0, 0.32, 0.8);
  },
  SOFTENING(g) {
    box(g, CONCRETE, 0, 0, 0, 4.4, 0.25, 3.6);
    for (const z of [-0.95, 0.95]) {
      tank(g, SHELL, -0.8, 0.6, z, 0.8, 2.5);
      for (const y of [0.6, 3.1]) {
        const cap = add(g, new THREE.SphereGeometry(0.8, seg(32), seg(16)), SHELL, -0.8, y, z);
        cap.scale.y = 0.45;
      }
      tank(g, mat(WATER), -0.8, 1.75, z, 0.82, 0.22);
    }
    tank(g, STEEL, 1.25, 0.25, 0, 0.75, 1.7);
    tank(g, DARK, 1.25, 1.95, 0, 0.8, 0.12);
  },
  DYEING(g) {
    for (const z of [-1.35, 0, 1.35]) {
      lyingTank(g, STEEL, 0, 1.25, z, 0.56, 4.2);
      for (const x of [-1.2, 1.2]) box(g, DARK, x, 0, z, 0.25, 0.8, 0.8);
      const port = add(g, new THREE.CylinderGeometry(0.27, 0.27, 0.1, seg(24)), mat([0xb5486b, 0x2f8f83, 0x6d5bb0][Math.round(z + 1)]), 0.3, 1.68, z + 0.3);
      port.rotation.x = 0.7;
    }
  },
  WASHING(g) {
    box(g, CONCRETE, 0, 0, 0, 5.2, 0.3, 2.4);
    for (let i = 0; i < 4; i++) {
      box(g, SHELL, -1.9 + i * 1.27, 0.3, 0, 1.05, 1.15, 2);
      box(g, POOL, -1.9 + i * 1.27, 1.42, 0, 0.8, 0.08, 1.7);
    }
    const rollers = [];
    for (let i = 0; i < 5; i++) {
      const roller = add(g, new THREE.CylinderGeometry(0.2, 0.2, 2, seg(18)), STEEL, -2.5 + i * 1.27, i % 2 ? 1.95 : 2.25, 0);
      roller.rotation.x = Math.PI / 2;
      rollers.push(roller);
    }
    const cloth = mat(0xe8d9c3, { side: THREE.DoubleSide });
    for (let i = 0; i < 4; i++) {
      const strip = add(g, new THREE.BoxGeometry(1.32, 0.04, 1.6), cloth, -1.87 + i * 1.27, 2.3, 0);
      strip.rotation.z = i % 2 ? 0.23 : -0.23;
    }
  },
  COOLING_TOWER(g) {
    const profile = Array.from({ length: 17 }, (_, i) => {
      const h = i / 16;
      return new THREE.Vector2(1.15 + 1.05 * (h - 0.72) ** 2 * 1.9, h * 3.7 + 0.35);
    });
    const shell = add(g, new THREE.LatheGeometry(profile, seg(48)), mat(0xf6f9fb, { side: THREE.DoubleSide }), 0, 0, 0);
    shell.receiveShadow = false; // a thin double-sided shell shadows itself
    tank(g, POOL, 0, 0, 0, 2.15, 0.3);
    tank(g, DARK, 0, 2.9, 0, 1.1, 0.05);
    return steam(g, 0, 4, 0, 1.9);
  },
  BOILER(g) {
    lyingTank(g, SHELL, -0.3, 1.35, 0, 1.05, 4.2);
    for (const x of [-1.4, 0.8]) box(g, DARK, x, 0, 0, 0.3, 0.7, 1.7);
    for (const x of [-1.2, 0.6]) {
      const band = add(g, new THREE.TorusGeometry(1.06, 0.05, seg(8), seg(40)), STEEL, x, 1.35, 0);
      band.rotation.y = Math.PI / 2;
    }
    tank(g, STEEL, 1.9, 0, -0.6, 0.34, 4, 0.28);
    tank(g, mat(0xd9734e), 1.9, 3.3, -0.6, 0.33, 0.3);
    return steam(g, 1.9, 4.1, -0.6, 1.1);
  },
  WWTP(g) {
    g.userData.moving = true;
    const bridges = [];
    for (const z of [-1.6, 1.6]) {
      tank(g, CONCRETE, 0, 0, z, 1.5, 1);
      tank(g, POOL, 0, 0.94, z, 1.3, 0.1);
      tank(g, DARK, 0, 0.9, z, 0.22, 0.55);
      const bridge = box(g, SHELL, 0, 1.3, z, 2.8, 0.12, 0.3);
      bridges.push(bridge);
    }
    return (time) => bridges.forEach((bridge, i) => (bridge.rotation.y = time * (i ? -0.25 : 0.25)));
  },
  DISCHARGE(g) {
    box(g, CONCRETE, 0, 0, -1.2, 4.4, 0.9, 0.35);
    box(g, CONCRETE, 0, 0, 1.2, 4.4, 0.9, 0.35);
    box(g, POOL, 0, 0, 0, 4.4, 0.5, 2.05);
    box(g, SHELL, -1.9, 0, 0, 0.4, 1.9, 2.75);
    box(g, DARK, 0.6, 0.9, 0, 0.5, 0.1, 2.75);
  },
};

/** Model of a unit; an unknown node gets a plain box so a new config still renders. */
export function buildUnit(name) {
  const group = new THREE.Group();
  const builder = BUILDERS[name] ?? ((g) => void box(g, SHELL, 0, 0, 0, 2.6, 2, 2.6));
  const animate = builder(group);
  group.scale.setScalar(1.12);
  return { group, animate: animate ?? (() => {}) };
}
