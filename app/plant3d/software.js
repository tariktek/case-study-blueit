// Draws the three.js scene on a 2D canvas for browsers without WebGL.
// three.js does the camera, geometry and animation; here units are rasterized with a depth buffer
// and combined back to front with the pipes.
// Units and shadows are cached as bitmaps and redrawn only when the camera moves.
import * as THREE from "./vendor/three.bundle.min.js";

const SUN = new THREE.Vector3(-18, 34, 16).normalize();
const FRAME_MS = 1000 / 30;
const SUPERSAMPLE = 2; // smooth edges while the camera is still, 1 while it moves
const PIECE = 3; // pipes are split so that they sort correctly against units
const BAND = 2; // world distance between the light bands that show the flow

const css = (color, light, alpha = 1) => {
  const channel = (value) => Math.round(255 * Math.min(1, value * light));
  return `rgba(${channel(color.r)},${channel(color.g)},${channel(color.b)},${alpha})`;
};

export class SoftwareRenderer {
  constructor(canvas) {
    this.canvas = canvas;
    this.context = canvas.getContext("2d");
    this.ratio = Math.min(window.devicePixelRatio, 1.5);
    this.seenFrom = "";
    this.lastFrame = 0;
    this.shadows = document.createElement("canvas");
    this.srgb = new Map();
  }

  setSize(width, height) {
    this.width = width;
    this.height = height;
    for (const canvas of [this.canvas, this.shadows]) {
      canvas.width = Math.round(width * this.ratio);
      canvas.height = Math.round(height * this.ratio);
    }
    this.seenFrom = "";
  }

  /** Display color of a material; three.js stores colors in linear space. */
  color(material) {
    const hex = material.color.getHex();
    if (!this.srgb.has(hex)) this.srgb.set(hex, { r: (hex >> 16) / 255, g: ((hex >> 8) & 255) / 255, b: (hex & 255) / 255 });
    return this.srgb.get(hex);
  }

  project(x, y, z) {
    const e = this.matrix.elements;
    const w = e[3] * x + e[7] * y + e[11] * z + e[15];
    return [
      ((e[0] * x + e[4] * y + e[8] * z + e[12]) / w + 1) * 0.5 * this.width,
      (1 - (e[1] * x + e[5] * y + e[9] * z + e[13]) / w) * 0.5 * this.height,
      w, // distance along the view direction
    ];
  }

  /** World-space triangles of a unit with the light at each corner, for the front and the back side. */
  faces(group) {
    const faces = [];
    const points = [new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3()];
    const ab = new THREE.Vector3();
    const ac = new THREE.Vector3();
    const smooth = new THREE.Vector3();
    const toWorld = new THREE.Matrix3();
    const light = (n, side) => 0.62 + 0.14 * (0.5 + 0.5 * side * n.y) + 0.3 * Math.max(0, side * n.dot(SUN));
    group.updateWorldMatrix(true, true);
    group.traverse((mesh) => {
      if (!mesh.isMesh) return;
      const { index, attributes } = mesh.geometry;
      const count = index ? index.count : attributes.position.count;
      toWorld.getNormalMatrix(mesh.matrixWorld);
      for (let i = 0; i < count; i += 3) {
        const ids = [0, 1, 2].map((k) => (index ? index.getX(i + k) : i + k));
        points.forEach((p, k) => p.fromBufferAttribute(attributes.position, ids[k]).applyMatrix4(mesh.matrixWorld));
        const normal = ab.subVectors(points[1], points[0]).cross(ac.subVectors(points[2], points[0])).clone();
        if (normal.lengthSq() < 1e-10) continue;
        const front = [];
        const back = [];
        for (const id of ids) {
          smooth.fromBufferAttribute(attributes.normal, id).applyMatrix3(toWorld).normalize();
          front.push(light(smooth, 1));
          back.push(light(smooth, -1));
        }
        faces.push({ at: points.flatMap((p) => [p.x, p.y, p.z]), normal: normal.normalize(), material: mesh.material, front, back });
      }
    });
    return faces;
  }

  /** Rasterize a unit into its own bitmap with a depth buffer. */
  drawUnit(node, supersample) {
    if (!node.faces || node.unit.group.userData.moving) node.faces = this.faces(node.unit.group);
    const visible = [];
    let [left, top, right, bottom] = [Infinity, Infinity, -Infinity, -Infinity];
    for (const { at, normal, material, front, back } of node.faces) {
      const facing =
        normal.x * (this.eye.x - at[0]) + normal.y * (this.eye.y - at[1]) + normal.z * (this.eye.z - at[2]);
      if (facing <= 0 && material.side !== THREE.DoubleSide) continue;
      const corners = [0, 3, 6].map((i) => this.project(at[i], at[i + 1], at[i + 2]));
      for (const [x, y] of corners) {
        left = Math.min(left, x);
        right = Math.max(right, x);
        top = Math.min(top, y);
        bottom = Math.max(bottom, y);
      }
      visible.push({ corners, light: facing > 0 ? front : back, color: this.color(material) });
    }
    const zoom = this.ratio * supersample;
    const width = Math.max(1, Math.ceil((right - left) * zoom) + 2);
    const height = Math.max(1, Math.ceil((bottom - top) * zoom) + 2);
    node.bitmap ??= document.createElement("canvas");
    node.bitmap.width = width;
    node.bitmap.height = height;
    node.box = [left - 1 / zoom, top - 1 / zoom, width / zoom, height / zoom];
    const ctx = node.bitmap.getContext("2d");
    const image = ctx.createImageData(width, height);
    const pixels = image.data;
    const nearest = new Float32Array(width * height); // 1 / distance, which is linear on screen

    for (const { corners, light, color } of visible) {
      const [[ax, ay, az], [bx, by, bz], [cx, cy, cz]] = corners.map(([x, y, w]) => [(x - left) * zoom + 1, (y - top) * zoom + 1, 1 / w]);
      const area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax);
      if (Math.abs(area) < 1e-6) continue;
      const x0 = Math.max(0, Math.floor(Math.min(ax, bx, cx)));
      const x1 = Math.min(width - 1, Math.ceil(Math.max(ax, bx, cx)));
      const y0 = Math.max(0, Math.floor(Math.min(ay, by, cy)));
      const y1 = Math.min(height - 1, Math.ceil(Math.max(ay, by, cy)));
      for (let y = y0; y <= y1; y++) {
        for (let x = x0; x <= x1; x++) {
          const px = x + 0.5;
          const py = y + 0.5;
          const v = ((px - ax) * (cy - ay) - (py - ay) * (cx - ax)) / area;
          const w = ((bx - ax) * (py - ay) - (by - ay) * (px - ax)) / area;
          const u = 1 - v - w;
          if (u < 0 || v < 0 || w < 0) continue;
          const near = u * az + v * bz + w * cz;
          const at = y * width + x;
          if (near <= nearest[at]) continue;
          nearest[at] = near;
          const shade = 255 * (u * light[0] + v * light[1] + w * light[2]);
          pixels[4 * at] = color.r * shade; // the array clamps to 0-255
          pixels[4 * at + 1] = color.g * shade;
          pixels[4 * at + 2] = color.b * shade;
          pixels[4 * at + 3] = 255;
        }
      }
    }
    ctx.putImageData(image, 0, 0);
  }

  drawShadows(nodes, pipes) {
    const ctx = this.shadows.getContext("2d");
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, this.shadows.width, this.shadows.height);
    ctx.setTransform(this.ratio, 0, 0, this.ratio, 0, 0);
    ctx.fillStyle = ctx.strokeStyle = "#23475c";
    const onGround = (x, y, z) => this.project(x - (SUN.x / SUN.y) * y, 0, z - (SUN.z / SUN.y) * y);
    for (const { faces } of nodes) {
      ctx.beginPath();
      for (const { at, normal } of faces) {
        if (normal.dot(SUN) <= 0) continue;
        const corners = [0, 3, 6].map((i) => onGround(at[i], at[i + 1], at[i + 2]));
        // One winding for all triangles, so overlaps add up instead of cutting holes.
        const [a, b, c] = corners;
        if ((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]) < 0) corners.reverse();
        corners.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
        ctx.closePath();
      }
      ctx.fill();
    }
    for (const { from, to, radius } of pipes) {
      const a = onGround(from.x, from.y, from.z);
      const b = onGround(to.x, to.y, to.z);
      ctx.lineWidth = 2 * radius * this.scale(b[2]);
      ctx.beginPath();
      ctx.moveTo(a[0], a[1]);
      ctx.lineTo(b[0], b[1]);
      ctx.stroke();
    }
  }

  /** Pixels per world unit at a view distance. */
  scale(distance) {
    return (this.height * this.focal) / (2 * distance);
  }

  line(a, b, width, style) {
    const ctx = this.context;
    ctx.strokeStyle = style;
    ctx.lineWidth = width;
    ctx.beginPath();
    ctx.moveTo(a[0], a[1]);
    ctx.lineTo(b[0], b[1]);
    ctx.stroke();
  }

  drawPipePiece(pipe, start, end, length) {
    const at = (s) => {
      const t = s / length;
      return this.project(
        pipe.from.x + (pipe.to.x - pipe.from.x) * t,
        pipe.from.y + (pipe.to.y - pipe.from.y) * t,
        pipe.from.z + (pipe.to.z - pipe.from.z) * t,
      );
    };
    const color = this.color(pipe.material);
    const a = at(start);
    const b = at(Math.min(length, end + 0.05));
    const width = 2 * pipe.radius * this.scale((a[2] + b[2]) / 2);
    this.line(a, b, width, css(color, 0.62));
    this.line(a, b, width * 0.74, css(color, 0.86));
    const phase = (((-pipe.map.offset.y * BAND) % BAND) + BAND) % BAND;
    for (let s = phase + BAND * Math.floor((start - phase) / BAND) - BAND; s < end; s += BAND) {
      const [from, to] = [Math.max(start, s), Math.min(end, s + BAND * 0.45)];
      if (to > from) this.line(at(from), at(to), width * 0.74, css(color, 1.22, 0.8));
    }
    this.line([a[0], a[1] - width * 0.2], [b[0], b[1] - width * 0.2], width * 0.13, "rgba(255,255,255,0.45)");
  }

  drawJoint(point, radius) {
    const [x, y, w] = this.project(point.x, point.y, point.z);
    const r = radius * 1.25 * this.scale(w);
    const ctx = this.context;
    const shade = ctx.createRadialGradient(x - r * 0.35, y - r * 0.45, r * 0.1, x, y, r);
    shade.addColorStop(0, "#e9eff3");
    shade.addColorStop(1, "#93a6b4");
    ctx.fillStyle = shade;
    ctx.beginPath();
    ctx.arc(x, y, r, 0, 2 * Math.PI);
    ctx.fill();
  }

  drawRing(node) {
    const ctx = this.context;
    const radius = node.ring.geometry.parameters.outerRadius - 0.14;
    ctx.beginPath();
    for (let i = 0; i <= 48; i++) {
      const angle = (i / 48) * 2 * Math.PI;
      const [x, y] = this.project(node.at.x + Math.cos(angle) * radius, 0, node.at.z + Math.sin(angle) * radius);
      if (i) ctx.lineTo(x, y);
      else ctx.moveTo(x, y);
    }
    ctx.lineWidth = 0.28 * this.scale(this.project(node.at.x, 0, node.at.z)[2]);
    ctx.strokeStyle = css(this.color(node.ring.material), 1, node.ring.material.opacity);
    ctx.stroke();
  }

  drawSteam(node) {
    const ctx = this.context;
    const position = new THREE.Vector3();
    node.unit.group.traverse((sprite) => {
      if (!sprite.isSprite || sprite.material.opacity < 0.01) return;
      sprite.getWorldPosition(position);
      const [x, y, w] = this.project(position.x, position.y, position.z);
      const size = sprite.scale.x * this.scale(w);
      const puff = ctx.createRadialGradient(x, y, 0, x, y, size / 2);
      puff.addColorStop(0, `rgba(159,180,195,${sprite.material.opacity})`);
      puff.addColorStop(1, "rgba(159,180,195,0)");
      ctx.fillStyle = puff;
      ctx.fillRect(x - size / 2, y - size / 2, size, size);
    });
  }

  drawDrops(mesh) {
    const ctx = this.context;
    const positions = mesh.instanceMatrix.array;
    ctx.fillStyle = css(this.color(mesh.material), 0.95);
    ctx.beginPath();
    for (let i = 0; i < mesh.count; i++) {
      const [x, y, w] = this.project(positions[16 * i + 12], positions[16 * i + 13], positions[16 * i + 14]);
      const r = 0.17 * this.scale(w);
      ctx.moveTo(x + r, y);
      ctx.ellipse(x, y, r, r * 1.3, 0, 0, 2 * Math.PI);
    }
    ctx.fill();
  }

  render(scene, camera, plant) {
    const now = performance.now();
    if (now - this.lastFrame < FRAME_MS - 4) return;
    this.lastFrame = now;
    camera.updateMatrixWorld();
    scene.updateMatrixWorld();
    this.matrix = new THREE.Matrix4().multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse);
    this.focal = camera.projectionMatrix.elements[5];
    this.eye = camera.position;

    const nodes = [...plant.nodes.values()];
    const pipes = plant.zones.flatMap((zone) => zone.pipes);
    const view = this.matrix.elements.map((v) => v.toFixed(4)).join();
    const moved = view !== this.seenFrom || nodes.some((node) => !node.bitmap);
    this.seenFrom = view;
    const sharpen = !moved && this.coarse;
    for (const node of nodes) {
      if (moved || sharpen || node.unit.group.userData.moving) this.drawUnit(node, moved ? 1 : SUPERSAMPLE);
    }
    this.coarse = moved;
    if (moved) this.drawShadows(nodes, pipes);

    const ctx = this.context;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
    ctx.globalAlpha = 0.17;
    ctx.drawImage(this.shadows, 0, 0);
    ctx.globalAlpha = 1;
    ctx.setTransform(this.ratio, 0, 0, this.ratio, 0, 0);
    for (const node of nodes) this.drawRing(node);

    const depth = (x, y, z) => this.project(x, y, z)[2];
    const items = nodes.map((node) => ({
      depth: depth(node.at.x, 1, node.at.z),
      draw: () => {
        ctx.drawImage(node.bitmap, ...node.box);
        this.drawSteam(node);
      },
    }));
    for (const pipe of pipes) {
      const length = pipe.from.distanceTo(pipe.to);
      const pieces = Math.max(1, Math.round(length / PIECE));
      for (let i = 0; i < pieces; i++) {
        const [start, end] = [(i * length) / pieces, ((i + 1) * length) / pieces];
        const middle = pipe.from.clone().lerp(pipe.to, (start + end) / 2 / length);
        items.push({ depth: depth(middle.x, middle.y, middle.z), draw: () => this.drawPipePiece(pipe, start, end, length) });
      }
      for (const end of [pipe.from, pipe.to]) {
        items.push({ depth: depth(end.x, end.y, end.z) - 0.6, draw: () => this.drawJoint(end, pipe.radius) });
      }
    }
    items.sort((a, b) => b.depth - a.depth).forEach((item) => item.draw());
    plant.root.traverse((mesh) => {
      if (mesh.isInstancedMesh && mesh.visible) this.drawDrops(mesh);
    });
  }
}
