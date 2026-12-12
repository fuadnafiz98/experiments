import { useEffect, useRef } from "react";
import { OrthographicCamera, Vector3 } from "three";
import type { Tensor } from "./safetensors.ts";

type Module = { name: string; tensors: Tensor[]; bytes: number };
type Point = [number, number];
type Hit = { path: Path2D; tensor: Tensor };

export function Assembly({ groups, selected, select }: {
  groups: Module[]; selected?: Tensor; select: (name: string) => void;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  const state = useRef({ selected, select });
  const refresh = useRef<() => void>(() => {});
  useEffect(() => {
    state.current = { selected, select };
    refresh.current();
  }, [selected, select]);

  useEffect(() => {
    const canvas = ref.current!;
    const ctx = canvas.getContext("2d")!;
    const camera = new OrthographicCamera(-1, 1, 1, -1, .1, 160);
    const reduced = matchMedia("(prefers-reduced-motion: reduce)");
    const projection = new Vector3();
    const hits: Hit[] = [];
    let yaw = -.65, elevation = .39;
    let drag: { x: number; y: number; yaw: number; elevation: number } | undefined;
    let hover: Tensor | undefined;
    let frame = 0, last = 0;
    const offsets = new Map<Module, number>();
    const activeModule = () => groups.find(group => group.tensors.includes(state.current.selected!));
    const first = activeModule();
    if (first) offsets.set(first, 1);
    function draw(time: number) {
      frame = 0;
      const active = activeModule();
      const start = Math.max(0, Math.min(groups.length - 16, groups.indexOf(active!) - 7));
      const visible = groups.slice(start, start + 16);
      const duration = Math.min(60, time - last);
      last = time;
      const { width, height } = canvas.getBoundingClientRect();
      if (!width || !height) return;
      const scale = Math.min(devicePixelRatio || 1, 2);
      if (canvas.width !== Math.round(width * scale) || canvas.height !== Math.round(height * scale)) {
        canvas.width = Math.round(width * scale);
        canvas.height = Math.round(height * scale);
      }
      ctx.setTransform(scale, 0, 0, scale, 0, 0);
      ctx.clearRect(0, 0, width, height);
      hits.length = 0;
      const span = Math.max(1, visible.length - 1) * 1.08;
      const extent = Math.abs(Math.cos(yaw)) * span + 5.2 * Math.abs(Math.sin(yaw)) + 2.8;
      const vertical = Math.sin(elevation) * (span * Math.abs(Math.sin(yaw)) + 5.2 * Math.cos(yaw)) + 6.7;
      const unit = Math.min((width - 40) / (extent + 3), (height - 52) / vertical);
      camera.position.set(45 * Math.sin(yaw), 45 * Math.tan(elevation), 45 * Math.cos(yaw));
      camera.lookAt(0, 0, 0);
      camera.updateMatrixWorld();
      function project(x: number, y: number, z: number): Point {
        projection.set(x, y, z).project(camera);
        return [width / 2 + projection.x * unit, height * .54 - projection.y * unit];
      }
      function line(a: Point, b: Point, color: string, thickness = .65) {
        ctx.beginPath();
        ctx.moveTo(...a);
        ctx.lineTo(...b);
        ctx.strokeStyle = color;
        ctx.lineWidth = thickness;
        ctx.stroke();
      }
      function polygon(points: Point[], fill: string | CanvasGradient, stroke: string, tensor?: Tensor) {
        const path = new Path2D();
        path.moveTo(...points[0]);
        for (const point of points.slice(1)) path.lineTo(...point);
        path.closePath();
        ctx.fillStyle = fill;
        ctx.fill(path);
        ctx.strokeStyle = stroke;
        ctx.lineWidth = .7;
        ctx.stroke(path);
        if (tensor) hits.push({ path, tensor });
      }
      for (let i = -22; i <= 22; i++) {
        line(project(i, -2.95, -14), project(i, -2.95, 14), "#e8eaec");
        line(project(-22, -2.95, i), project(22, -2.95, i), "#e8eaec");
      }
      let moving = false;
      const labels: { anchor: Point; text: string; hot: boolean }[] = [];
      const position = (i: number) => (i - (visible.length - 1) / 2) * 1.08;
      let movingIndex = 0;
      visible.forEach((group, i) => {
        const target = group === active ? 1 : 0;
        const old = offsets.get(group) ?? 0;
        const amount = reduced.matches || Math.abs(target - old) < .002 ? target :
          old + (target - old) * (1 - Math.exp(-duration / 85));
        offsets.set(group, amount);
        moving ||= amount !== target;
        movingIndex += i * amount;
      });
      // Back-to-front compositing for the constrained camera quadrant.
      for (let i = visible.length - 1; i >= 0; i--) {
        const group = visible[i];
        const amount = offsets.get(group) ?? 0;
        const x = position(i) + Math.max(-1, Math.min(1, i - movingIndex)) * 1.75 - .9;
        const z = amount * 2.3;
        const y = amount * .85;
        const hot = group === active;
        const at = (depth: number, height: number, side = 0) => project(x + side, y + height, z + depth);
        const top = 2.1, bottom = -2.1;
        const shadow = project(x, -2.93, z);
        ctx.save();
        ctx.translate(...shadow);
        ctx.rotate(.26);
        ctx.scale(unit * 1.55, unit * .55);
        const shade = ctx.createRadialGradient(0,0,0,0,0,1);
        shade.addColorStop(0, "rgba(48,60,78,.15)");
        shade.addColorStop(1, "rgba(48,60,78,0)");
        ctx.fillStyle = shade;
        ctx.fillRect(-1,-1,2,2);
        ctx.restore();
        // A separate solid for every tensor. A compressed scale keeps tiny biases visible.
        const items = group.tensors.slice(0, 24);
        if (hot && selectedOutside(items, state.current.selected)) items[items.length - 1] = state.current.selected!;
        const mass = items.map(tensor => Math.pow(tensor.end - tensor.start, .23) + 1);
        const sum = mass.reduce((a,b) => a+b,0);
        const spread = Math.min(.14, 1.15 / Math.max(1, items.length - 1)) * amount;
        let cursor = bottom - spread * (items.length - 1) / 2;
        let anchor = at(-2, top);
        for (let j = items.length - 1; j >= 0; j--) {
          const tensor = items[j];
          const next = cursor + 4.2 * mass[j] / sum;
          const inset = Math.min(.027, (next - cursor) * .1);
          const hi = next - inset, lo = cursor + inset;
          const selected = tensor === state.current.selected;
          const focus = selected || tensor === hover;
          const matrix = tensor.shape.length > 1;
          const length = matrix ? 2.1 + 2.7 * Math.sqrt(mass[j] / mass[0]) : 1.8;
          const back = -2.4 + (matrix ? 0 : .26);
          const front = back + length + (selected ? 1.6 * amount : 0);
          const depth = .68 + amount * .4;
          const ink = focus ? "#b9481e" : hot ? "#c48a6a" : "#899aa7";
          const tint = ctx.createLinearGradient(...at(back,hi), ...at(front,lo));
          tint.addColorStop(0,focus ? "#ffb27b" : hot ? "#ffe8d9" : "#eef2f5");
          tint.addColorStop(1,focus ? "#f9581b" : hot ? "#ffc199" : "#c2cdd5");
          polygon([at(back,hi),at(front,hi),at(front,lo),at(back,lo)],tint,ink,tensor);
          polygon([at(front,hi),at(front,hi,depth),at(front,lo,depth),at(front,lo)],focus ? "#d94e13" : hot ? "#ed9e72" : "#a8b7c3",ink,tensor);
          polygon([at(back,hi),at(back,hi,depth),at(front,hi,depth),at(front,hi)],focus ? "#ff9761" : hot ? "#ffe2d0" : "#fafbfc",ink,tensor);
          const divisions = Math.min(32, Math.max(1, tensor.shape.at(-1) ?? 1));
          for (let k = 1; k < divisions; k++) {
            const d = back + (front-back) * k / divisions;
            line(at(d,hi),at(d,lo),focus ? "#ffdfb8" : "#ffffff",.56);
            if (k % 2 === 0) line(at(d,hi),at(d,hi,depth),focus ? "#ffe1bf" : "#b7c4ce",.48);
          }
          const levels = Math.min(24, Math.floor((hi - lo) * unit / 5));
          for (let k = 1; k < levels; k++) {
            const h = lo + k * (hi-lo) / levels;
            line(at(back,h),at(front,h),focus ? "#ffd4a8" : "#f8fafc",.55);
          }
          if (selected) anchor = at(front,hi,depth);
          cursor = next + spread;
        }
        if (hot || group.tensors.includes(hover!)) {
          labels.push({ anchor, text: hot ? state.current.selected!.name : group.name, hot });
        }
      }
      for (const {anchor: [x,y], text, hot} of labels) {
        const right = x < width * .55;
        const endX = Math.max(14, Math.min(width - 14, x + (right ? 38 : -38)));
        const endY = hot ? 24 : Math.max(20, y - 42);
        const ink = hot ? "#b84316" : "#45535c";
        line([x,y],[x,endY],ink,1);
        line([x,endY],[endX,endY],ink,1);
        ctx.fillStyle = ink;
        ctx.beginPath();
        ctx.arc(x,y,3,0,Math.PI*2);
        ctx.fill();
        ctx.font = "550 12px Allo, sans-serif";
        ctx.textAlign = right ? "left" : "right";
        ctx.fillText(text, endX + (right ? 5 : -5), endY + 4, Math.max(35, right ? width-endX-6 : endX-6));
      }
      if (moving) invalidate();
    }
    function invalidate() { if (!frame) frame = requestAnimationFrame(draw); }
    refresh.current = invalidate;
    function hit(event: PointerEvent) {
      const rect = canvas.getBoundingClientRect();
      ctx.save();
      ctx.resetTransform();
      const found = hits.findLast(({path}) => ctx.isPointInPath(path,event.clientX-rect.left,event.clientY-rect.top));
      ctx.restore();
      return found?.tensor;
    }
    function down(event: PointerEvent) {
      canvas.setPointerCapture(event.pointerId);
      drag = { x: event.clientX, y: event.clientY, yaw, elevation };
    }
    function move(event: PointerEvent) {
      if (drag) {
        yaw = Math.max(-1.23, Math.min(-.12, drag.yaw + (event.clientX - drag.x) * .005));
        elevation = Math.max(.12, Math.min(1.05, drag.elevation + (event.clientY - drag.y) * .005));
      } else {
        const next = hit(event);
        if (next === hover) return;
        hover = next;
        canvas.style.cursor = hover ? "pointer" : "grab";
      }
      invalidate();
    }
    function up(event: PointerEvent) {
      if (drag && Math.hypot(event.clientX - drag.x, event.clientY - drag.y) < 5) {
        const tensor = hit(event);
        if (tensor) state.current.select(tensor.name);
      }
      drag = undefined;
    }
    function leave() { hover = undefined; drag = undefined; invalidate(); }
    const observer = new ResizeObserver(invalidate);
    observer.observe(canvas);
    canvas.onpointerdown = down;
    canvas.onpointermove = move;
    canvas.onpointerup = up;
    canvas.onpointercancel = canvas.onpointerleave = leave;
    invalidate();
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
      canvas.onpointerdown = canvas.onpointermove = canvas.onpointerup = canvas.onpointerleave = canvas.onpointercancel = null;
    };
  }, [groups]);
  return <canvas className="assembly" ref={ref} aria-label="Tensor assembly. Drag to rotate or choose a group below." />;
}

function selectedOutside(items: Tensor[], selected?: Tensor) {
  return selected && !items.includes(selected);
}
