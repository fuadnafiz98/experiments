import type { Tile } from "./weights.ts";

const turn = Math.PI * 2;
const inner = 112;
const span = 150;
const cyan = "#5cecff";
const amber = "#ffab55";
const start = -Math.PI / 2;

type Scene = { tile: Tile; detail?: Tile; row: number; column: number; value?: number };

function frame(canvas: HTMLCanvasElement) {
  const { width, height } = canvas.getBoundingClientRect();
  return { width, height, scale: Math.min(width / 720, height / 720) };
}

function grid(count: number) {
  const cols = Math.min(32, Math.ceil(Math.sqrt(count * 4 / 3)));
  const lines = Math.ceil(count / cols);
  const step = Math.min(120, 640 / cols, 480 / lines);
  return { cols, step, left: -(cols-1)*step/2, top: -(lines-1)*step/2 };
}

export function hitTest(canvas: HTMLCanvasElement, px: number, py: number, tile: Tile, detail?: Tile) {
  const { width, height, scale } = frame(canvas);
  const x = (px - width/2) / scale;
  const y = (py - height/2) / scale;
  if (detail) {
    const { cols, step, left, top } = grid(detail.columns);
    const i = Math.round((y-top)/step);
    const j = Math.round((x-left)/step);
    if (i >= 0 && j >= 0 && j < cols && i*cols+j < detail.columns)
      return {row: detail.row, col: detail.column + i*cols+j};
    return;
  }
  const rings = Math.min(12, tile.rows);
  const ring = Math.floor((Math.hypot(x,y) - inner) * rings / span);
  const angle = (Math.atan2(y,x) - start + turn) % turn;
  if (ring >= 0 && ring < rings)
    return {row: tile.row + ring, col: tile.column + Math.floor(angle * tile.columns / turn)};
}

function strength(value: number, peak: number) {
  return Number.isFinite(value) ? Math.min(1, Math.sqrt(Math.abs(value) / peak)) : 1;
}

function ink(value: number) {
  if (!Number.isFinite(value)) return "#fdf3be";
  return value < 0 || Object.is(value, -0) ? amber : cyan;
}

export function drawSchematic(canvas: HTMLCanvasElement, progress: number, scene: Scene) {
  const { tile, detail, row, column } = scene;
  const { width, height, scale } = frame(canvas);
  const c = canvas.getContext("2d")!;
  const ratio = Math.min(devicePixelRatio, 2);
  if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
  }
  c.resetTransform();
  c.clearRect(0,0,canvas.width,canvas.height);
  c.setTransform(scale*ratio,0,0,scale*ratio,width*ratio/2,height*ratio/2);
  c.textAlign = "center";
  c.textBaseline = "middle";
  const rings = Math.min(12,tile.rows);
  const pitch = span/rings;
  const sweep = turn/tile.columns;
  const r = row-tile.row;
  const j = column-tile.column;
  const sample = tile.values.slice(0, rings * tile.columns);
  const peak = Math.max(1e-30, ...(detail?.values ?? sample).map(
    cell => Number.isFinite(cell.value) ? Math.abs(cell.value) : 0));
  const arc = (radius: number, from: number, to: number, color: string, thickness = 1) => {
    c.beginPath();
    c.arc(0,0,radius,from,to);
    c.strokeStyle = color;
    c.lineWidth = thickness;
    c.stroke();
  };
  const circle = (radius: number, color: string, thickness = 1) => arc(radius,0,turn,color,thickness);
  const tick = (angle: number, from: number, to: number, color: string, thickness = 1) => {
    c.beginPath();
    c.moveTo(from*Math.cos(angle),from*Math.sin(angle));
    c.lineTo(to*Math.cos(angle),to*Math.sin(angle));
    c.strokeStyle = color;
    c.lineWidth = thickness;
    c.stroke();
  };
  const label = (text: string, x: number, y: number, size: number, color: string) => {
    c.fillStyle = color;
    c.font = size + 'px "Maple Mono", monospace';
    c.fillText(text,x,y);
  };

  if (progress < 1) {
    c.save();
    const fade = 1-progress;
    c.globalAlpha = fade;
    c.rotate(progress * .6);
    c.scale(1 + .18*progress,1 + .18*progress);
    // Outer bars follow the same row-major order as the sample.
    const halo = c.createRadialGradient(0,0,85,0,0,324);
    halo.addColorStop(0,"#00dcff06");
    halo.addColorStop(.14,"#00dfff26");
    halo.addColorStop(.68,"#46c7ff09");
    halo.addColorStop(.82,"#00dfff1f");
    halo.addColorStop(1,"#00dfff00");
    c.fillStyle = halo;
    c.fillRect(-324,-324,648,648);
    circle(309,"#386071");
    circle(314,"#173e50");
    for (let i=0; i<240; i++) {
      tick(i*turn/240,315,i%10===0 ? 327 : 319,i%10===0 ? "#70b7cc" : "#345969");
    }
    sample.forEach(({value},i) => {
      tick(start + i*turn/sample.length,274,276 + 29*strength(value,peak),ink(value),1.6);
    });
    for (let i=0; i<8; i++) {
      const a = i*turn/8;
      arc(332,a+.04,a+.47,"#224755",2);
      arc(332,a+.04,a+.16,"#7ab7c9",2);
      arc(269,a+.015,a+turn/8-.015,"#347486",3);
    }
    for (let i=0; i<tile.columns; i+=Math.max(1,Math.ceil(tile.columns/8))) {
      const angle = start + (i+.5)*sweep;
      label(String(tile.column+i),350*Math.cos(angle),350*Math.sin(angle),13,"#b5ced7");
    }
    for (let i=0; i<rings; i++) {
      const radius = inner+(i+.5)*pitch;
      for (let k=0; k<tile.columns; k++) {
        const value = sample[i*tile.columns+k].value;
        const a = start+k*sweep;
        const intensity = strength(value,peak);
        c.globalAlpha = fade * (.15+.85*intensity);
        arc(radius,a+.007,a+sweep-.007,ink(value),pitch-2.7);
        c.globalAlpha = fade * (.1+.6*intensity);
        arc(radius+pitch/2-1.6,a+.007,a+sweep-.007,"#eaffff",.85);
      }
    }
    c.globalAlpha = fade;
    const ring = inner+r*pitch;
    const selected = sample[r*tile.columns+j]?.value;
    if (selected !== undefined) {
      const angle = start + j*sweep;
      c.shadowColor = ink(selected);
      c.shadowBlur = 12;
      circle(ring,"#e1fbff",1.3);
      circle(ring+pitch,"#e1fbff",1.3);
      arc(ring+pitch/2,angle+.004,angle+sweep-.004,"#ffffff",pitch-1);
      c.shadowBlur = 0;
      const mid = angle+sweep/2;
      tick(mid,104,ring,"#eafcff95");
      tick(mid,ring+pitch,268,"#eafcff95");
      circle(101,"#3b8393",1);
      for (let i=0; i<3; i++) {
        arc(95,i*turn/3+.09,(i+1)*turn/3-.09,"#4bbacc",3);
        arc(91,i*turn/3+.09,i*turn/3+.19,"#9cf8ff",2);
      }
      c.shadowColor = ink(selected);
      c.shadowBlur = 10;
      label("WEIGHT",0,-36,13,"#a6c4cf");
      const display = Math.abs(selected)>999 ? selected.toExponential(2) : selected.toFixed(4);
      label(display,0,-1,Math.min(31,225/display.length),ink(selected));
      c.shadowBlur = 0;
      label(`R${row}  C${column}`,0,35,14,"#d4ebef");
    }
    c.restore();
  }

  if (!detail || progress === 0) return;
  const {cols,step,left,top} = grid(detail.columns);
  const p = progress*progress*(3-2*progress);
  const radius = inner+(r+.5)*pitch;
  detail.values.forEach((cell,i) => {
    const angle = start + (i%tile.columns+.5)*sweep;
    const x = radius*Math.cos(angle)*(1-p) + (left+i%cols*step)*p;
    const y = radius*Math.sin(angle)*(1-p) + (top+Math.floor(i/cols)*step)*p;
    const side = step*.85*p;
    const value = i===j ? scene.value ?? cell.value : cell.value;
    c.globalAlpha = p*(.16+.84*strength(value,peak));
    c.fillStyle = ink(value);
    c.fillRect(x-side/2,y-side/2,side,side);
  });
  c.globalAlpha = p;
  const x = left+j%cols*step;
  const y = top+Math.floor(j/cols)*step;
  const right = -left+step/2;
  const bottom = -top+step/2;
  c.fillStyle = "#cefbff24";
  c.fillRect(-right,y-step/2,right*2,step);
  c.fillRect(x-step/2,-bottom,step,bottom*2);
  c.fillStyle = cyan;
  c.fillRect(x-1,-bottom-11,2,9);
  c.fillRect(-right-11,y-1,9,2);
  c.fillRect(x-1,bottom+2,2,9);
  c.fillRect(right+2,y-1,9,2);
  c.shadowBlur = 8;
  c.shadowColor = cyan;
  c.lineWidth = 2;
  c.strokeStyle = "#fff";
  c.strokeRect(x-step/2,y-step/2,step,step);
  c.shadowBlur = 0;
  label(`COLUMN ${column}`,0,-288,19,cyan);
  label(`${cols} WEIGHTS PER LINE`,0,288,15,"#a6c4cf");
  c.globalAlpha = 1;
}
