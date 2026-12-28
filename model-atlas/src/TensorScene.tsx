import { useEffect, useRef } from "react";
import {
  AmbientLight, BoxGeometry, BufferGeometry, CanvasTexture, Color, DirectionalLight, Group,
  LineBasicMaterial, LineSegments, Mesh, MeshBasicMaterial, MeshStandardMaterial, NearestFilter,
  PerspectiveCamera, PlaneGeometry, Raycaster, Scene, SRGBColorSpace, Vector2, Vector3, WebGLRenderer,
} from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { PMREMGenerator } from "three";
import type { Tensor } from "./safetensors.ts";
import type { Tile } from "./weights.ts";

type View = { selected?: Tensor; open: boolean; tile?: Tile; row?: number; column?: number };
const deckWidth = 12;

function mount(host: HTMLDivElement, ranges: Tensor[], total: number,
  pick: (name: string, row?: number, column?: number) => void, fail: () => void) {
  const renderer = new WebGLRenderer({ alpha: true, antialias: true });
  const canvas = renderer.domElement;
  canvas.setAttribute("aria-label", "Interactive 3D tensor assembly");
  host.append(canvas);
  const scene = new Scene();
  const camera = new PerspectiveCamera(35, 1, .1, 80);
  const room = new RoomEnvironment();
  const generator = new PMREMGenerator(renderer);
  const environment = generator.fromScene(room, .04);
  room.dispose();
  generator.dispose();
  scene.environment = environment.texture;
  scene.environmentIntensity = .75;
  scene.add(new AmbientLight(0xffffff, .45));
  for (const [x, y, z, intensity] of [[-5, 6, 4, 3], [4, 4, -7, 4]]) {
    const light = new DirectionalLight(0xffffff, intensity);
    light.position.set(x, y, z);
    scene.add(light);
  }

  const metal = new MeshStandardMaterial({ color: 0x535960, roughness: .34, metalness: .77 });
  const selectedMaterial = new MeshStandardMaterial({ color: 0xb9c2c8, roughness: .28, metalness: .57 });
  const baseMaterial = new MeshStandardMaterial({ color: 0x181b1e, roughness: .62, metalness: .46 });
  const edgeMaterial = new LineBasicMaterial({ color: 0x8e979d, transparent: true, opacity: .6 });
  const geometry = new BoxGeometry(1, 1, 1);
  const plane = new PlaneGeometry(1, 1);
  const textureCanvas = document.createElement("canvas");
  const ctx = textureCanvas.getContext("2d")!;
  const texture = new CanvasTexture(textureCanvas);
  texture.colorSpace = SRGBColorSpace;
  texture.magFilter = NearestFilter;
  const faceMaterial = new MeshBasicMaterial({ map: texture });
  const floor = new Mesh(geometry, baseMaterial);
  floor.scale.set(12.6, .22, 3.55);
  floor.position.y = -.25;
  const deck = new Group();
  deck.add(floor);
  scene.add(deck);

  const marks: Vector3[] = [];
  function line(x: number, z: number, endX: number, endZ: number) {
    marks.push(new Vector3(x, -.125, z), new Vector3(endX, -.125, endZ));
  }
  for (const z of [-1.52, 1.52]) {
    line(-6, z, 6, z);
    for (let i = 0; i <= 60; i++) {
      const x = -6 + i / 5;
      line(x, z, x, z + Math.sign(z) * (i % 5 === 0 ? .18 : .08));
    }
  }
  for (const tensor of ranges) {
    const min = -6 + tensor.start / total * deckWidth;
    const max = -6 + tensor.end / total * deckWidth;
    line(min, -1.32, max, -1.32);
    line(min, 1.32, max, 1.32);
    line(min, -1.32, min, 1.32);
    line(max, -1.32, max, 1.32);
  }
  const lines = new BufferGeometry().setFromPoints(marks);
  deck.add(new LineSegments(lines, edgeMaterial));
  const slabs = ranges.map(tensor => {
    const group = new Group();
    const body = new Mesh(geometry, metal);
    const face = new Mesh(plane, faceMaterial);
    face.visible = false;
    group.add(body, face);
    scene.add(group);
    return { tensor, group, body, face };
  });
  const ray = new Raycaster();
  const pointer = new Vector2();
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  let previous = 0;
  let progress = 0;
  let frame = 0;
  let view: View = { open: false };
  let initial = true;

  function redrawTile() {
    const { tile, row, column } = view;
    if (!tile) return;
    const unit = 28;
    textureCanvas.width = tile.columns * unit;
    textureCanvas.height = tile.rows * unit;
    const max = Math.max(1e-12, ...tile.values.map(cell =>
      Number.isFinite(cell.value) ? Math.abs(cell.value) : 0));
    const base = new Color("#202529");
    const positive = new Color("#e1e9ed");
    const negative = new Color("#eeac78");
    const color = new Color();
    tile.values.forEach(({ value }, i) => {
      const r = Math.floor(i / tile.columns);
      const c = i % tile.columns;
      const x = c * unit;
      const y = r * unit;
      ctx.fillStyle = Number.isFinite(value)
        ? color.copy(base).lerp(value < 0 ? negative : positive, Math.abs(value) / max).getStyle()
        : "#9b719a";
      ctx.fillRect(x, y, unit, unit);
      ctx.strokeStyle = "#14181c";
      ctx.lineWidth = 1.5;
      ctx.strokeRect(x, y, unit, unit);
      if (value < 0) {
        ctx.beginPath();
        ctx.moveTo(x + 2, y + unit - 2);
        ctx.lineTo(x + unit - 2, y + 2);
        ctx.stroke();
      }
      if (r + tile.row === row && c + tile.column === column) {
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 3;
        ctx.strokeRect(x + 2, y + 2, unit - 4, unit - 4);
      }
    });
    texture.needsUpdate = true;
  }

  function draw(now: number) {
    frame = 0;
    const target = view.open ? 1 : 0;
    if (reduced.matches || initial) progress = target;
    else progress += (target - progress) * (1 - Math.exp(-Math.min(now - previous, 40) / 115));
    previous = now;
    initial = false;
    if (Math.abs(target - progress) < .001) progress = target;
    const p = progress;
    deck.position.y = -2.35 * p;
    const aspect = camera.aspect;
    const fit = Math.max(1, 1.4 / aspect);
    camera.position.set((4.3 * (1 - p) + .15 * p) * fit,
      (7.5 * (1 - p) + 2.45 * p) * fit, (13.5 * (1 - p) + 13.3 * p) * fit);
    camera.lookAt(0, p * .55, 0);
    for (const { tensor, group, body, face } of slabs) {
      const active = tensor === view.selected;
      const span = (tensor.end - tensor.start) / total * deckWidth;
      const x = -6 + (tensor.start + tensor.end) / (2 * total) * deckWidth;
      const t = active ? p : 0;
      const shape = view.tile ? [view.tile.rows, view.tile.columns] : tensor.shape;
      const ratio = shape[1] / shape[0] || 1;
      const panelHeight = Math.min(5.35, 9.4 / ratio);
      const width = Math.max(.02, span - .045) * (1 - t) + panelHeight * ratio * t;
      const height = 2.55 * (1 - t) + panelHeight * t;
      group.position.set(x * (1 - t), active ? .29 + t * .63 : .08 - p * 2.35, active ? .15 + t * 1.31 : -p * 1.4);
      group.rotation.x = -Math.PI / 2 * (1 - t);
      body.scale.set(width, height, active ? .26 : .19);
      body.material = active ? selectedMaterial : metal;
      face.visible = active && !!view.tile && p > .12;
      face.scale.set(width * .985, height * .985, 1);
      face.position.z = .135;
    }
    renderer.render(scene, camera);
    if (p !== target) invalidate();
  }
  function invalidate() {
    if (!frame) frame = requestAnimationFrame(draw);
  }
  function resize() {
    const { width, height } = host.getBoundingClientRect();
    if (!width || !height) return;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.7, Math.sqrt(1100000 / (width * height))));
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    invalidate();
  }
  function click(event: MouseEvent) {
    const rect = canvas.getBoundingClientRect();
    pointer.set((event.clientX - rect.left) / rect.width * 2 - 1, 1 - (event.clientY - rect.top) / rect.height * 2);
    ray.setFromCamera(pointer, camera);
    if (view.open && view.tile) {
      const slab = slabs.find(item => item.tensor === view.selected);
      const uv = slab && ray.intersectObject(slab.face)[0]?.uv;
      if (uv && slab) {
        const { tile } = view;
        pick(slab.tensor.name, tile.row + Math.min(tile.rows - 1, Math.floor((1 - uv.y) * tile.rows)),
          tile.column + Math.min(tile.columns - 1, Math.floor(uv.x * tile.columns)));
      }
    } else {
      const hit = ray.intersectObjects(slabs.map(item => item.body))[0];
      const slab = slabs.find(item => item.body === hit?.object);
      if (slab) pick(slab.tensor.name);
    }
  }
  const observer = new ResizeObserver(resize);
  const contextLost = (event: Event) => { event.preventDefault(); fail(); };
  observer.observe(host);
  canvas.addEventListener("click", click);
  canvas.addEventListener("webglcontextlost", contextLost);
  reduced.addEventListener("change", invalidate);
  resize();

  return {
    update(next: View) {
      const changed = view.tile !== next.tile || view.row !== next.row || view.column !== next.column;
      view = next;
      if (changed) redrawTile();
      invalidate();
    },
    dispose() {
      cancelAnimationFrame(frame);
      observer.disconnect();
      reduced.removeEventListener("change", invalidate);
      canvas.removeEventListener("click", click);
      canvas.removeEventListener("webglcontextlost", contextLost);
      [geometry, plane, lines, metal, selectedMaterial, baseMaterial, faceMaterial, edgeMaterial, texture, environment]
        .forEach(resource => resource.dispose());
      renderer.dispose();
      canvas.remove();
    },
  };
}

export default function TensorScene({ ranges, total, view, pick, fail }: {
  ranges: Tensor[];
  total: number;
  view: View;
  pick: (name: string, row?: number, column?: number) => void;
  fail: () => void;
}) {
  const host = useRef<HTMLDivElement>(null);
  const controller = useRef<ReturnType<typeof mount> | undefined>(undefined);
  const action = useRef(pick);
  useEffect(() => { action.current = pick; }, [pick]);
  useEffect(() => {
    try {
      controller.current = mount(host.current!, ranges, total, (...args) => action.current(...args), fail);
    } catch {
      fail();
    }
    return () => { controller.current?.dispose(); controller.current = undefined; };
  }, [ranges, total, fail]);
  useEffect(() => { controller.current?.update(view); }, [view, ranges, total, fail]);
  return <div ref={host} className="atlas-render absolute inset-0 [&_canvas]:block [&_canvas]:size-full [&_canvas]:cursor-crosshair" />;
}
