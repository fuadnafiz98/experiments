import { useEffect, useRef, useState, type CSSProperties } from "react";
import { Button } from "@workspace/ui/components/button";

const tokens = ["The", "copper", "robot", "waved"];
const queries = [[.2, .4], [.5, .8], [1.8, .7], [.6, 1.5]];
const keys = [[-.5, .2], [1.9, .8], [.5, 1.1], [.2, 1.8]];
const values = [[.1, .2], [.9, -.4], [.2, .8], [-.3, .7]];
const steps = [
  { title: "Choose a query", description: "Pick a word. Focus on the information that one position can gather.", formula: "qᵢ = W_Q xᵢ" },
  { title: "Compare with each key", description: "The query and each key produce a score. A bigger dot product means a stronger match.", formula: "sᵢⱼ = (qᵢ · kⱼ) / √2" },
  { title: "Mask and normalize", description: "Future positions get zero weight. Softmax turns the remaining scores into weights that add to one.", formula: "aᵢ = softmax(mask(sᵢ))" },
  { title: "Mix the values", description: "Multiply each value vector by its weight, then add the results. This is the output for the selected position.", formula: "zᵢ = Σⱼ aᵢⱼ vⱼ" },
];
const format = (n: number) => n.toFixed(2).replace("-", "−");
const vector = (components: number[]) => `[${components.map(format).join(", ")}]`;

export default function AttentionLesson() {
  const [query, setQuery] = useState(2);
  const [step, setStep] = useState(1);
  const panel = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const scores = keys.map(key => key.reduce((sum, component, d) => sum + queries[query][d] * component, 0) / Math.sqrt(2));
  const exponentials = scores.map((score, i) => i <= query ? Math.exp(score) : 0);
  const total = exponentials.reduce((sum, n) => sum + n, 0);
  const weights = exponentials.map(n => n / total);
  const contributions = values.map((value, i) => value.map(component => component * weights[i]));
  const output = [0, 1].map(d => contributions.reduce((sum, value) => sum + value[d], 0));
  const phase = steps[step];

  useEffect(() => {
    const node = panel.current!;
    const surface = canvas.current!;
    const ctx = surface.getContext("2d");
    if (!ctx) return;
    let frame = 0;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)");
    const measured = () => {
      const area = node.getBoundingClientRect();
      const bounds = surface.getBoundingClientRect();
      const anchors = [...node.querySelectorAll<HTMLElement>("[data-word]")].map(word => {
        const rect = word.getBoundingClientRect();
        return rect.left + rect.width * .5 - area.left;
      });
      const scale = Math.min(2, window.devicePixelRatio || 1);
      surface.width = Math.round(bounds.width * scale);
      surface.height = Math.round(bounds.height * scale);
      ctx.setTransform(scale, 0, 0, scale, 0, 0);
      return { bounds, anchors };
    };
    function play(animate: boolean) {
      cancelAnimationFrame(frame);
      const { bounds, anchors } = measured();
      const start = performance.now();
      function draw(now: number) {
        const t = !animate || reduced.matches ? 1 : Math.min(1, (now - start) / 650);
        ctx!.clearRect(0, 0, bounds.width, bounds.height);
        anchors.forEach((x, i) => {
          if (step === 0 && i !== query) return;
          const masked = step >= 2 && i > query;
          const origin = anchors[query];
          const target = bounds.height - 8;
          const bend = bounds.height * .6;
          ctx!.beginPath();
          ctx!.moveTo(origin, 6);
          ctx!.bezierCurveTo(origin, bend, x, bend * .62, x, target);
          ctx!.strokeStyle = masked ? "#74727b" : step === 0 ? "#ffdb86" : step === 3 ? "#91ebbb" : "#71c9fc";
          ctx!.globalAlpha = masked ? .48 : .22 + .76 * t;
          ctx!.lineWidth = step >= 2 ? Math.max(1, weights[i] * 8) : 1.8;
          ctx!.setLineDash(masked ? [4, 6] : []);
          ctx!.stroke();
          ctx!.setLineDash([]);
          if (t < 1 && !masked) {
            const travel = step === 3 ? 1 - t : t;
            const u = 1 - travel;
            const px = u ** 3 * origin + 3 * u ** 2 * travel * origin + 3 * u * travel ** 2 * x + travel ** 3 * x;
            const py = u ** 3 * 6 + 3 * u ** 2 * travel * bend + 3 * u * travel ** 2 * bend * .62 + travel ** 3 * target;
            ctx!.beginPath();
            ctx!.arc(px, py, 3.2, 0, Math.PI * 2);
            ctx!.fillStyle = ctx!.strokeStyle;
            ctx!.fill();
          }
        });
        ctx!.globalAlpha = 1;
        if (t < 1) frame = requestAnimationFrame(draw);
      }
      draw(start);
    }
    // Ignore the observer's initial notification so the first transition can play.
    let first = true;
    const resize = new ResizeObserver(() => {
      if (first) first = false;
      else play(false);
    });
    resize.observe(node);
    play(true);
    return () => { resize.disconnect(); cancelAnimationFrame(frame); };
  }, [query, step]); // Weights are a deterministic function of query.

  return <section className="attention-lesson" aria-label="Interactive attention lesson">
    <div className="attention-intro">
      <p className="font-mono text-xs text-muted-foreground">Transformer math · single head</p>
      <h1 className="text-4xl tracking-tight text-title sm:text-6xl">How attention mixes tokens</h1>
      <p className="text-base text-muted-foreground">Follow the math for one word. Select a different word to see which positions it can use.</p>
    </div>
    <div className="attention-stage rounded-xl bg-panel">
      <div className="attention-phase">
        <div>
          <h2 className="text-xl tracking-tight text-title sm:text-2xl">{phase.title}</h2>
          <p className="mt-1 text-sm text-muted-foreground">{phase.description}</p>
        </div>
        <div className="attention-formula" aria-label="Current formula">{phase.formula}</div>
      </div>
      <div ref={panel} className="attention-diagram">
        <div className="attention-grid">
          {tokens.map((token, i) => <div data-word className="min-w-0 text-center" key={token}>
            <Button className="attention-word w-full text-sm sm:text-xl" variant="outline"
              aria-pressed={i === query} onClick={() => setQuery(i)}>{token}</Button>
            <span className="attention-role">{i === query ? "Query" : `Position ${i + 1}`}</span>
          </div>)}
        </div>
        <canvas aria-hidden="true" ref={canvas} className="attention-arcs" />
        <div className="attention-grid">
          {tokens.map((token, i) => <div className="attention-value rounded-lg" key={token} data-masked={step >= 2 && i > query}>
            <span className="attention-result">{step === 0 ? (i === query ? "q" : "·")
              : step === 1 ? format(scores[i]) : `${(weights[i] * 100).toFixed(1)}%`}</span>
            <span className="attention-role">{step === 0 ? (i === query ? vector(queries[query]) : " ")
              : step === 1 ? `k = ${vector(keys[i])}` : i > query ? "Masked" : step === 2 ? "Weight" : vector(contributions[i])}</span>
            {step >= 2 && <div className="attention-meter" style={{ "--weight": weights[i] } as CSSProperties} aria-hidden="true" />}
          </div>)}
        </div>
      </div>
      <div className="attention-output" role="status">
        {step === 3 ? <><span>Output for “{tokens[query]}”</span><strong>{vector(output)}</strong></>
          : <span>{step === 2 ? "Total attention weight = 1" : step === 1 ? `Query for “${tokens[query]}” = ${vector(queries[query])}` : "Two dimensions per vector in this toy example"}</span>}
      </div>
    </div>
    <div className="attention-navigation">
      <div className="flex flex-wrap gap-2" aria-label="Lesson steps">
        {["Query", "Scores", "Weights", "Mix"].map((label, index) =>
          <Button key={label} size="sm" variant={step === index ? "default" : "outline"}
            aria-current={step === index ? "step" : undefined} onClick={() => setStep(index)}>{label}</Button>)}
      </div>
      <Button variant="outline" onClick={() => setStep((step + 1) % steps.length)}>
        {step === steps.length - 1 ? "Start again" : "Next step →"}
      </Button>
    </div>
    <p className="text-xs text-muted-foreground">These scores are computed from fixed toy vectors. Weights and sums use full precision.</p>
  </section>;
}
