import {useLayoutEffect, useRef, useState, type CSSProperties} from 'react';
import {addHyphenation, breakLines, getLineText, prepare, type Prepared} from 'fast-justify';
import {hyphenate} from 'fast-justify/english';

type SetLine = {text: string; wordSpacing: number; startHang: number};

let canvas: HTMLCanvasElement | undefined;

/** Text width in the element's own font, measured on a canvas. */
function measurer(el: HTMLElement) {
  canvas ??= document.createElement('canvas');
  const ctx = canvas.getContext('2d');
  if (!ctx) return undefined;
  const cs = getComputedStyle(el);
  ctx.font = `${cs.fontStyle} ${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
  return (text: string) => ctx.measureText(text).width;
}

/**
 * A paragraph justified with fast-justify (Knuth-Plass line breaking and English hyphenation), so the right edge is
 * flush on narrow screens without the rivers a browser's own justification leaves. Word spacing only, and no hanging
 * punctuation: in a mono face a hung cell reads as overflow. Re-sets on resize and once the fonts load. Screen
 * readers get the plain text; the set lines are hidden from them.
 */
export function Justified({text, className, as: Tag = 'p'}: {text: string; className?: string; as?: 'p' | 'span'}) {
  const ref = useRef<HTMLElement>(null);
  const [lines, setLines] = useState<SetLine[] | null>(null);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    let prepared: Prepared | undefined;
    let lastWidth = -1;

    const set = () => {
      const cs = getComputedStyle(el);
      const width = el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
      if (width <= 0 || width === lastWidth) return;
      lastWidth = width;
      if (!prepared) {
        const measure = measurer(el);
        if (!measure) return;
        prepared = addHyphenation(prepare(text, measure), hyphenate, measure);
      }
      const {lines: out} = breakLines(prepared, width, {letterSpacing: 0, hangPunctuation: 0, hangQuotes: 0});
      setLines(out.map((line) => ({
        text: getLineText(prepared!, line),
        wordSpacing: line.wordSpacing,
        startHang: line.startHang,
      })));
    };

    const ro = new ResizeObserver(set);
    ro.observe(el);
    let live = true;
    void document.fonts.ready.then(() => {
      if (!live) return;
      prepared = undefined;
      lastWidth = -1;
      set();
    });
    return () => {
      live = false;
      ro.disconnect();
    };
  }, [text]);

  return (
    <Tag ref={ref as never} className={`${className ?? ''} ${Tag === 'span' ? 'block w-full' : ''} [font-variant-ligatures:none]`}>
      {lines ? (
        <>
          <span className="sr-only">{text}</span>
          <span aria-hidden="true">
            {lines.map((line, i) => (
              <span
                key={i}
                className="block whitespace-nowrap [word-spacing:var(--ws)] [margin-inline-start:var(--hang)]"
                style={{
                  '--ws': `${line.wordSpacing}px`,
                  '--hang': `${-line.startHang}px`,
                } as CSSProperties}
              >
                {line.text}
              </span>
            ))}
          </span>
        </>
      ) : text}
    </Tag>
  );
}
