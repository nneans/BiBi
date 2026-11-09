// The framework figure (BiBi_Framework.pdf), redrawn and played for one review: ① the review is typed in,
// ② Kiwi cuts it into sentences that drop into the numbered rows, ③ each sentence travels into KcELECTRA + LoRA
// and the two heads fill the 속성/감성 table, ④ KURE places it among the product's own sentences, ⑤ the table
// rows join their points by number, ⑥ the point's BERTopic group lights up with its name.
// Same layout, boxes and colours as the figure; the figure stays light in dark mode, like a printed figure.
import { useEffect, useMemo, useRef, useState } from "react";
import type { Trace, TraceUnit } from "./types";

const W = 1560;
const H = 724;

const ROW_FILL = ["#FBE3D6", "#E2EFDA", "#DDEBF7", "#EDE1F5", "#FFF2CC", "#E7E6E6"];
const ROW_INK = ["#E8713A", "#4FA04A", "#3A7CC2", "#9256C2", "#BF9000", "#7F7F7F"];
const fillOf = (i: number) => ROW_FILL[i % ROW_FILL.length];
const inkOf = (i: number) => ROW_INK[i % ROW_INK.length];
const INK = "#1F2328";
const PANEL = "#F2F2F2";
const ACTIVE = "#0E716B";
const SENT: Record<string, string> = {
  POS: "긍정",
  NEG: "부정",
  NEUTRAL: "중립",
  NONE: "평가 없음",
  MIXED: "혼합",
  REVIEW: "판단 보류",
};

// panels and boxes, in figure coordinates
const L = { x: 38, y: 205, w: 327, h: 440 };
const R1 = { x: 52, y: 258, w: 298, h: 122 };
const R2 = { x: 52, y: 438, w: 298, h: 192 };
const P3 = { x: 447, y: 36, w: 1086, h: 288 };
const K = { x: 470, y: 88, w: 272, h: 182 };
const LORA = { x: 494, y: 194, w: 224, h: 50 };
const H1 = { x: 858, y: 90, w: 258, h: 84 };
const H2 = { x: 858, y: 184, w: 258, h: 86 };
const TB = { x: 1232, y: 88, w: 278, h: 182 };
const P4 = { x: 443, y: 344, w: 332, h: 300 };
const P5 = { x: 822, y: 344, w: 330, h: 300 };
const P6 = { x: 1200, y: 344, w: 332, h: 300 };
const KURE = { x: 460, y: 398, w: 108, h: 42 };
const MAP = { dy: 456, w: 286, h: 164 };
const mapX = (panel: typeof P4) => panel.x + (panel.w - MAP.w) / 2;
const at = (panel: typeof P4, x: number, y: number) => ({
  x: mapX(panel) + x * MAP.w,
  y: MAP.dy + y * MAP.h,
});

const clamp01 = (v: number) => Math.min(1, Math.max(0, v));
const ease = (p: number) => (p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2);
/** eased progress of a step starting at a and lasting d */
const step = (t: number, a: number, d: number) => ease(clamp01((t - a) / d));
const cut = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

type Pt = { x: number; y: number };
/** point at fraction p along a polyline */
function along(pts: Pt[], p: number): Pt {
  const seg = pts.slice(1).map((b, i) => Math.hypot(b.x - pts[i].x, b.y - pts[i].y));
  let left = seg.reduce((a, b) => a + b, 0) * clamp01(p);
  for (let i = 0; i < seg.length; i++) {
    if (left <= seg[i] || i === seg.length - 1) {
      const f = seg[i] ? Math.min(1, left / seg[i]) : 1;
      return {
        x: pts[i].x + (pts[i + 1].x - pts[i].x) * f,
        y: pts[i].y + (pts[i + 1].y - pts[i].y) * f,
      };
    }
    left -= seg[i];
  }
  return pts[pts.length - 1];
}

/** When each stage (and each sentence inside it) runs, in seconds at speed 1. Deliberately slow. */
export function plan(n: number) {
  const m = Math.max(n, 1);
  const s2 = 3.2;
  const chips2 = s2 + 1.2;
  const s3 = chips2 + (m - 1) * 0.7 + 1.6 + 0.8;
  const each3 = 2.2;
  const s4 = s3 + (m - 1) * each3 + 4.2 + 0.8;
  const each4 = 1.5;
  const s5 = s4 + (m - 1) * each4 + 3.2 + 0.8;
  const each5 = 1.0;
  const s6 = s5 + 1.0 + (m - 1) * each5 + 2.0 + 0.8;
  const each6 = 1.0;
  const end = s6 + 1.6 + (m - 1) * each6 + 0.8 + 2.0;
  return { s2, chips2, s3, each3, s4, each4, s5, each5, s6, each6, end, starts: [0, s2, s3, s4, s5, s6] };
}

export const stageAt = (t: number, starts: number[]) =>
  starts.reduce((acc, s, i) => (t >= s ? i : acc), 0);

function rowsOf(n: number, top: number, span: number, maxH: number, gap: number) {
  const m = Math.max(n, 1);
  const h = Math.min(maxH, (span - gap * (m - 1)) / m);
  return Array.from({ length: m }, (_, i) => ({ y: top + i * (h + gap), h }));
}

/** a box of HTML text inside the figure (wraps, ellipsis) */
function Html({
  x,
  y,
  w,
  h,
  children,
  className = "",
  style,
}: {
  x: number;
  y: number;
  w: number;
  h: number;
  children: React.ReactNode;
  className?: string;
  style?: React.CSSProperties;
}) {
  return (
    <foreignObject x={x} y={y} width={w} height={h}>
      <div
        className={`flex h-full w-full items-center ${className}`}
        style={{ color: INK, lineHeight: 1.35, ...style }}
      >
        {children}
      </div>
    </foreignObject>
  );
}

function Chip({ p, text, i, small = false }: { p: Pt; text: string; i: number; small?: boolean }) {
  const label = small ? `${i + 1}` : `${i + 1}  ${cut(text, 13)}`;
  const w = small ? 26 : Math.min(250, 24 + label.length * 14);
  const h = small ? 26 : 32;
  return (
    <g transform={`translate(${p.x - w / 2} ${p.y - h / 2})`} style={{ filter: "drop-shadow(0 2px 3px rgb(0 0 0 / .18))" }}>
      <rect width={w} height={h} rx={small ? 13 : 8} fill={fillOf(i)} stroke={inkOf(i)} strokeWidth={1.6} />
      <text x={w / 2} y={h / 2 + 5.5} textAnchor="middle" fontSize={small ? 14 : 15} fontWeight={600} fill={INK}>
        {label}
      </text>
    </g>
  );
}

function NeuralNet({ x, y }: { x: number; y: number }) {
  const layers = [5, 6, 6, 4, 2];
  const nodes = layers.map((k, li) =>
    Array.from({ length: k }, (_, j) => ({ x: x + li * 40, y: y + 24 + (j - (k - 1) / 2) * 9 })),
  );
  return (
    <g opacity={0.75}>
      {nodes.slice(1).map((layer, li) =>
        layer.map((b, j) =>
          nodes[li].map((a, k) => (
            <line key={`${li}-${j}-${k}`} x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke="#555" strokeWidth={0.5} />
          )),
        ),
      )}
      {nodes.flat().map((n, k) => (
        <circle key={k} cx={n.x} cy={n.y} r={3.2} fill="#fff" stroke="#444" strokeWidth={0.9} />
      ))}
    </g>
  );
}

/** grey dots of the product's sentences, drawn once per map */
function useDots(trace: Trace | null, panel: typeof P4, fill: string, r = 2.3) {
  return useMemo(
    () =>
      (trace?.map?.points ?? []).map(([x, y], k) => {
        const p = at(panel, x, y);
        return <circle key={k} cx={p.x} cy={p.y} r={r} fill={fill} />;
      }),
    [trace, panel, fill, r],
  );
}

export default function Framework({
  trace,
  t,
  overlay,
}: {
  trace: Trace | null;
  t: number;
  overlay?: string | null;
}) {
  const units: TraceUnit[] = trace?.units ?? [];
  const n = units.length;
  const live = n > 0;
  const pl = plan(n);
  const stage = live ? stageAt(t, pl.starts) : -1;

  const rows2 = rowsOf(n || 2, R2.y + 14, R2.h - 26, 46, 10);
  const rows3 = rowsOf(n || 2, TB.y + 58, TB.h - 68, 46, 8);
  const rows5H = 30;
  const box5 = { x: 906, y: 380, w: 236, h: 10 + Math.max(n, 1) * (rows5H + 4) };

  const dots4 = useDots(trace, P4, "#8E9AA6");
  const dots5 = useDots(trace, P5, "#B9C1C9");
  const dots6 = useDots(trace, P6, "#C3CAD1");

  // ⑥: dots of each sentence's matched bucket (aspect|label) tinted, its group strong
  const tint6 = useMemo(() => {
    if (!trace?.map) return [];
    const out: React.ReactNode[] = [];
    units.forEach((u, i) => {
      const g = u.opinions.find((o) => o.group)?.group;
      if (!g) return;
      const bucket = g.key.split("|").slice(0, 2).join("|") + "|";
      trace.map!.points.forEach(([x, y, k], j) => {
        if (k.startsWith(bucket) && k !== g.key) {
          const p = at(P6, x, y);
          out.push(<circle key={`b${i}-${j}`} cx={p.x} cy={p.y} r={2.4} fill={inkOf(i)} opacity={0.35} />);
        }
      });
      g.points.forEach(([x, y], j) => {
        const p = at(P6, x, y);
        out.push(<circle key={`g${i}-${j}`} cx={p.x} cy={p.y} r={3} fill={inkOf(i)} />);
      });
    });
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [trace]);

  const rowMid = (i: number) => rows2[i].y + rows2[i].h / 2;
  const pos = (u: TraceUnit, panel: typeof P4) => (u.position ? at(panel, u.position.x, u.position.y) : null);

  // ① typing, ② cut marks
  const typed = live ? Math.round(trace!.text.length * step(t, 0.3, 2.4)) : 0;
  const cutIn = step(t, pl.s2, 1.0);

  const panelStroke = (k: number) => (stage === k ? ACTIVE : INK);
  const panelWidth = (k: number) => (stage === k ? 3.5 : 1.8);

  // ---- ① review with the cut ----
  const review = () => {
    if (!live) return <span className="text-gray-400">{overlay ? "" : "리뷰를 넣고 분석을 눌러 주세요"}</span>;
    if (t < pl.s2)
      return (
        <span>
          “{trace!.text.slice(0, typed)}
          {typed < trace!.text.length && <span className="animate-pulse">▍</span>}
          {typed >= trace!.text.length && "”"}
        </span>
      );
    const parts: React.ReactNode[] = ["“"];
    let pos0 = 0;
    units.forEach((u, i) => {
      if (u.start > pos0) parts.push(trace!.text.slice(pos0, u.start));
      if (i > 0)
        parts.push(
          <span
            key={`c${i}`}
            style={{ color: "#C00000", opacity: cutIn, fontWeight: 700, margin: "0 2px" }}
          >
            ✂
          </span>,
        );
      parts.push(
        <span
          key={`u${i}`}
          style={{
            backgroundColor: `color-mix(in srgb, ${fillOf(i)} ${Math.round(cutIn * 100)}%, transparent)`,
            boxShadow: cutIn > 0.5 ? `inset 0 -2px 0 ${inkOf(i)}` : undefined,
            borderRadius: 4,
            padding: "0 2px",
          }}
        >
          <sup style={{ color: inkOf(i), fontWeight: 700, opacity: cutIn, marginRight: 2 }}>{i + 1}</sup>
          {trace!.text.slice(u.start, u.end)}
        </span>,
      );
      pos0 = u.end;
    });
    if (pos0 < trace!.text.length) parts.push(trace!.text.slice(pos0));
    parts.push("”");
    return <span>{parts}</span>;
  };

  // ---- moving pieces ----
  const movers: React.ReactNode[] = [];
  if (live) {
    units.forEach((u, i) => {
      // ② a cut piece drops into its row
      const a2 = pl.chips2 + i * 0.7;
      const p2 = step(t, a2, 1.6);
      if (p2 > 0 && p2 < 1)
        movers.push(
          <Chip key={`m2${i}`} i={i} text={u.text} p={along([{ x: 201, y: 330 }, { x: 201, y: 400 }, { x: 222, y: rowMid(i) }], p2)} />,
        );
      // ③ into KcELECTRA + LoRA, then the two heads, then the table
      const a3 = pl.s3 + i * pl.each3;
      const toK = step(t, a3, 1.4);
      if (toK > 0 && toK < 1)
        movers.push(
          <Chip
            key={`m3${i}`}
            i={i}
            text={u.text}
            p={along(
              [
                { x: 300, y: rowMid(i) },
                { x: 410, y: rowMid(i) },
                { x: 410, y: 180 },
                { x: 470, y: 180 },
                { x: 606, y: 158 },
              ],
              toK,
            )}
          />,
        );
      const toH = step(t, a3 + 1.8, 0.8);
      if (toH > 0 && toH < 1)
        for (const hy of [132, 228])
          movers.push(
            <Chip
              key={`m3h${i}-${hy}`}
              i={i}
              text=""
              small
              p={along([{ x: 742, y: 180 }, { x: 800, y: 180 }, { x: 800, y: hy }, { x: 900, y: hy }], toH)}
            />,
          );
      const toT = step(t, a3 + 2.8, 0.8);
      if (toT > 0 && toT < 1)
        movers.push(
          <Chip
            key={`m3t${i}`}
            i={i}
            text=""
            small
            p={along(
              [
                { x: 1116, y: 180 },
                { x: 1172, y: 180 },
                { x: 1200, y: rows3[i].y + rows3[i].h / 2 },
                { x: 1258, y: rows3[i].y + rows3[i].h / 2 },
              ],
              toT,
            )}
          />,
        );
      // ④ into KURE, then onto the map
      const a4 = pl.s4 + i * pl.each4;
      const toKure = step(t, a4, 1.3);
      if (toKure > 0 && toKure < 1)
        movers.push(
          <Chip
            key={`m4${i}`}
            i={i}
            text={u.text}
            p={along([{ x: 300, y: rowMid(i) }, { x: 410, y: rowMid(i) }, { x: 410, y: 419 }, { x: 500, y: 419 }], toKure)}
          />,
        );
      const p4 = pos(u, P4);
      const drop = step(t, a4 + 1.4, 1.1);
      if (p4 && drop > 0 && drop < 1)
        movers.push(<Chip key={`m4d${i}`} i={i} text="" small p={along([{ x: 514, y: 440 }, p4], drop)} />);
      // ⑤ the table row comes down to ⑤
      const a5 = pl.s5 + 1.0 + i * pl.each5;
      const p5 = step(t, a5, 1.2);
      if (p5 > 0 && p5 < 1)
        movers.push(
          <Chip
            key={`m5${i}`}
            i={i}
            text=""
            small
            p={along(
              [
                { x: 1370, y: 270 },
                { x: 1370, y: 330 },
                { x: 1095, y: 330 },
                { x: 1095, y: box5.y + 5 + i * (rows5H + 4) + rows5H / 2 },
              ],
              p5,
            )}
          />,
        );
    });
  }

  const shown = (a: number, d = 0.4) => (live ? step(t, a, d) : 0);

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="block h-auto w-full min-w-[900px] select-none" role="img" aria-label="제안 프레임워크를 따라 리뷰가 분석되는 과정">
      <defs>
        <marker id="fw-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0,0 L10,5 L0,10 z" fill={INK} />
        </marker>
        {ROW_INK.map((c, i) => (
          <marker key={i} id={`fw-arrow-${i}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
            <path d="M0,0 L10,5 L0,10 z" fill={c} />
          </marker>
        ))}
      </defs>
      <rect x={0} y={0} width={W} height={H} rx={14} fill="#DDE9F5" />

      {/* database + 사후학습 */}
      <g>
        <path d="M40,52 v105 a162,22 0 0 0 324,0 v-105" fill="#fff" stroke={INK} strokeWidth={1.8} />
        <ellipse cx={202} cy={52} rx={162} ry={22} fill="#fff" stroke={INK} strokeWidth={1.8} />
        <text x={202} y={112} textAnchor="middle" fontSize={21} fontWeight={600} fill={INK}>비비 수산</text>
        <text x={202} y={140} textAnchor="middle" fontSize={21} fontWeight={600} fill={INK}>식품 리뷰</text>
        <path d="M364,116 H420 V14 H612 V86" fill="none" stroke={INK} strokeWidth={1.6} strokeDasharray="7 5" markerEnd="url(#fw-arrow)" />
        <text x={412} y={30} textAnchor="end" fontSize={18} fontWeight={600} fill={INK}>사후학습</text>
      </g>

      {/* ①② */}
      <rect x={L.x} y={L.y} width={L.w} height={L.h} fill={PANEL} stroke={INK} strokeWidth={1.8} />
      <text x={52} y={244} fontSize={20} fontWeight={700} fill={INK}>① 리뷰 입력</text>
      <rect x={R1.x} y={R1.y} width={R1.w} height={R1.h} fill="#fff" stroke={panelStroke(0)} strokeWidth={panelWidth(0) + 0.6} />
      <Html x={R1.x + 10} y={R1.y + 6} w={R1.w - 20} h={R1.h - 12} className="justify-center text-center" style={{ fontSize: 17, fontWeight: 600 }}>
        {review()}
      </Html>
      <line x1={201} y1={R1.y + R1.h} x2={201} y2={R2.y - 4} stroke={INK} strokeWidth={1.6} markerEnd="url(#fw-arrow)" />
      <text x={52} y={426} fontSize={20} fontWeight={700} fill={INK}>② Kiwi 분절</text>
      <rect x={R2.x} y={R2.y} width={R2.w} height={R2.h} fill="#fff" stroke={panelStroke(1)} strokeWidth={panelWidth(1)} />
      {rows2.map((r, i) => {
        const filled = live && i < n ? shown(pl.chips2 + i * 0.7 + 1.5, 0.3) : 0;
        return (
          <g key={`r2${i}`}>
            <rect x={62} y={r.y} width={34} height={r.h} fill={filled ? fillOf(i) : "#fff"} stroke={INK} strokeWidth={1.2} strokeDasharray={filled ? undefined : "4 3"} />
            <rect x={104} y={r.y} width={238} height={r.h} fill={filled ? fillOf(i) : "#fff"} stroke={INK} strokeWidth={1.2} strokeDasharray={filled ? undefined : "4 3"} />
            {filled > 0 && (
              <>
                <text x={79} y={r.y + r.h / 2 + 6} textAnchor="middle" fontSize={17} fontWeight={600} fill={INK} opacity={filled}>{i + 1}</text>
                <Html x={110} y={r.y} w={228} h={r.h} style={{ fontSize: 15, fontWeight: 600, opacity: filled }}>
                  <span className="line-clamp-2">“{units[i].text}”</span>
                </Html>
              </>
            )}
          </g>
        );
      })}
      <path d="M342,534 H410 V180 H466" fill="none" stroke={INK} strokeWidth={1.6} markerEnd="url(#fw-arrow)" />
      <path d="M410,419 H456" fill="none" stroke={INK} strokeWidth={1.6} markerEnd="url(#fw-arrow)" />

      {/* ③ */}
      <rect x={P3.x} y={P3.y} width={P3.w} height={P3.h} fill={PANEL} stroke={panelStroke(2)} strokeWidth={panelWidth(2)} />
      <text x={462} y={64} fontSize={20} fontWeight={700} fill={INK}>③ 속성·감성 분류</text>
      {(() => {
        // KcELECTRA lights while a sentence is inside it
        const busy = live && units.some((_, i) => {
          const a = pl.s3 + i * pl.each3;
          return t >= a + 1.2 && t <= a + 2.4;
        });
        const heads = live && units.some((_, i) => {
          const a = pl.s3 + i * pl.each3;
          return t >= a + 2.4 && t <= a + 3.0;
        });
        return (
          <>
            <rect x={K.x} y={K.y} width={K.w} height={K.h} fill="#DAE8F5" stroke={busy ? ACTIVE : INK} strokeWidth={busy ? 3.5 : 1.8} />
            <text x={722} y={116} textAnchor="middle" fontSize={22}>❄️</text>
            <text x={K.x + K.w / 2} y={160} textAnchor="middle" fontSize={28} fontStyle="italic" fontWeight={600} fill={INK}>KcELECTRA</text>
            <rect x={LORA.x} y={LORA.y} width={LORA.w} height={LORA.h} fill="#fff" stroke={busy ? ACTIVE : INK} strokeWidth={busy ? 3 : 1.6} />
            <text x={590} y={227} textAnchor="middle" fontSize={24} fontStyle="italic" fontWeight={600} fill={INK}>LoRA</text>
            <text x={702} y={228} textAnchor="middle" fontSize={20}>🔥</text>
            <path d="M742,180 H800 V132 H854 M800,180 V228 H854" fill="none" stroke={INK} strokeWidth={1.6} />
            <path d="M846,132 H854" stroke={INK} markerEnd="url(#fw-arrow)" />
            <path d="M846,228 H854" stroke={INK} markerEnd="url(#fw-arrow)" />
            <rect x={H1.x} y={H1.y} width={H1.w} height={H1.h} fill={ROW_FILL[0]} stroke={heads ? ACTIVE : INK} strokeWidth={heads ? 3 : 1.6} />
            <text x={H1.x + H1.w / 2} y={H1.y + 22} textAnchor="middle" fontSize={16} fontWeight={600} fill={INK}>속성 분류 Head</text>
            <text x={H1.x + H1.w - 14} y={H1.y + 22} textAnchor="middle" fontSize={16}>🔥</text>
            <NeuralNet x={H1.x + 48} y={H1.y + 30} />
            <rect x={H2.x} y={H2.y} width={H2.w} height={H2.h} fill={ROW_FILL[1]} stroke={heads ? ACTIVE : INK} strokeWidth={heads ? 3 : 1.6} />
            <text x={H2.x + H2.w / 2} y={H2.y + 22} textAnchor="middle" fontSize={16} fontWeight={600} fill={INK}>감성 분류 Head</text>
            <text x={H2.x + H2.w - 14} y={H2.y + 22} textAnchor="middle" fontSize={16}>🔥</text>
            <NeuralNet x={H2.x + 48} y={H2.y + 31} />
            <path d="M1116,132 H1172 V228 H1116 M1172,180 H1228" fill="none" stroke={INK} strokeWidth={1.6} />
            <path d="M1220,180 H1228" stroke={INK} markerEnd="url(#fw-arrow)" />
          </>
        );
      })()}
      <rect x={TB.x} y={TB.y} width={TB.w} height={TB.h} fill="#fff" stroke={INK} strokeWidth={1.6} />
      <rect x={1290} y={TB.y + 10} width={208} height={40} fill="#EFEFEF" />
      <text x={1342} y={TB.y + 37} textAnchor="middle" fontSize={17} fontWeight={600} fill={INK}>속성</text>
      <text x={1448} y={TB.y + 37} textAnchor="middle" fontSize={17} fontWeight={600} fill={INK}>감성</text>
      {rows3.map((r, i) => {
        const u = units[i];
        const a = pl.s3 + i * pl.each3 + 3.5;
        const o = u?.opinions[0];
        const asp = live && u ? shown(a) : 0;
        const sen = live && u ? shown(a + 0.45) : 0;
        return (
          <g key={`r3${i}`}>
            <rect x={1242} y={r.y} width={38} height={r.h} fill={asp ? fillOf(i) : "#fff"} stroke={INK} strokeWidth={1.2} />
            <rect x={1292} y={r.y} width={100} height={r.h} fill={asp ? fillOf(i) : "#fff"} stroke={INK} strokeWidth={1.2} />
            <rect x={1400} y={r.y} width={98} height={r.h} fill={sen ? fillOf(i) : "#fff"} stroke={INK} strokeWidth={1.2} />
            {asp > 0 && (
              <>
                <text x={1261} y={r.y + r.h / 2 + 6} textAnchor="middle" fontSize={16} fontWeight={600} opacity={asp}>{i + 1}</text>
                <Html x={1294} y={r.y} w={96} h={r.h} className="justify-center text-center" style={{ fontSize: o && o.name.length > 5 ? 12.5 : 15, fontWeight: 600, opacity: asp }}>
                  <span>
                    {o ? o.name : "속성 없음"}
                    {u.opinions.length > 1 && <span style={{ color: inkOf(i) }}>{` +${u.opinions.length - 1}`}</span>}
                  </span>
                </Html>
              </>
            )}
            {sen > 0 && (
              <text x={1449} y={r.y + r.h / 2 + 6} textAnchor="middle" fontSize={16} fontWeight={600} opacity={sen}>
                {o ? SENT[o.sentiment] : "–"}
              </text>
            )}
          </g>
        );
      })}
      <path d="M1370,270 V330 H1095 V374" fill="none" stroke={INK} strokeWidth={1.6} markerEnd="url(#fw-arrow)" />

      {/* ④ */}
      <rect x={P4.x} y={P4.y} width={P4.w} height={P4.h} fill="#fff" stroke={panelStroke(3)} strokeWidth={panelWidth(3)} />
      <text x={458} y={378} fontSize={20} fontWeight={700} fill={INK}>④ 의미 기반 문장 임베딩</text>
      <ellipse cx={P4.x + P4.w / 2} cy={MAP.dy + MAP.h / 2} rx={MAP.w / 2 + 14} ry={MAP.h / 2 + 14} fill="#EDEDED" />
      <g>{dots4}</g>
      <rect x={KURE.x} y={KURE.y} width={KURE.w} height={KURE.h} fill="#fff" stroke={INK} strokeWidth={1.6} />
      <text x={KURE.x + KURE.w / 2} y={KURE.y + 30} textAnchor="middle" fontSize={25} fontWeight={600} fill={INK}>KURE</text>
      {live &&
        units.map((u, i) => {
          const p = pos(u, P4);
          const a = pl.s4 + i * pl.each4 + 2.5;
          const v = shown(a, 0.3);
          if (!p || !v) return null;
          const ring = step(t, a, 1.0);
          return (
            <g key={`p4${i}`} opacity={v}>
              <circle cx={p.x} cy={p.y} r={8 + ring * 18} fill="none" stroke={inkOf(i)} strokeWidth={2} opacity={1 - ring} />
              <circle cx={p.x} cy={p.y} r={8} fill={inkOf(i)} stroke="#fff" strokeWidth={2} />
              <text x={p.x + 11} y={p.y - 9} fontSize={17} fontWeight={700} fill={inkOf(i)}>{i + 1}</text>
            </g>
          );
        })}
      <path d="M775,494 H818" stroke={INK} strokeWidth={1.6} markerEnd="url(#fw-arrow)" />

      {/* ⑤ */}
      <rect x={P5.x} y={P5.y} width={P5.w} height={P5.h} fill="#fff" stroke={panelStroke(4)} strokeWidth={panelWidth(4)} />
      <text x={836} y={378} fontSize={20} fontWeight={700} fill={INK}>⑤ 문장별 분석 정보 통합</text>
      <ellipse cx={P5.x + P5.w / 2} cy={MAP.dy + MAP.h / 2} rx={MAP.w / 2 + 14} ry={MAP.h / 2 + 14} fill="#EDEDED" />
      <g>{dots5}</g>
      {live &&
        units.map((u, i) => {
          const p = pos(u, P5);
          const v = shown(pl.s5, 0.5);
          return p && v ? <circle key={`p5${i}`} cx={p.x} cy={p.y} r={8} fill={inkOf(i)} stroke="#fff" strokeWidth={2} opacity={v} /> : null;
        })}
      <rect x={box5.x} y={box5.y} width={box5.w} height={box5.h} fill="#fff" stroke={INK} strokeWidth={1.4} opacity={live ? shown(pl.s5, 0.6) : 0.0} />
      {live &&
        units.map((u, i) => {
          const a = pl.s5 + 1.0 + i * pl.each5 + 1.2;
          const v = shown(a, 0.3);
          if (!v) return null;
          const o = u.opinions[0];
          const y = box5.y + 5 + i * (rows5H + 4);
          const p = pos(u, P5);
          const arrow = step(t, a + 0.3, 0.9);
          const sx = p ? Math.min(Math.max(p.x, box5.x + 20), box5.x + box5.w - 20) : 0;
          const sy = box5.y + box5.h;
          return (
            <g key={`r5${i}`}>
              <rect x={box5.x + 6} y={y} width={box5.w - 12} height={rows5H} fill={fillOf(i)} opacity={v} />
              <text x={box5.x + box5.w / 2} y={y + 21} textAnchor="middle" fontSize={15} fontWeight={600} fill={INK} opacity={v}>
                {o ? `${i + 1} | ${cut(o.name, 7)} | ${SENT[o.sentiment]}` : `${i + 1} | 속성 없음`}
              </text>
              {p && arrow > 0 && (
                <line
                  x1={sx}
                  y1={sy}
                  x2={sx + (p.x - sx) * arrow}
                  y2={sy + (p.y - 8 - sy) * arrow}
                  stroke={inkOf(i)}
                  strokeWidth={2}
                  strokeDasharray="6 4"
                  markerEnd={arrow > 0.9 ? `url(#fw-arrow-${i % ROW_INK.length})` : undefined}
                />
              )}
            </g>
          );
        })}
      <path d="M1152,494 H1196" stroke={INK} strokeWidth={1.6} markerEnd="url(#fw-arrow)" />

      {/* ⑥ */}
      <rect x={P6.x} y={P6.y} width={P6.w} height={P6.h} fill="#fff" stroke={panelStroke(5)} strokeWidth={panelWidth(5)} />
      <text x={1214} y={378} fontSize={20} fontWeight={700} fill={INK}>⑥ 속성·감성별 세부 의견 군집화</text>
      <text x={1214} y={402} fontSize={18} fontWeight={600} fill={INK}>(BERTopic)</text>
      <ellipse cx={P6.x + P6.w / 2} cy={MAP.dy + MAP.h / 2} rx={MAP.w / 2 + 14} ry={MAP.h / 2 + 14} fill="#EDEDED" />
      <g>{dots6}</g>
      <g opacity={live ? shown(pl.s6, 1.6) : 0}>{tint6}</g>
      {live &&
        units.map((u, i) => {
          const p = pos(u, P6);
          const v = shown(pl.s6, 0.6);
          return p && v ? <circle key={`p6${i}`} cx={p.x} cy={p.y} r={8} fill={inkOf(i)} stroke="#fff" strokeWidth={2.5} opacity={v} /> : null;
        })}
      {live &&
        units.map((u, i) => {
          const o = u.opinions.find((x) => x.group);
          const g = o?.group;
          const v = shown(pl.s6 + 1.6 + i * pl.each6, 0.8);
          const p = pos(u, P6);
          if (!g || !v || !p) return null;
          const cx = g.points.length ? g.points.reduce((s, q) => s + q[0], 0) / g.points.length : u.position!.x;
          const cy = g.points.length ? g.points.reduce((s, q) => s + q[1], 0) / g.points.length : u.position!.y;
          const c = at(P6, cx, cy);
          const w = 148;
          const h = 62;
          const bx = Math.min(Math.max(c.x - w / 2 + (c.x < P6.x + P6.w / 2 ? -40 : 40), P6.x + 6), P6.x + P6.w - w - 6);
          const by = c.y > MAP.dy + MAP.h / 2 ? 414 + (i % 2) * 6 : 568 - (i % 2) * 6;
          return (
            <g key={`c6${i}`} opacity={v}>
              <line x1={bx + w / 2} y1={by > c.y ? by : by + h} x2={c.x} y2={c.y} stroke={INK} strokeWidth={1.2} />
              <rect x={bx} y={by} width={w} height={h} fill={fillOf(i)} stroke={INK} strokeWidth={1.2} />
              <Html x={bx + 4} y={by + 2} w={w - 8} h={h - 4} className="flex-col justify-center text-center" style={{ fontSize: 12.5, fontWeight: 600 }}>
                <span className="line-clamp-2">{g.representative.slice(0, 2).join(", ")} 등</span>
                <span style={{ fontSize: 11, color: "#444" }}>
                  ({o!.name.split("·")[0]}·{SENT[o!.sentiment]}) {g.similarity.toFixed(2)}
                </span>
              </Html>
            </g>
          );
        })}

      {/* legend */}
      <text x={46} y={680} fontSize={22}>❄️</text>
      <text x={80} y={680} fontSize={21} fontStyle="italic" fontWeight={600} fill={INK}>Frozen</text>
      <text x={46} y={712} fontSize={22}>🔥</text>
      <text x={80} y={712} fontSize={21} fontStyle="italic" fontWeight={600} fill={INK}>Trainable</text>

      {movers}

      {overlay && (
        <g>
          <rect x={W / 2 - 300} y={H / 2 - 28} width={600} height={56} rx={12} fill="#fff" stroke="#ccc" />
          <text x={W / 2} y={H / 2 + 7} textAnchor="middle" fontSize={20} fontWeight={600} fill={INK}>{overlay}</text>
        </g>
      )}
    </svg>
  );
}

/** Time t (seconds of the run) with play/pause/seek; restarts from 0 whenever runKey changes. */
export function useTimeline(runKey: unknown, end: number, speed: number) {
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(false);
  const speedRef = useRef(speed);
  const tRef = useRef(0);
  useEffect(() => {
    speedRef.current = speed;
  }, [speed]);
  useEffect(() => {
    if (runKey == null) return;
    tRef.current = 0;
    setT(0);
    setPlaying(!window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      tRef.current = end;
      setT(end);
    }
  }, [runKey, end]);
  useEffect(() => {
    if (!playing) return;
    let raf = 0;
    let last = performance.now();
    const tick = (ts: number) => {
      tRef.current = Math.min(end, tRef.current + ((ts - last) / 1000) * speedRef.current);
      last = ts;
      setT(tRef.current);
      if (tRef.current < end) raf = requestAnimationFrame(tick);
      else setPlaying(false);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, end]);
  return {
    t,
    playing,
    done: t >= end,
    seek: (to: number) => {
      tRef.current = Math.min(end, Math.max(0, to));
      setT(tRef.current);
    },
    play: () => {
      if (tRef.current >= end) {
        tRef.current = 0;
        setT(0);
      }
      setPlaying(true);
    },
    pause: () => setPlaying(false),
  };
}
