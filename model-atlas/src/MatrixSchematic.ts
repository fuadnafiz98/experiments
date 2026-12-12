import type { Tile } from "./weights.ts";

const COLUMNS = 10;
const ROWS = 12;
const W = 880;
const H = 550;
export const cyan = "#67e8f9";
const amber = "#ffb36b";
const line = "#357486";
type Point = [number, number];
type Schematic = { tile: Tile; detail?: Tile; row: number; column: number; value?: number };

function projection(x: number, y: number, depth = 0): Point {
  return [72 + x * 60 + y * 11, 176 - x * 10 + y * 25 + depth];
}

function grid(count: number) {
  const columns = Math.max(1, Math.min(32, Math.ceil(Math.sqrt(count * 1.6))));
  const rows = Math.ceil(count / columns);
  const step = Math.min(110, 710 / columns, 410 / Math.max(1, rows));
  return { columns, step, left: (W - (columns - 1) * step) / 2, top: (H - (rows - 1) * step) / 2 };
}

function transform(canvas: HTMLCanvasElement) {
  const { width, height } = canvas.getBoundingClientRect();
  const scale = Math.min(width / W, height / H);
  return { width, height, scale, x: (width - W * scale) / 2, y: (height - H * scale) / 2 };
}

export function hitTest(canvas: HTMLCanvasElement, px: number, py: number, tile: Tile, detail?: Tile) {
  const { x, y, scale } = transform(canvas);
  const a = (px - x) / scale;
  const b = (py - y) / scale;
  if (detail) {
    const { left, top, step, columns } = grid(detail.columns);
    const i = Math.round((b - top) / step);
    const j = Math.round((a - left) / step);
    if (i >= 0 && j >= 0 && j < columns && i * columns + j < detail.columns) {
      return { row: detail.row, col: detail.column + i * columns + j };
    }
  } else {
    // Invert the matrix plane's projection to map a pointer to a stored weight.
    const j = Math.floor((25 * (a - 72) - 11 * (b - 176)) / 1610);
    const i = Math.floor((10 * (a - 72) + 60 * (b - 176)) / 1610);
    if (i >= 0 && i < Math.min(ROWS, tile.rows) && j >= 0 && j < Math.min(COLUMNS, tile.columns)) {
      return { row: tile.row + i, col: tile.column + j };
    }
  }
}

function polygon(c: CanvasRenderingContext2D, points: Point[], fill: string, stroke?: string) {
  c.beginPath();
  points.forEach(([x, y], i) => i ? c.lineTo(x, y) : c.moveTo(x, y));
  c.closePath();
  c.fillStyle = fill;
  c.fill();
  if (stroke) { c.strokeStyle = stroke; c.stroke(); }
}

function color(value: number, peak: number) {
  if (!Number.isFinite(value)) return "#facc15";
  if (value === 0) return "#102632";
  const rgb = value < 0 ? "255,155,90" : "52,211,239";
  const strength = .17 + .76 * Math.min(1, Math.sqrt(Math.abs(value) / peak));
  return `rgba(${rgb}, ${strength})`;
}

export function drawSchematic(canvas: HTMLCanvasElement, progress: number, scene: Schematic) {
  const { tile, detail, row, column } = scene;
  const { width, height, scale, x, y } = transform(canvas);
  const context = canvas.getContext("2d");
  if (!context) return;
  const c: CanvasRenderingContext2D = context;
  const ratio = Math.min(devicePixelRatio, 2);
  const bw = Math.round(width * ratio), bh = Math.round(height * ratio);
  if (canvas.width !== bw || canvas.height !== bh) { canvas.width = bw; canvas.height = bh; }
  c.resetTransform();
  c.clearRect(0, 0, bw, bh);
  c.setTransform(scale * ratio, 0, 0, scale * ratio, x * ratio, y * ratio);
  c.font = '14px "Maple Mono", monospace';
  c.textAlign = "center";
  c.textBaseline = "middle";
  c.lineWidth = 1;

  function stroke(points: Point[], color: string) {
    c.beginPath();
    points.forEach(([x, y], i) => i ? c.lineTo(x, y) : c.moveTo(x, y));
    c.strokeStyle = color;
    c.stroke();
  }
  function text(value: string, [x, y]: Point, color = "#96b8c5") {
    c.fillStyle = color;
    c.fillText(value, x, y);
  }

  // Registration circles and ticks establish the viewing plane.
  c.save();
  c.translate(440, 310);
  c.scale(1, .56);
  [144, 216, 302, 388].forEach(radius => {
    c.beginPath(); c.arc(0, 0, radius, 0, Math.PI * 2);
    c.strokeStyle = radius === 388 ? "#2a5465" : "#1c4656"; c.stroke();
  });
  for (let i = 0; i < 72; i++) {
    const a = i * Math.PI / 36;
    const r = i % 6 === 0 ? 367 : 378;
    stroke([[r * Math.cos(a), r * Math.sin(a)], [382 * Math.cos(a), 382 * Math.sin(a)]], line);
  }
  c.restore();

  const nr = Math.min(ROWS, tile.rows);
  const nc = Math.min(COLUMNS, tile.columns);
  const peak = Math.max(1e-30, ...(detail?.values ?? tile.values).map(
    ({ value }) => Number.isFinite(value) ? Math.abs(value) : 0));
  const relativeRow = row - tile.row;

  if (progress < 1) {
    c.save();
    c.globalAlpha = 1 - progress;
    const bounds = (depth: number) => [projection(-.26, -.28, depth), projection(nc + .26, -.28, depth),
      projection(nc + .26, nr + .28, depth), projection(-.26, nr + .28, depth)];
    for (const z of [65, 53, 41, 28, 14, 0]) {
      polygon(c, bounds(z), z === 0 ? "#0a1a25" : "#0a232e", z === 0 ? "#60b9cd" : line);
    }
    const band = [projection(-.2, relativeRow), projection(nc + .2, relativeRow),
      projection(nc + .2, relativeRow + 1), projection(-.2, relativeRow + 1)];
    c.save();
    c.shadowColor = "#33dff58c";
    c.shadowBlur = 12;
    polygon(c, band, "#153748", "#6bd9eb");
    c.restore();
    for (let i = 0; i < nr; i++) {
      text(String(tile.row + i), projection(-.56, i + .5), i === relativeRow ? cyan : "#a8c9d3");
      for (let j = 0; j < nc; j++) {
        const value = tile.values[i * tile.columns + j].value;
        const selected = row === tile.row + i && column === tile.column + j;
        polygon(c, [projection(j+.045,i+.095), projection(j+.955,i+.095),
          projection(j+.955,i+.905), projection(j+.045,i+.905)], color(value, peak),
          selected ? "#e5fbff" : "#374957");
        text(Number.isFinite(value) ? value.toFixed(2) : String(value), projection(j+.5,i+.5),
          value < 0 ? "#fff3e5" : "#e4faff");
      }
    }
    for (let j = 0; j < nc; j++) text(String(tile.column + j), projection(j+.5,-.88));
    const [rx, ry] = projection(nc + .26, relativeRow + .5);
    stroke([[rx, ry], [rx + 19, ry], [rx + 31, ry - 14]], cyan);
    c.fillStyle = cyan;
    c.fillRect(rx + 29, ry - 16, 5, 5);
    c.restore();
  }

  if (detail && progress > 0) {
    const { step, left, top, columns } = grid(detail.columns);
    const active = column - detail.column;
    const p = progress * progress * (3 - 2 * progress);
    detail.values.forEach(({ value }, i) => {
      const [x0, y0] = projection(Math.min(i, nc - 1) + .5, relativeRow + .5);
      const x = x0 + (left + (i % columns) * step - x0) * p;
      const y = y0 + (top + Math.floor(i / columns) * step - y0) * p;
      const half = (8 + (step * .85 - 8) * p) / 2;
      c.globalAlpha = Math.min(1, progress * 2);
      polygon(c, [[x-half,y-half],[x+half,y-half],[x+half,y+half],[x-half,y+half]],
        color(i === active ? scene.value ?? value : value, peak), i !== active ? "#255368" : "#e3fdff");
      if (i === active && progress > .85) {
        const d = half + 4;
        stroke([[x-d,y-d+7],[x-d,y-d],[x-d+7,y-d]], cyan);
        stroke([[x+d,y+d-7],[x+d,y+d],[x+d-7,y+d]], cyan);
      }
    });
    c.globalAlpha = 1;
    if (progress === 1) {
      const last = detail.column + detail.columns - 1;
      text(`COLUMNS ${detail.column}–${last}`, [W / 2, 28], cyan);
      text(`ROW ${detail.row}  /  ${detail.columns} WEIGHTS SHOWN`, [W / 2, 522]);
    }
  }
  c.fillStyle = amber;
  c.fillRect(42, 500, 7, 7);
  c.fillStyle = cyan;
  c.fillRect(831, 44, 7, 7);
}
