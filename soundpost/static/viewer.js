// The 3-D view. Everything is drawn in the print frame: Z up, bed at Z = 0,
// the figure's front toward -Y. The mesh arrives in file coordinates and is
// placed with the matrix from the analysis, so turning or scaling the model
// never needs a new download.
import * as THREE from './vendor/three.module.min.js';
import { OrbitControls } from './vendor/OrbitControls.js';

const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

export class Viewer {
  constructor(canvas) {
    this.canvas = canvas;
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, preserveDrawingBuffer: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.localClippingEnabled = true;
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(32, 1, 0.5, 5000);
    this.camera.up.set(0, 0, 1);
    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.enableDamping = false;
    this.controls.addEventListener('change', () => this.draw());

    this.scene.add(new THREE.HemisphereLight(0xffffff, 0x8a949a, 1.15));
    const key = new THREE.DirectionalLight(0xffffff, 1.5);
    key.position.set(-60, -120, 160);
    this.scene.add(key);
    const fill = new THREE.DirectionalLight(0xffffff, 0.55);
    fill.position.set(90, 60, 40);
    this.scene.add(fill);

    this.figure = new THREE.Group();   // file frame -> print frame
    this.figure.matrixAutoUpdate = false;
    this.overlay = new THREE.Group();  // pockets, markers: already in the print frame
    this.bed = new THREE.Group();
    this.scene.add(this.figure, this.overlay, this.bed);

    this.look = 'xray';
    this.cutAxis = 'y';
    this.cutT = 0.5;
    this.plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
    this.size = new THREE.Vector3(40, 40, 70);
    this.center = new THREE.Vector3(0, 0, 35);
    this.box = new THREE.Box3(new THREE.Vector3(-20, -20, 0), new THREE.Vector3(20, 20, 70));

    new ResizeObserver(() => this.resize()).observe(canvas.parentElement);
    matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => { this.restyle(); this.draw(); });
    this.resize();
  }

  colours() {
    return {
      body: new THREE.Color(css('--ink-2') || '#51616b').lerp(new THREE.Color('#ffffff'), 0.55),
      brass: new THREE.Color(css('--brass') || '#b9791f'),
      verdigris: new THREE.Color(css('--verdigris') || '#1c8580'),
      bad: new THREE.Color(css('--bad') || '#b5352a'),
      line: new THREE.Color(css('--ink-3') || '#85939b'),
      inside: new THREE.Color(css('--ink') || '#1f2d36').lerp(new THREE.Color('#ffffff'), 0.12),
    };
  }

  resize() {
    const el = this.canvas.parentElement;
    const w = Math.max(el.clientWidth, 2), h = Math.max(el.clientHeight, 2);
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.draw();
  }

  draw() { this.renderer.render(this.scene, this.camera); }

  clear(group) {
    for (const o of [...group.children]) {
      group.remove(o);
      o.traverse?.((c) => { c.geometry?.dispose(); c.material?.map?.dispose?.(); c.material?.dispose?.(); });
    }
  }

  // ---- data in ----------------------------------------------------------
  setMesh(buffer) {
    this.clear(this.figure);
    const dv = new DataView(buffer);
    const magic = String.fromCharCode(dv.getUint8(0), dv.getUint8(1), dv.getUint8(2), dv.getUint8(3));
    if (magic !== 'SPV1') return;
    const nv = dv.getUint32(4, true), nt = dv.getUint32(8, true), ns = dv.getUint32(12, true);
    let off = 16;
    const pos = new Float32Array(buffer, off, nv * 3); off += nv * 12;
    const idx = new Uint32Array(buffer, off, nt * 3); off += nt * 12;
    const seg = new Float32Array(buffer, off, ns * 6);
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    g.setIndex(new THREE.BufferAttribute(idx, 1));
    const c = this.colours();
    this.matBody = new THREE.MeshPhongMaterial({ color: c.body, flatShading: true, shininess: 12, specular: 0x222222 });
    this.matInside = new THREE.MeshBasicMaterial({ color: c.inside, side: THREE.BackSide });
    this.body = new THREE.Mesh(g, this.matBody);
    this.inside = new THREE.Mesh(g, this.matInside);
    this.inside.visible = false;
    this.figure.add(this.body, this.inside);
    if (ns) {
      const lg = new THREE.BufferGeometry();
      lg.setAttribute('position', new THREE.BufferAttribute(seg, 3));
      const lines = new THREE.LineSegments(lg, new THREE.LineBasicMaterial({ color: c.bad, depthTest: false }));
      lines.renderOrder = 5;
      this.figure.add(lines);
    }
    g.computeBoundingBox();
    this.fileBox = g.boundingBox.clone();
    this.applyLook();
  }

  setResult(result, isThin = () => false) {
    const m = result.matrix;
    this.figure.matrix.set(...m);
    this.figure.matrixWorldNeedsUpdate = true;
    this.figure.updateMatrixWorld(true);
    if (this.fileBox) {
      this.box = this.fileBox.clone().applyMatrix4(this.figure.matrix);
      this.box.getSize(this.size);
      this.box.getCenter(this.center);
    }
    this.clear(this.overlay);
    this.clear(this.bed);
    const c = this.colours();
    this.pocketMeshes = [];
    for (const p of result.pockets || []) {
      const col = !p.ok ? c.bad : (p.kind === 'magnet' ? c.brass : c.verdigris);
      const geo = new THREE.CylinderGeometry(p.radius, p.radius, p.height, 48);
      geo.rotateX(Math.PI / 2);
      const mat = new THREE.MeshPhongMaterial({ color: col, shininess: 30, transparent: !p.placed, opacity: p.placed ? 1 : 0.55 });
      const mesh = new THREE.Mesh(geo, mat);
      mesh.position.set(p.x, p.y, (p.z0 + p.z1) / 2);
      this.overlay.add(mesh);
      this.pocketMeshes.push(mesh);
      if (p.thin_at && p.thin_surface && isThin(p)) {
        const a = new THREE.Vector3(...p.thin_at), b = new THREE.Vector3(...p.thin_surface);
        const lg = new THREE.BufferGeometry().setFromPoints([a, b]);
        const line = new THREE.Line(lg, new THREE.LineBasicMaterial({ color: c.bad, depthTest: false }));
        const dot = new THREE.Mesh(new THREE.SphereGeometry(0.55, 16, 12), new THREE.MeshBasicMaterial({ color: c.bad, depthTest: false }));
        dot.position.copy(b);
        line.renderOrder = dot.renderOrder = 6;
        this.overlay.add(line, dot);
      }
    }
    this.buildBed(c);
    this.applyLook();
    this.draw();
  }

  buildBed(c) {
    const r = Math.max(this.size.x, this.size.y) * 0.5 + 14;
    const pts = [];
    const step = 10, n = Math.ceil(r / step);
    for (let i = -n; i <= n; i++) {
      pts.push(new THREE.Vector3(i * step, -n * step, 0), new THREE.Vector3(i * step, n * step, 0));
      pts.push(new THREE.Vector3(-n * step, i * step, 0), new THREE.Vector3(n * step, i * step, 0));
    }
    const grid = new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(pts),
      new THREE.LineBasicMaterial({ color: c.line, transparent: true, opacity: 0.35 }));
    this.bed.add(grid);
    // A "front" tab on the bed so it is obvious which way the figure faces.
    const cv = document.createElement('canvas');
    cv.width = 256; cv.height = 64;
    const ctx = cv.getContext('2d');
    ctx.fillStyle = '#' + c.line.getHexString();
    ctx.font = '600 40px -apple-system, "Segoe UI", Helvetica, Arial, sans-serif';
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText('front', 128, 34);
    const tex = new THREE.CanvasTexture(cv);
    const label = new THREE.Mesh(new THREE.PlaneGeometry(20, 5),
      new THREE.MeshBasicMaterial({ map: tex, transparent: true, side: THREE.DoubleSide, depthWrite: false }));
    label.position.set(0, -n * step - 4, 0.02);
    this.bed.add(label);
  }

  restyle() {
    if (!this.body) return;
    const c = this.colours();
    this.matBody.color.copy(c.body);
    this.matInside.color.copy(c.inside);
  }

  // ---- looks ------------------------------------------------------------
  setLook(look) { this.look = look; this.applyLook(); this.draw(); }

  setCut(axis, t) {
    if (axis) this.cutAxis = axis;
    if (t != null) this.cutT = t;
    this.applyLook();
    this.draw();
  }

  applyLook() {
    if (!this.body) return;
    const m = this.matBody;
    const cut = this.look === 'cut';
    if (cut) {
      // Keep the half behind the plane; show the inside faces dark so the
      // cut reads as a solid section with the pockets as holes in it.
      if (this.cutAxis === 'y') {
        const y = this.box.min.y + this.cutT * (this.box.max.y - this.box.min.y);
        this.plane.set(new THREE.Vector3(0, 1, 0), -y);
      } else {
        const x = this.box.min.x + (1 - this.cutT) * (this.box.max.x - this.box.min.x);
        this.plane.set(new THREE.Vector3(-1, 0, 0), x);
      }
    }
    const planes = cut ? [this.plane] : [];
    m.clippingPlanes = planes;
    this.matInside.clippingPlanes = planes;
    this.inside.visible = cut;
    m.transparent = this.look === 'xray';
    m.opacity = this.look === 'xray' ? 0.3 : 1;
    m.depthWrite = this.look !== 'xray';
    m.side = this.look === 'xray' ? THREE.DoubleSide : THREE.FrontSide;
    m.needsUpdate = true;
    this.matInside.needsUpdate = true;
    for (const p of this.pocketMeshes || []) {
      p.material.clippingPlanes = [];
      p.visible = this.look !== 'solid';
      p.renderOrder = this.look === 'xray' ? -1 : 0;
    }
  }

  // ---- camera -----------------------------------------------------------
  view(name, instant = true) {
    const d = Math.max(this.size.x, this.size.y, this.size.z);
    const fov = this.camera.fov * Math.PI / 180;
    const aspect = this.camera.aspect;
    const fit = (w, h) => Math.max(h / 2 / Math.tan(fov / 2), w / 2 / Math.tan(fov / 2) / aspect) * 1.22 + d * 0.5;
    const t = this.center.clone();
    let dir, dist;
    if (name === 'front') { dir = new THREE.Vector3(0, -1, 0.12); dist = fit(this.size.x, this.size.z); }
    else if (name === 'side') { dir = new THREE.Vector3(1, 0, 0.12); dist = fit(this.size.y, this.size.z); }
    else if (name === 'top') { dir = new THREE.Vector3(0, -0.001, 1); dist = fit(this.size.x, this.size.y); }
    else { dir = new THREE.Vector3(-0.62, -1, 0.5); dist = fit(Math.hypot(this.size.x, this.size.y), this.size.z); }
    this.camera.position.copy(t).addScaledVector(dir.normalize(), dist);
    this.camera.near = Math.max(dist / 200, 0.2);
    this.camera.far = dist * 20;
    this.camera.updateProjectionMatrix();
    this.controls.target.copy(t);
    this.controls.update();
    this.draw();
  }

  focus(point) {
    const t = new THREE.Vector3(...point);
    const offset = this.camera.position.clone().sub(this.controls.target);
    const d = Math.max(this.size.z * 0.9, 30);
    offset.setLength(d);
    this.controls.target.copy(t);
    this.camera.position.copy(t).add(offset);
    this.controls.update();
    this.draw();
  }
}
