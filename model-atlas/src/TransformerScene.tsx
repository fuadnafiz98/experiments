import { useEffect, useRef, useState } from "react";
import { AmbientLight, BoxGeometry, BufferGeometry, Color, DirectionalLight, EdgesGeometry, Group, LineBasicMaterial,
  LineSegments, Mesh, MeshStandardMaterial, PerspectiveCamera, Raycaster, Scene, Vector2,
  Vector3, WebGLRenderer } from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { Button } from "@workspace/ui/components/button";

type Part = "attention" | "feed-forward";
type View = { block: number | null; part: Part | null; playing: boolean };
const blockCount = 12;

function mountScene(host: HTMLDivElement, select: (block: number) => void, finish: () => void, fail: () => void) {
  const renderer = new WebGLRenderer({ antialias: true, alpha: true });
  const scene = new Scene();
  const camera = new PerspectiveCamera(35, 1, 0.1, 120);
  camera.position.set(14, 11, 19);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enablePan = false;
  controls.minDistance = 11;
  controls.maxDistance = 45;
  controls.update();
  renderer.domElement.setAttribute("aria-hidden", "true");
  host.append(renderer.domElement);
  const style = getComputedStyle(host);
  // Three.js accepts sRGB CSS colors. Resolve modern CSS colors through the canvas.
  const swatch = document.createElement("canvas").getContext("2d", { colorSpace: "srgb" })!;
  function themeColor(token: string) {
    swatch.clearRect(0, 0, 1, 1);
    swatch.fillStyle = style.getPropertyValue(token).trim();
    swatch.fillRect(0, 0, 1, 1);
    const [r, g, b] = swatch.getImageData(0, 0, 1, 1).data;
    return new Color(`rgb(${r},${g},${b})`);
  }
  const ink = themeColor("--foreground");
  const dim = themeColor("--muted-foreground");
  const panel = themeColor("--card");
  scene.add(new AmbientLight(ink, 2.2));
  const key = new DirectionalLight(ink, 4);
  key.position.set(5, 10, 4);
  scene.add(key);

  const geometry = new BoxGeometry(1, 1, 1);
  const edgeGeometry = new EdgesGeometry(geometry);
  const plate = new MeshStandardMaterial({ color: panel, roughness: 0.62, metalness: 0.13 });
  const raised = new MeshStandardMaterial({ color: dim, emissive: ink, emissiveIntensity: 0.1 });
  const signalMaterial = new MeshStandardMaterial({ color: ink, emissive: ink, emissiveIntensity: 0.48 });
  const outline = new LineBasicMaterial({ color: dim, transparent: true, opacity: 0.48 });
  const brightOutline = new LineBasicMaterial({ color: ink, transparent: true, opacity: 0.85 });
  const model = new Group();
  scene.add(model);

  function solid(parent: Group, width: number, height: number, depth: number, material = plate) {
    const mesh = new Mesh(geometry, material);
    mesh.scale.set(width, height, depth);
    const frame = new LineSegments(edgeGeometry, outline);
    mesh.add(frame);
    parent.add(mesh);
    return { mesh, frame };
  }

  const blocks = Array.from({ length: blockCount }, (_, index) => {
    const group = new Group();
    model.add(group);
    group.position.y = (index - 5.5) * 0.66;
    const slabs = [solid(group, 6.1, 0.17, 4.1), solid(group, 5.75, 0.11, 3.75), solid(group, 5.2, 0.08, 3.2)];
    slabs[1].mesh.position.y = 0.15;
    slabs[2].mesh.position.y = 0.26;
    return { group, slabs };
  });

  for (const y of [-4.3, 4.3]) {
    const terminal = solid(model, 3.6, 0.12, 2.5, raised);
    terminal.mesh.position.y = y;
    for (let i = 0; i < 7; i++) {
      solid(model, 0.035, 0.018, 2.18, signalMaterial).mesh.position.set(-1.42 + i * 0.47, y + 0.07, 0);
    }
  }
  const traceGeometry = new BufferGeometry().setFromPoints(
    Array.from({ length: 11 }, (_, lane) => {
      const x = (lane - 5) * 0.39;
      const jog = x + (lane % 2 ? 0.14 : -0.14);
      return [
        new Vector3(x, 0, -1.32), new Vector3(x, 0, -0.52),
        new Vector3(x, 0, -0.52), new Vector3(jog, 0, -0.26),
        new Vector3(jog, 0, -0.26), new Vector3(jog, 0, 0.66),
        new Vector3(jog, 0, 0.66), new Vector3(x, 0, 0.92),
        new Vector3(x, 0, 0.92), new Vector3(x, 0, 1.32),
      ];
    }).flat(),
  );
  const trace = new LineSegments(traceGeometry, brightOutline);
  model.add(trace);
  const pathGeometry = new BufferGeometry().setFromPoints([
    new Vector3(1.7, -4.25, 0), new Vector3(3.35, -4.25, 1.5),
    new Vector3(3.35, -4.25, 1.5), new Vector3(3.35, 4.25, 1.5),
    new Vector3(3.35, 4.25, 1.5), new Vector3(1.7, 4.25, 0),
  ]);
  const path = new LineSegments(pathGeometry, brightOutline);
  model.add(path);
  const pulse = solid(model, 0.055, 0.055, 0.84, signalMaterial).mesh;
  pulse.visible = false;
  const ray = new Raycaster();
  let view: View = { block: null, part: null, playing: false };
  let frame = 0;
  let previous = 0;
  let started = 0;
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
  const look = new Vector3();

  function render(now: number) {
    frame = 0;
    const easing = reducedMotion.matches ? 1 : 1 - Math.exp(-Math.min((now - previous) || 16, 50) / 85);
    previous = now;
    let moving = false;
    blocks.forEach(({ group, slabs }, index) => {
      const active = view.block === index;
      const base = (index - 5.5) * 0.66;
      const shift = view.block === null || active ? 0 : (index < view.block ? -0.5 : 1.15);
      look.set(active ? 2.1 : 0, base + shift, active ? 0.8 : 0);
      if (group.position.distanceToSquared(look) > 0.00001) {
        group.position.lerp(look, easing);
        moving = true;
      } else group.position.copy(look);
      for (const [layer, { frame: edge, mesh }] of slabs.entries()) {
        const target = active ? [0, 0.52, 1.04][layer] : [0, 0.15, 0.26][layer];
        if (Math.abs(mesh.position.y - target) > 0.002) {
          mesh.position.y += (target - mesh.position.y) * easing;
          moving = true;
        } else mesh.position.y = target;
        const emphasized = active && (view.part === null || layer === (view.part === "attention" ? 1 : 2));
        edge.material = emphasized ? brightOutline : outline;
        mesh.material = emphasized ? raised : plate;
      }
    });
    trace.visible = view.block !== null;
    if (view.block !== null) {
      const block = blocks[view.block];
      const layer = view.part === "attention" ? 1 : 2;
      const slab = block.slabs[layer].mesh;
      trace.position.copy(block.group.position);
      trace.position.y += slab.position.y + slab.scale.y / 2 + 0.004;
    }
    path.visible = view.playing;
    model.rotation.y = -0.28;
    if (view.playing) {
      started ||= now;
      const progress = Math.min(1, (now - started) / 3800);
      pulse.visible = !reducedMotion.matches;
      pulse.position.set(3.35, -4.25 + progress * 8.5, 1.5);
      if (progress === 1) finish();
      else moving = true;
    } else {
      pulse.visible = false;
      started = 0;
    }
    renderer.render(scene, camera);
    if (moving) invalidate();
  }
  function invalidate() {
    if (!frame && !document.hidden) frame = requestAnimationFrame(render);
  }
  function resize() {
    const width = host.clientWidth;
    const height = host.clientHeight;
    if (!width || !height) return;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.6, Math.sqrt(900_000 / (width * height))));
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.zoom = Math.min(1, camera.aspect / 1.08);
    camera.updateProjectionMatrix();
    invalidate();
  }

  let down = new Vector2();
  function pointerDown(event: PointerEvent) {
    down.set(event.clientX, event.clientY);
  }
  function pointerUp(event: PointerEvent) {
    if (event.button !== 0 || down.distanceTo(new Vector2(event.clientX, event.clientY)) > 6) return;
    const rect = host.getBoundingClientRect();
    ray.setFromCamera(new Vector2((event.clientX - rect.left) / rect.width * 2 - 1,
      1 - (event.clientY - rect.top) / rect.height * 2), camera);
    const meshes = blocks.flatMap(block => block.slabs.map(slab => slab.mesh));
    const hit = ray.intersectObjects(meshes, false)[0];
    if (hit) select(blocks.findIndex(block => block.group === hit.object.parent));
  }
  function lost(event: Event) {
    event.preventDefault();
    fail();
  }
  const observer = new ResizeObserver(resize);
  observer.observe(host);
  controls.addEventListener("change", invalidate);
  document.addEventListener("visibilitychange", invalidate);
  renderer.domElement.addEventListener("pointerdown", pointerDown);
  renderer.domElement.addEventListener("pointerup", pointerUp);
  renderer.domElement.addEventListener("webglcontextlost", lost);
  resize();

  return {
    update(next: View) { view = next; invalidate(); },
    reset() { controls.reset(); invalidate(); },
    dispose() {
      cancelAnimationFrame(frame);
      observer.disconnect();
      document.removeEventListener("visibilitychange", invalidate);
      controls.dispose();
      geometry.dispose();
      edgeGeometry.dispose();
      traceGeometry.dispose();
      pathGeometry.dispose();
      plate.dispose();
      raised.dispose();
      signalMaterial.dispose();
      outline.dispose();
      brightOutline.dispose();
      renderer.domElement.removeEventListener("pointerdown", pointerDown);
      renderer.domElement.removeEventListener("pointerup", pointerUp);
      renderer.domElement.removeEventListener("webglcontextlost", lost);
      renderer.dispose();
      renderer.domElement.remove();
    },
  };
}

export default function TransformerScene({ block, part, selectTensor, selectBlock }: {
  block: number | null;
  part: Part | null;
  selectTensor: (name: string) => void;
  selectBlock: (block: number) => void;
}) {
  const host = useRef<HTMLDivElement>(null);
  const controller = useRef<ReturnType<typeof mountScene> | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const [playing, setPlaying] = useState(false);
  const onBlock = useRef(selectBlock);
  useEffect(() => { onBlock.current = selectBlock; }, [selectBlock]);
  useEffect(() => {
    if (unavailable) return;
    try {
      controller.current = mountScene(host.current!, block => {
        setPlaying(false);
        onBlock.current(block);
      }, () => setPlaying(false), () => setUnavailable(true));
    } catch {
      setUnavailable(true);
    }
    return () => { controller.current?.dispose(); controller.current = null; };
  }, [unavailable]);
  useEffect(() => controller.current?.update({ block, part, playing }), [block, part, playing]);

  function selectPart(part: Part) {
    if (block === null) return;
    setPlaying(false);
    selectTensor(`h.${block}.${part === "attention" ? "attn.c_attn" : "mlp.c_fc"}.weight`);
  }

  return <section aria-label="GPT-2 architecture" className="relative isolate overflow-hidden rounded-xl bg-card">
    {!unavailable && <div ref={host} className="atlas-stage absolute inset-0 [&_canvas]:block [&_canvas]:size-full" />}
    <div className="pointer-events-none relative flex min-h-[30rem] flex-col justify-between p-4 sm:min-h-[37rem] sm:p-7">
      <div className="max-w-56">
        <p className="font-mono text-xs text-muted-foreground">GPT-2 · 12 blocks</p>
        <h2 className="mt-1 text-2xl tracking-tight text-title sm:text-3xl">Inside the transformer</h2>
        <p className="mt-2 text-sm text-muted-foreground" aria-live="polite">
          {unavailable ? "3D is unavailable. Use the block controls and tensor inventory." :
            block === null ? "Drag to orbit. Select a block to open it." : `Block ${block + 1} of 12 · Select a sublayer to inspect its weights.`}
        </p>
      </div>
      <div className="space-y-2 self-start pointer-events-auto">
        <p className="text-xs text-muted-foreground">Architecture diagram · illustrative signal</p>
        <div className="flex flex-wrap gap-2">
          {!unavailable && <Button variant="outline" aria-pressed={playing}
            onClick={() => setPlaying(!playing)}>{playing ? "Stop path" : "Show token path"}</Button>}
          <Button variant="outline" onClick={() => { setPlaying(false); selectBlock(((block ?? -1) + 1) % blockCount); }}>
            {block === null ? "Open first block" : "Next block"}
          </Button>
          {block !== null && <>
            <Button variant="outline" aria-pressed={part === "attention"} onClick={() => selectPart("attention")}>Attention</Button>
            <Button variant="outline" aria-pressed={part === "feed-forward"} onClick={() => selectPart("feed-forward")}>Feed-forward</Button>
          </>}
          <Button variant="ghost" onClick={() => {
            setPlaying(false);
            controller.current?.reset();
            selectTensor("wte.weight");
          }}>Overview</Button>
        </div>
      </div>
    </div>
  </section>;
}
