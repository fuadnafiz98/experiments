import { useEffect, useRef, useState } from "react";
import { Slider } from "@workspace/ui/components/slider";
import { Button } from "@workspace/ui/components/button";
import sample from "./gpt2-row-sample.json";
import corner from "./embedding-corner.json";

const row = sample.values;
const windowRows = [row.slice(0, 10), ...corner];
const duration = 18;
const chapters = [["Matrix", 0], ["Row", 6], ["Weight", 11], ["Bytes", 15]] as const;
const blue = "#64d9ef", red = "#ff8274", gold = "#ffda69", white = "#fafafa";
const ink = (v: number) => v < 0 ? red : blue;
const signed = (v: number, precision = 2) =>
  (v < 0 ? "−" : "+") + Math.abs(v).toFixed(precision);
const mix = (a: number, b: number, f: number) => a + (b - a) * f;
function ease(time: number, start: number, end: number) {
  const x = Math.max(0, Math.min(1, (time - start) / (end - start)));
  return x * x * (3 - 2 * x);
}

function layout(canvas: HTMLCanvasElement) {
  const { width, height } = canvas.getBoundingClientRect();
  const portrait = height > width;
  const scale = Math.min(width / (portrait ? 800 : 1280), height / (portrait ? 1240 : 650));
  return { width, height, portrait, scale,
    x: width / 2 - scale * (portrait ? 400 : 640),
    y: height / 2 - scale * (portrait ? 620 : 325) };
}

// Each frame depends only on the playhead and the chosen column. Seeking backwards
// retraces the same path from a byte address to its place in the matrix.
function paint(canvas: HTMLCanvasElement, t: number, column: number) {
  const { width, height, portrait, scale, x, y } = layout(canvas);
  const c = canvas.getContext("2d")!;
  const ratio = Math.min(devicePixelRatio, 2);
  if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
  }
  c.resetTransform();
  c.clearRect(0, 0, canvas.width, canvas.height);
  c.setTransform(scale * ratio, 0, 0, scale * ratio, x * ratio, y * ratio);
  c.textAlign = "center";
  c.textBaseline = "middle";
  c.lineCap = "round";
  function label(text: string, x: number, y: number, size: number, color = white, italic = false) {
    c.font = (italic ? "italic " : "") + size + 'px "Times New Roman", serif';
    c.fillStyle = color;
    c.fillText(text, x, y);
  }
  function path(d: string, color = white, w = 2, fraction = 1) {
    c.strokeStyle = color;
    c.lineWidth = w;
    c.setLineDash([fraction * 900, 1000]);
    c.stroke(new Path2D(d));
    c.setLineDash([]);
  }
  function layer(opacity: number, draw: () => void) {
    if (opacity <= 0) return;
    c.save();
    c.globalAlpha *= opacity;
    draw();
    c.restore();
  }
  const p = (a: number, b: number) => ease(t, a, b);
  const highlight = p(3.2, 4.2);
  const unfold = p(5, 6.4);
  const focus = p(10, 11);
  const bytes = p(13.4, 14.5);
  const colX = 105 + (column % 32) * 19;
  const colY = 119 + Math.floor(column / 32) * 19;
  const value = row[column];

  layer(1 - unfold, () => {
    label("The embedding matrix", 400, 40, 48);
    label("768 columns", 400, 97, 26, gold, true);
    path("M60 143 C60 105 388 146 400 112 C412 146 740 105 740 143", gold, 2.4, p(0, 1));
    path("M69 157 H49 V568 H69 M731 157 H751 V568 H731", white, 3);
    layer(highlight, () => {
      c.fillStyle = "#ffda691a";
      c.fillRect(60, 164, 680, 33);
      path("M60 164 H740 M60 197 H740", gold, 1.5, highlight);
    });
    windowRows.forEach((r, i) => {
      const fade = i ? 1 - 0.79 * highlight : 1 - p(4.95, 5.3);
      layer(fade, () => {
        r.forEach((v, j) => {
          const enter = p(0, 0.6 + (i + j) * 0.046);
          layer(0.42 + enter * 0.58, () =>
            label(signed(v), 95 + j * 64, 181 + i * 31 + 14 * (1 - enter), 22, ink(v)));
        });
        label("⋯", 710, 181 + i * 31, 23);
      });
    });
    for (let i = 0; i < 10; i++) label("⋮", 95 + i * 64, 545, 22);
    label("First 12 rows and 10 columns, rounded", 400, 610, 25, white, true);
  });

  // Preserve the ten visible entries while the omitted columns fan out.
  if (t >= 5) row.forEach((v, i) => {
    const f = p(5 + i / 600, 6.55 + i / 600);
    if (!f) return;
    const gx = mix(i < 10 ? 95 + i * 64 : 710, 105 + (i % 32) * 19, f);
    const gy = mix(181, 119 + Math.floor(i / 32) * 19, f) - 85 * Math.sin(f * Math.PI);
    const side = 4 + 12 * f;
    c.globalAlpha = Math.min(1, 5 * f) * (0.18 + 0.82 * Math.min(1, Math.abs(v) / 0.3));
    c.fillStyle = ink(v);
    c.fillRect(gx - side / 2, gy - side / 2, side, side);
  });
  c.globalAlpha = 1;
  layer(unfold, () => {
    label("Row zero", 400, 39, 48);
    label("768 weights, wrapped into 32 columns", 400, 83, 25, white, true);
    path("M91 106 H80 V569 H91 M707 106 H718 V569 H707", white, 3);
    label("− negative", 181, 611, 26, red);

    label("+ positive", 619, 611, 26, blue);
    const grad = c.createLinearGradient(255, 0, 545, 0);
    grad.addColorStop(0, red);
    grad.addColorStop(.5, "#0a0a0a");
    grad.addColorStop(1, blue);
    c.fillStyle = grad;
    c.fillRect(255, 605, 290, 10);
    c.clearRect(388, 604, 24, 12);
    label("0", 400, 611, 25);
  });
  layer(focus, () => {
    const radius = mix(60, 15, focus);
    c.strokeStyle = gold;
    c.lineWidth = 3;
    c.beginPath();
    c.arc(colX, colY, radius, 0, 2 * Math.PI);
    c.stroke();
    if (!portrait) {
      path(`M${colX + 16} ${colY} Q770 ${colY} 830 228`, gold, 1.7, focus);
    }
  });

  if (portrait) {
    c.translate(400, 950);
    c.scale(1.2, 1.2);
    c.translate(-1020, -325);
  }
  layer(1 - p(3.1, 3.8), () => {
    label("W", 990, 164, 116, blue, true);
    label("E", 1053, 206, 47, blue, true);
    if (!portrait) path("M924 179 Q849 170 777 253 l6 -22 M777 253 l23 -8", blue, 3, p(.3, 1.45));
    label("50,257 × 768", 1020, 296, 50, gold);
    layer(p(.7, 1.5), () => {
      label("= 38,597,376 weights", 1020, 362, 36);
      path("M840 401 Q994 396 1200 400", white, 1.5, p(1.3, 2));
    });
    layer(p(1.6, 2.4), () => {
      label("154.39 MB", 1020, 455, 45, blue);
      label("at four bytes per weight", 1020, 510, 27, white, true);
    });
  });
  layer(p(3.2, 4) * (1 - p(9.4, 10.1)), () => {
    if (!portrait) layer(1 - unfold, () => path("M969 242 Q909 164 761 181 l18 -12 M761 181 l19 8", gold, 3, highlight));
    label("One row", 1020, 291 - 77 * unfold, 57, gold, true);
    label("768 × 4 bytes", 1020, 363 - 72 * unfold, 40);
    layer(p(5.5, 6.3), () => {
      label("= 3,072 bytes", 1020, 352, 40, gold);
      label("Brighter squares mean", 1020, 442, 30);
      label("larger absolute values.", 1020, 481, 30);
      label("Brightness peaks at ±0.30", 1020, 530, 23, gold, true);
    });
  });
  layer(focus, () => {
    label(`W [0, ${column}]`, 1020, 142, 49, gold, true);
    label(signed(value, 8), 1020, 228, 62, ink(value));
    layer(1 - bytes, () => {
      path("M848 283 C848 320 1004 286 1020 328 C1036 286 1192 320 1192 283", gold, 2, p(10.7, 11.6));
      label("One stored weight", 1020, 381, 39, white, true);
      label("32-bit floating point", 1020, 446, 30, gold);
    });
    layer(bytes, () => {
      const buffer = new DataView(new ArrayBuffer(4));
      buffer.setFloat32(0, value, true);
      for (let i = 0; i < 4; i++) {
        const x = 861 + i * 106;
        const byte = buffer.getUint8(i);
        const f = p(13.6 + i * .24, 14.6 + i * .24);
        layer(f, () => {
          path(`M1020 271 Q${x} 290 ${x} 336 l-6 -11 M${x} 336 l6 -11`, gold, 2);
          label(byte.toString(16).padStart(2, "0").toUpperCase(), x, 375, 43, gold);
          label(byte.toString(2).padStart(8, "0"), x, 420, 22);
        });
      }
      label("Four bytes in file order", 1020, 480, 29, white, true);
      label(`Offset ${(sample.fileOffset + column * 4).toLocaleString("en")} bytes`, 1020, 527, 24);
    });
    label("Select another square to inspect it", 1020, 600, 23, gold, true);
  });
}

export default function WeightFilm({ explore, drop }: { explore: () => void; drop: (file: File) => void }) {
  const stage = useRef<HTMLCanvasElement>(null);
  const [time, setTime] = useState(() => matchMedia("(prefers-reduced-motion: reduce)").matches ? 2.9 : 0);
  const [playing, play] = useState(() => !matchMedia("(prefers-reduced-motion: reduce)").matches);
  const [column, select] = useState(374);
  useEffect(() => {
    if (!playing) return;
    const start = performance.now() - time * 1000;
    let frame: number;
    function tick(now: number) {
      const next = Math.min(duration, Math.max(0, (now - start) / 1000));
      setTime(next);
      if (next === duration) play(false);
      else frame = requestAnimationFrame(tick);
    }
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing]);
  useEffect(() => {
    const canvas = stage.current!;
    const render = () => paint(canvas, time, column);
    render();
    if (playing) return;
    const observer = new ResizeObserver(render);
    observer.observe(canvas);
    return () => observer.disconnect();
  }, [time, playing, column]);
  const seek = (t: number) => { play(false); setTime(t); };
  return <main className="dark bg-background text-foreground flex h-dvh flex-col px-4 sm:px-8"
    onDragOver={e => e.preventDefault()}
    onDrop={e => { e.preventDefault(); if (e.dataTransfer.files.length === 1) drop(e.dataTransfer.files[0]); }}>
    <header className="flex items-center justify-between py-3">
      <h1 className="text-sm">Model Atlas <span className="text-muted-foreground"> / GPT-2</span></h1>
      <Button size="sm" variant="outline" onClick={explore}>Explore checkpoints</Button>
    </header>
    <canvas className="w-full min-h-0 flex-1" ref={stage} tabIndex={0}
      aria-label={`GPT-2 embedding matrix, 50,257 rows by 768 columns. Row zero column ${column} equals ${row[column]}. Use arrow keys to inspect weights.`}
      onKeyDown={e => {
        const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -32, ArrowDown: 32 }[e.key];
        if (step) { e.preventDefault(); select(Math.min(767, Math.max(0, column + step))); seek(duration); }
      }}
      onClick={e => {
        if (time < 8) return;
        const { x, y, scale } = layout(e.currentTarget);
        const i = Math.floor(((e.nativeEvent.offsetX - x) / scale - 95.5) / 19);
        const j = Math.floor(((e.nativeEvent.offsetY - y) / scale - 109.5) / 19);
        if (i >= 0 && i < 32 && j >= 0 && j < 24) { select(j * 32 + i); seek(duration); }
      }} />
    <footer className="mx-auto flex w-full max-w-5xl flex-wrap items-center gap-3 py-4">
      <Button variant="secondary" size="sm" onClick={() => {
        if (time === duration) setTime(0);
        play(!playing);
      }}>{playing ? "Pause" : time === duration ? "Replay" : "Play"}</Button>
      <div className="flex-1"><Slider aria-label="Animation time" max={duration} step={.01}
        value={[time]} onValueChange={v => seek(typeof v === "number" ? v : v[0])} /></div>
      <span className="font-mono text-xs text-muted-foreground">{Math.floor(time)} / 18 s</span>
      <nav className="flex w-full justify-center sm:w-auto">
        {chapters.map(([name, start], i) => <Button key={name} size="sm"
          variant={time >= start && time < (chapters[i+1]?.[1] ?? Infinity) ? "secondary" : "ghost"}
          onClick={() => seek([2.9, 8.5, 12, 16][i])}>{name}</Button>)}
      </nav>
    </footer>
  </main>;
}
