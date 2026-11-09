// Complaint map: fixed positions, the largest complaint groups coloured and named, everything else grey.
// force-graph only supplies the canvas, wheel/drag zoom and its idle-paused render loop. Points, lines and
// names are drawn here; hover and clicks find the nearest point here too (force-graph's own hit canvas
// lags 0.8 s behind a zoom and only hits the 2-3 px dot).
import { Button } from "@/components/ui/button";
import { useTranslations } from "@/i18n";
import { MinusIcon } from "@/icons";
import type { ComplaintGroup, Graph, GraphNode } from "@/lib/bibi";
import { FONT_FAMILY, usePalette, type Palette } from "@/lib/palette";
import ForceGraph from "force-graph";
import { useEffect, useLayoutEffect, useMemo, useRef } from "react";

type View = { x: number; y: number; k: number };

function neighbours(graph: Graph) {
  const near = new Map<string, Set<string>>();
  for (const { source, target } of graph.links) {
    if (!near.has(source)) near.set(source, new Set());
    if (!near.has(target)) near.set(target, new Set());
    near.get(source)!.add(target);
    near.get(target)!.add(source);
  }
  return near;
}

/** "치즈가 쭉 늘어나지 않지만요" -> "치즈가 쭉 늘어나지…" (labels stay short on the map) */
const shorten = (raw: string, max = 14) => {
  const text = raw.replace(/\s+/g, " ").trim();
  return text.length <= max ? text : `${text.slice(0, max).trimEnd()}…`;
};

/** label for display: ", 맛이 없어요ㅠㅠ" -> "맛이 없어요" (the data keeps the sentence as written) */
export const cleanLabel = (raw: string) =>
  raw
    .replace(/^[\s,.;:!?~·…'"`-]+/, "")
    .replace(/[\sㅠㅜㅋㅎ~.!?,…^;]+$/, "")
    .trim() || raw.trim();

const FADE_MS = 220;
const FLY_MS = 550;
const HIT_PX = 9; // a point counts as under the pointer within this many screen pixels
const HIT_TOUCH_PX = 18; // a fingertip is less precise than a mouse
const ease = (t: number) =>
  t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2;

/** The view that shows these points with `pad` screen pixels around them. */
function fitView(
  nodes: GraphNode[],
  w: number,
  h: number,
  pad: number,
): View | null {
  if (!nodes.length || !w || !h) return null;
  let x0 = Infinity,
    x1 = -Infinity,
    y0 = Infinity,
    y1 = -Infinity;
  for (const n of nodes) {
    if (n.x < x0) x0 = n.x;
    if (n.x > x1) x1 = n.x;
    if (n.y < y0) y0 = n.y;
    if (n.y > y1) y1 = n.y;
  }
  const k = Math.min(
    (w - 2 * pad) / Math.max(x1 - x0, 1),
    (h - 2 * pad) / Math.max(y1 - y0, 1),
  );
  return { x: (x0 + x1) / 2, y: (y0 + y1) / 2, k };
}

/** colour of every point for the current choice (one string per point, shared between points) */
function colours(
  graph: Graph,
  isNamed: Set<number>,
  colorOfGroup: (id: number) => string,
  p: Palette,
  lit: (n: GraphNode) => boolean,
  searching = false,
) {
  const out = new Map<GraphNode, string>();
  // a search hit outside the named groups must still stand out from the faded points
  const other = searching ? p.inkMuted : `${p.aspectOther}aa`;
  for (const n of graph.nodes) {
    out.set(
      n,
      !lit(n)
        ? p.idle
        : isNamed.has(n.cluster)
          ? colorOfGroup(n.cluster)
          : other,
    );
  }
  return out;
}

/** points grouped by (old colour, new colour), drawn in this order: grey first, coloured groups on top */
type Bucket = { from: string; to: string; nodes: GraphNode[] };
function buckets(
  from: Map<GraphNode, string> | null,
  to: Map<GraphNode, string>,
  p: Palette,
) {
  const byKey = new Map<string, Bucket>();
  for (const [n, c] of to) {
    const f = from?.get(n) ?? c;
    const key = `${f}|${c}`;
    let b = byKey.get(key);
    if (!b) byKey.set(key, (b = { from: f, to: c, nodes: [] }));
    b.nodes.push(n);
  }
  const rank = (b: Bucket) => (b.to === p.idle ? 0 : b.to.length > 7 ? 1 : 2);
  return [...byKey.values()].sort((a, b) => rank(a) - rank(b));
}

interface ComplaintMapProps {
  graph: Graph;
  /** groups that get a colour and a name on the map */
  named: ComplaintGroup[];
  colorOfGroup: (id: number) => string;
  group: number | null;
  /** a group row under the pointer in the list beside: lit up on the map without zooming */
  preview: number | null;
  selected: string | null;
  /** a review to ring while its group is shown (a complaint picked in the summary card) */
  mark?: string | null;
  /** reviews found by the search box: lit, everything else faded */
  matches?: Set<string> | null;
  /** groups of the aspect picked in the address: lit when nothing narrower is chosen */
  aspectGroups?: Set<number> | null;
  /** the "?" button: show how to read the map again */
  onHelp?: () => void;
  /** the next product's map is loading: this one fades back */
  loading?: boolean;
  onSelect: (id: string | null) => void;
  onGroup: (id: number | null) => void;
}

export default function ComplaintMap({
  graph,
  named,
  colorOfGroup,
  group,
  preview,
  selected,
  mark = null,
  matches = null,
  aspectGroups = null,
  onHelp,
  loading = false,
  onSelect,
  onGroup,
}: ComplaintMapProps) {
  const t = useTranslations("bibi");
  const p = usePalette();
  const host = useRef<HTMLDivElement>(null);
  const tip = useRef<HTMLDivElement>(null);
  const hoverCanvas = useRef<HTMLCanvasElement>(null);
  const instance = useRef<ForceGraph | null>(null);
  const near = useMemo(() => neighbours(graph), [graph]);
  const isNamed = useMemo(() => new Set(named.map((g) => g.id)), [named]);

  // what to draw, read by the stable draw callback; changing it asks for one redraw (or a short fade)
  const live = useRef({
    graph,
    named,
    p,
    selected,
    group,
    first: null as Set<string> | null,
    mark: null as GraphNode | null,
    found: [] as GraphNode[],
    aspect: null as Set<number> | null,
    hover: null as GraphNode | null,
    looks: null as Map<GraphNode, string> | null,
    paint: [] as Bucket[],
    fadeStart: 0,
    fitK: 1,
    labelAlpha: new Map<number, number>(),
    lastFrame: 0,
    /** the viewer zoomed or dragged since the last automatic framing: leave the view alone on resize */
    moved: false,
    /** how long the last frames took (smoothed), to drop the fade on slow computers */
    drawMs: 0,
  });
  const handlers = useRef({ onSelect, onGroup, selected, group });
  useEffect(() => {
    handlers.current = { onSelect, onGroup, selected, group };
  }, [onSelect, onGroup, selected, group]);

  // the canvas, created once for this card
  const anim = useRef<{ fly: number | null; tick: number | null }>({
    fly: null,
    tick: null,
  });
  const redraw = () => {
    const fg = instance.current;
    if (fg) fg.nodeColor(fg.nodeColor()); // marks the frame dirty; force-graph redraws on its next tick
  };
  /** keep redrawing every frame while something moves (fade, label fade-in) */
  const keepDrawing = () => {
    if (anim.current.tick != null) return;
    const step = () => {
      redraw();
      const L = live.current;
      const busy =
        performance.now() - L.fadeStart < FADE_MS + 20 ||
        labelsMoving(L.labelAlpha);
      anim.current.tick = busy ? requestAnimationFrame(step) : null;
    };
    anim.current.tick = requestAnimationFrame(step);
  };

  const viewNow = (): View | null => {
    const fg = instance.current;
    if (!fg) return null;
    const c = fg.centerAt();
    return { x: c.x, y: c.y, k: fg.zoom() };
  };
  const setView = (v: View) => {
    const fg = instance.current;
    if (!fg) return;
    fg.zoom(v.k);
    fg.centerAt(v.x, v.y);
  };
  /** eased camera move; zoom changes evenly (in log scale) so going in and out feel the same */
  const flyTo = (to: View | null, ms = FLY_MS) => {
    const from = viewNow();
    if (!to || !from) return;
    if (anim.current.fly != null) cancelAnimationFrame(anim.current.fly);
    if (!ms) return setView(to);
    let t0 = 0; // set at the first frame: a slow render right before the move must not eat its start
    const step = () => {
      const now = performance.now();
      if (!t0) t0 = now;
      const u = ease(Math.min(1, (now - t0) / ms));
      setView({
        x: from.x + (to.x - from.x) * u,
        y: from.y + (to.y - from.y) * u,
        k: Math.exp(Math.log(from.k) + (Math.log(to.k) - Math.log(from.k)) * u),
      });
      anim.current.fly = u < 1 ? requestAnimationFrame(step) : null;
    };
    anim.current.fly = requestAnimationFrame(step);
  };
  const stopFly = () => {
    if (anim.current.fly != null) cancelAnimationFrame(anim.current.fly);
    anim.current.fly = null;
    live.current.moved = true; // only called from the viewer's own wheel / press
  };

  /** the whole map, framed on the grouped reviews: a few stray grey points at the edge would shrink everything */
  const wholeView = () => {
    const el = host.current;
    const g = live.current.graph;
    if (!el) return null;
    const grouped = g.nodes.filter((n) => n.cluster >= 0);
    const fg = instance.current;
    return fitView(
      grouped.length ? grouped : g.nodes,
      fg?.width() ?? el.clientWidth,
      fg?.height() ?? el.clientHeight,
      32,
    );
  };
  const groupView = (id: number) => {
    const el = host.current;
    if (!el) return null;
    const v = fitView(
      live.current.graph.nodes.filter((n) => n.cluster === id),
      instance.current?.width() ?? el.clientWidth,
      instance.current?.height() ?? el.clientHeight,
      60,
    );
    return v && { ...v, k: Math.min(v.k, live.current.fitK * 8) };
  };

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const L = live.current;
    // hover and click: nearest point within HIT_PX, checked once per frame
    let pointer: { x: number; y: number } | null = null;
    let down: { x: number; y: number } | null = null;
    let hoverFrame: number | null = null;
    const fg = new ForceGraph(el)
      .graphData({ nodes: [], links: [] }) // nothing for force-graph to draw or hit-test; see onRenderFramePost
      .width(el.clientWidth)
      .height(el.clientHeight)
      .cooldownTicks(0)
      .enableNodeDrag(false)
      .enablePointerInteraction(false)
      .onRenderFramePost((ctx, scale) => draw(ctx, scale));
    instance.current = fg;
    // first frame already at the right zoom: no jump from force-graph's default view
    const v = wholeView();
    if (v) {
      L.fitK = v.k;
      fg.minZoom(v.k * 0.5).maxZoom(v.k * 30);
      setView(v);
    }

    const resize = new ResizeObserver(([entry]) => {
      const before = fg.height();
      fg.width(entry.contentRect.width).height(entry.contentRect.height);
      // the map grows with the list beside it: frame the whole map again unless the viewer moved it
      const h = handlers.current;
      if (
        !L.moved &&
        h.group == null &&
        !h.selected &&
        Math.abs(entry.contentRect.height - before) > 40
      )
        flyTo(wholeView(), 300);
    });
    resize.observe(el);

    const pressed = new Set<number>(); // pointers down now; a pinch is never a tap
    let multi = false;
    const hit = (px = HIT_PX) => {
      if (!pointer) return null;
      const g = fg.screen2GraphCoords(pointer.x, pointer.y);
      const r = px / fg.zoom();
      let best: GraphNode | null = null;
      let bestD = r * r;
      for (const n of L.graph.nodes) {
        const dx = n.x - g.x;
        const dy = n.y - g.y;
        const d = dx * dx + dy * dy;
        if (d < bestD) {
          bestD = d;
          best = n;
        }
      }
      return best;
    };
    const updateHover = () => {
      hoverFrame = null;
      const n = down ? null : hit(); // no hover while dragging
      if (n === L.hover) return;
      L.hover = n;
      el.style.cursor = n ? "pointer" : "";
      const box = tip.current;
      if (box) {
        if (n && pointer) {
          box.textContent = n.complaint.join(" / ");
          box.style.visibility = "visible";
          const right = pointer.x > fg.width() - 280;
          box.style.transform = `translate(${right ? `calc(${pointer.x - 14}px - 100%)` : `${pointer.x + 14}px`}, ${pointer.y + 14}px)`;
        } else box.style.visibility = "hidden";
      }
      drawHover();
    };
    function scheduleHover() {
      if (hoverFrame == null) hoverFrame = requestAnimationFrame(updateHover);
    }
    const local = (e: PointerEvent) => {
      // on the canvas (it fills the box) the event already has the position; no layout read
      if (e.target instanceof HTMLCanvasElement)
        return { x: e.offsetX, y: e.offsetY };
      const r = el.getBoundingClientRect();
      return { x: e.clientX - r.left, y: e.clientY - r.top };
    };
    const onMove = (e: PointerEvent) => {
      pointer = local(e);
      if (
        down &&
        Math.hypot(pointer.x - down.x, pointer.y - down.y) >
          (e.pointerType === "mouse" ? 4 : 10)
      )
        down = { x: -1e9, y: -1e9 };
      scheduleHover();
    };
    const onDown = (e: PointerEvent) => {
      stopFly();
      pressed.add(e.pointerId);
      if (pressed.size > 1) multi = true;
      down = local(e);
      scheduleHover();
    };
    const onUp = (e: PointerEvent) => {
      const at = local(e);
      const touch = e.pointerType !== "mouse";
      const wasClick =
        !multi &&
        down &&
        Math.hypot(at.x - down.x, at.y - down.y) <= (touch ? 10 : 4) &&
        e.button === 0;
      pressed.delete(e.pointerId);
      if (!pressed.size) multi = false;
      down = null;
      pointer = at;
      if (!wasClick) return scheduleHover();
      const n = hit(touch ? HIT_TOUCH_PX : HIT_PX);
      const h = handlers.current;
      if (n) h.onSelect(n.id === h.selected ? null : n.id);
      else if (h.selected)
        h.onSelect(null); // one step back: the review first, then the group
      else if (h.group != null) h.onGroup(null);
    };
    const onLeave = () => {
      pointer = null;
      down = null;
      scheduleHover();
    };
    const onCancel = (e: PointerEvent) => {
      pressed.delete(e.pointerId);
      if (!pressed.size) multi = false;
      down = null;
    };
    fg.onZoom(scheduleHover); // the point under a still pointer changes while zooming
    el.addEventListener("pointermove", onMove);
    el.addEventListener("pointerdown", onDown);
    el.addEventListener("pointerup", onUp);
    el.addEventListener("pointerleave", onLeave);
    el.addEventListener("pointercancel", onCancel);
    el.addEventListener("wheel", stopFly, { passive: true });
    const a = anim.current;
    return () => {
      resize.disconnect();
      el.removeEventListener("pointermove", onMove);
      el.removeEventListener("pointerdown", onDown);
      el.removeEventListener("pointerup", onUp);
      el.removeEventListener("pointerleave", onLeave);
      el.removeEventListener("pointercancel", onCancel);
      el.removeEventListener("wheel", stopFly);
      if (hoverFrame != null) cancelAnimationFrame(hoverFrame);
      if (a.fly != null) cancelAnimationFrame(a.fly);
      if (a.tick != null) cancelAnimationFrame(a.tick);
      a.fly = a.tick = null;
      fg._destructor();
      instance.current = null;
    };
    // created once; everything it reads changes through `live`
  }, []);

  // new data (another product inside the same card): straight to its whole view, no animation
  const shownGraph = useRef(graph);
  useLayoutEffect(() => {
    const L = live.current;
    L.graph = graph;
    L.hover = null;
    L.looks = null;
    L.labelAlpha.clear();
    if (shownGraph.current === graph) return;
    // the same reviews fetched again (after a "잘못 분류" report renamed a group): keep the view
    const same =
      shownGraph.current.nodes.length === graph.nodes.length &&
      shownGraph.current.nodes[0]?.id === graph.nodes[0]?.id;
    shownGraph.current = graph;
    if (same) return void keepDrawing();
    const v = wholeView();
    if (v) {
      L.fitK = v.k;
      instance.current?.minZoom(v.k * 0.5).maxZoom(v.k * 30);
      L.moved = false;
      flyTo(v, 0);
    }
  }, [graph]);

  // what is lit and in which colour: computed once per change, faded in
  useLayoutEffect(() => {
    const L = live.current;
    const first = selected ? (near.get(selected) ?? new Set<string>()) : null;
    const focus = group ?? preview;
    const lit = (n: GraphNode) => {
      if (selected) return n.id === selected || !!first?.has(n.id);
      if (matches) return matches.has(n.id);
      if (focus != null) return n.cluster === focus;
      if (aspectGroups) return aspectGroups.has(n.cluster);
      return true;
    };
    const looks = colours(
      graph,
      isNamed,
      colorOfGroup,
      p,
      lit,
      !!matches && !selected,
    );
    // a theme change is not a choice: switch at once
    const fade = L.looks != null && L.p === p;
    L.paint = buckets(fade ? L.looks : null, looks, p);
    L.looks = looks;
    const marked =
      mark && !selected
        ? (graph.nodes.find((n) => n.id === mark) ?? null)
        : null;
    const found =
      matches && !selected ? graph.nodes.filter((n) => matches.has(n.id)) : [];
    Object.assign(L, {
      named,
      p,
      selected,
      group: focus,
      first,
      mark: marked,
      found,
      aspect: aspectGroups,
    });
    // on a slow computer (a frame over 10 ms) the change shows at once: a fade draws every point twice
    L.fadeStart = fade && L.drawMs < 10 ? performance.now() : 0;
    keepDrawing();
  }, [
    graph,
    near,
    isNamed,
    named,
    colorOfGroup,
    p,
    selected,
    group,
    preview,
    mark,
    matches,
    aspectGroups,
  ]);

  // zoom to the chosen group, back out to the whole map when none
  const lastGroup = useRef(group);
  useEffect(() => {
    if (lastGroup.current === group) return;
    lastGroup.current = group;
    if (group == null) live.current.moved = false;
    flyTo(group == null ? wholeView() : groupView(group));
  }, [group]);

  // product switch: the old map dims while the next loads, the new one fades in already framed
  const fadedFor = useRef(graph);
  useLayoutEffect(() => {
    const el = host.current;
    if (!el) return;
    if (fadedFor.current !== graph) {
      fadedFor.current = graph;
      el.style.transition = "none";
      el.style.opacity = "0";
      void el.offsetWidth; // apply the 0 before the transition starts
    }
    el.style.transition = "opacity 200ms ease";
    el.style.opacity = loading ? "0.35" : "1";
  }, [graph, loading]);

  // Escape: one step back
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      const target = e.target as HTMLElement | null;
      if (target?.closest("input, textarea, [role=dialog]")) return;
      const h = handlers.current;
      if (h.selected) h.onSelect(null);
      else if (h.group != null) h.onGroup(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  /** one frame: lines, points (one fill per colour), then group names */
  function draw(ctx: CanvasRenderingContext2D, scale: number) {
    const L = live.current;
    const fg = instance.current;
    if (!fg) return;
    const now = performance.now();
    const fade = L.fadeStart ? Math.min(1, (now - L.fadeStart) / FADE_MS) : 1;
    const zoomIn = scale / L.fitK; // 1 = whole map
    // radius in screen pixels (about 1.9 px for the whole map) grows slowly with zoom, so zooming into a group
    // spreads its points apart; fill cost grows with the area, so it stays small
    const px = (r: number) =>
      (r * 0.72 * Math.min(Math.sqrt(zoomIn), 2.2)) / scale;
    const base = px(2.6);
    const w = fg.width();
    const h = fg.height();
    const a = fg.screen2GraphCoords(-10, -10);
    const b = fg.screen2GraphCoords(w + 10, h + 10);

    // similarity lines of the clicked review
    if (L.selected && L.first) {
      const self = L.graph.nodes.find((n) => n.id === L.selected);
      if (self) {
        ctx.beginPath();
        for (const n of L.graph.nodes) {
          if (!L.first.has(n.id)) continue;
          ctx.moveTo(self.x, self.y);
          ctx.lineTo(n.x, n.y);
        }
        ctx.globalAlpha = ease(fade);
        ctx.strokeStyle = L.p.link;
        ctx.lineWidth = 1.2 / scale;
        ctx.stroke();
        ctx.globalAlpha = 1;
      }
    }

    const dots = (nodes: GraphNode[], colour: string, alpha: number) => {
      if (alpha <= 0) return;
      // one fill per point: measured faster than one long path per colour (6 vs 8.6 ms for 3,000 points)
      ctx.globalAlpha = alpha;
      ctx.fillStyle = colour;
      const { x: ax, y: ay } = a;
      const { x: bx, y: by } = b;
      for (const n of nodes) {
        if (n.x < ax || n.x > bx || n.y < ay || n.y > by) continue;
        ctx.beginPath();
        ctx.arc(n.x, n.y, base, 0, 2 * Math.PI);
        ctx.fill();
      }
    };
    for (const bucket of L.paint) {
      if (bucket.from === bucket.to || fade >= 1)
        dots(bucket.nodes, bucket.to, 1);
      else {
        dots(bucket.nodes, bucket.from, 1 - fade);
        dots(bucket.nodes, bucket.to, fade);
      }
    }
    ctx.globalAlpha = 1;

    // the clicked review and its neighbours larger, the clicked one with a ring
    const ring = (n: GraphNode, r: number, stroke: boolean) => {
      ctx.beginPath();
      ctx.arc(n.x, n.y, px(r), 0, 2 * Math.PI);
      ctx.fillStyle = L.looks?.get(n) ?? L.p.aspectOther;
      ctx.fill();
      if (stroke) {
        ctx.lineWidth = 2 / scale;
        ctx.strokeStyle = L.p.mapLabel;
        ctx.stroke();
      }
    };
    if (L.selected && L.first) {
      for (const n of L.graph.nodes) if (L.first.has(n.id)) ring(n, 4.5, false);
      const self = L.graph.nodes.find((n) => n.id === L.selected);
      if (self) ring(self, 7, true);
    }
    for (const n of L.found) ring(n, 3.6, false); // search hits a little larger than the rest
    if (L.mark) ring(L.mark, 6, true);

    drawLabels(ctx, zoomIn, now);
    L.drawMs = L.drawMs * 0.7 + (performance.now() - now) * 0.3;
    drawHover();
  }

  /** the point under the pointer, ringed on a small canvas above the map: hovering never redraws 3,000 points */
  function drawHover() {
    const c = hoverCanvas.current;
    const fg = instance.current;
    if (!c || !fg) return;
    const L = live.current;
    const dpr = window.devicePixelRatio || 1;
    const w = fg.width();
    const h = fg.height();
    if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) {
      c.width = Math.round(w * dpr);
      c.height = Math.round(h * dpr);
    }
    const ctx = c.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const n = L.hover;
    if (!n || n.id === L.selected) return;
    const zoomIn = fg.zoom() / L.fitK;
    const at = fg.graph2ScreenCoords(n.x, n.y);
    ctx.beginPath();
    ctx.arc(
      at.x,
      at.y,
      5 * 0.72 * Math.min(Math.sqrt(zoomIn), 2.2),
      0,
      2 * Math.PI,
    );
    ctx.fillStyle = L.looks?.get(n) ?? L.p.aspectOther;
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.strokeStyle = L.p.mapLabel;
    ctx.stroke();
  }

  /** group names at the middle of each group, with a halo in the map colour so they read over the points.
   * Larger groups first; a name that would overlap an earlier one is left out (it is in the list beside).
   * Zoomed in, the smaller grey groups get their (lighter) names too. Names fade in and out. */
  function drawLabels(
    ctx: CanvasRenderingContext2D,
    zoomIn: number,
    now: number,
  ) {
    const L = live.current;
    const fg = instance.current;
    if (!fg) return;
    const dt = L.lastFrame ? Math.min(100, now - L.lastFrame) : 100;
    L.lastFrame = now;
    const step = dt / 180;
    // drawn in screen pixels with a few fixed font sizes: the browser then reuses its text layout, where a
    // font size that changed with every zoom step made measuring the names most of a frame's cost
    ctx.save();
    const dpr = window.devicePixelRatio || 1;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.lineJoin = "round";
    ctx.lineWidth = 5; // ~2.5 px halo each side
    const w = fg.width();
    const h = fg.height();
    // the buttons in the top right corner count as taken: "전체 보기", then the column of ?, + and −
    const boxes: { x0: number; x1: number; y0: number; y1: number }[] = [
      { x0: w - 116, x1: w, y0: 0, y1: 54 },
      { x0: w - 60, x1: w, y0: 0, y1: 176 },
    ];
    const namedIds = new Set(L.named.map((g) => g.id));
    const candidates = L.graph.clusters.filter(
      (g) => namedIds.has(g.id) || zoomIn >= 2.2,
    );
    let moving = false;
    const top = Math.max(...L.graph.clusters.map((g) => g.share), 0.01);
    const gap = 2; // a little empty space kept around a name
    for (const g of candidates) {
      const isNamedGroup = namedIds.has(g.id);
      const on = L.found.length
        ? false
        : L.group != null
          ? g.id === L.group
          : L.selected
            ? false
            : L.aspect
              ? L.aspect.has(g.id)
              : true;
      // bigger groups get bigger names (12-15 px), like a map names big cities larger
      const base = isNamedGroup
        ? Math.round(12 + 3 * Math.sqrt(g.share / top))
        : 11;
      const size = L.group === g.id ? Math.max(base, 15) : base;
      const font = `${isNamedGroup ? 700 : 500} ${size}px ${FONT_FAMILY}`;
      const text = shorten(cleanLabel(g.label));
      const tw = textWidth(ctx, font, text);
      const at = fg.graph2ScreenCoords(g.x, g.y);
      // a name near the edge slides inward instead of being cut off (only while its group is on screen)
      if (at.x > -tw / 2 && at.x < w + tw / 2)
        at.x = Math.min(Math.max(at.x, tw / 2 + 6), w - tw / 2 - 6);
      const bx = {
        x0: at.x - tw / 2 - gap,
        x1: at.x + tw / 2 + gap,
        y0: at.y - size * 0.7 - gap / 2,
        y1: at.y + size * 0.7 + gap / 2,
      };
      const visible = bx.x1 > 0 && bx.x0 < w && bx.y1 > 0 && bx.y0 < h;
      const free =
        visible &&
        !boxes.some(
          (o) => bx.x0 < o.x1 && o.x0 < bx.x1 && bx.y0 < o.y1 && o.y0 < bx.y1,
        );
      if (free) boxes.push(bx);
      const target = free ? 1 : 0;
      const before = L.labelAlpha.get(g.id) ?? target; // a new name appears without fading in
      const alpha =
        before < target
          ? Math.min(target, before + step)
          : Math.max(target, before - step);
      L.labelAlpha.set(g.id, alpha);
      if (alpha !== target) moving = true;
      if (alpha <= 0 || !visible) continue;
      ctx.font = font;
      // while a search is shown the names step back further, so the found points read first
      ctx.globalAlpha =
        alpha *
        (on ? 1 : L.found.length ? 0.1 : 0.25) *
        (isNamedGroup ? 1 : 0.75);
      ctx.strokeStyle = L.p.mapBg;
      ctx.strokeText(text, at.x, at.y);
      ctx.fillStyle = isNamedGroup ? L.p.mapLabel : L.p.inkMuted;
      ctx.fillText(text, at.x, at.y);
    }
    for (const id of L.labelAlpha.keys())
      if (!candidates.some((g) => g.id === id)) L.labelAlpha.delete(id);
    ctx.restore();
    if (moving) keepDrawing();
  }

  const zoomBy = (f: number) => {
    const v = viewNow();
    if (v)
      flyTo(
        {
          ...v,
          k: Math.min(
            Math.max(v.k * f, live.current.fitK * 0.5),
            live.current.fitK * 30,
          ),
        },
        300,
      );
  };
  const reset = () => {
    lastGroup.current = null; // this flight replaces the one the group change would start
    onSelect(null);
    onGroup(null);
    live.current.moved = false;
    flyTo(wholeView());
  };

  return (
    // contain: what changes inside the map (tooltip, opacity) never makes the browser lay out the whole page
    <div className="relative h-full w-full [contain:strict]">
      <div ref={host} className="absolute inset-0 touch-none" />
      <canvas
        ref={hoverCanvas}
        aria-hidden
        className="pointer-events-none absolute inset-0 size-full"
      />
      <div
        ref={tip}
        style={{ visibility: "hidden", fontFamily: FONT_FAMILY }}
        className="pointer-events-none absolute top-0 left-0 z-10 max-w-[260px] rounded-lg border border-gray-200 bg-white px-3 py-2 text-[13px] leading-snug text-gray-700 shadow-theme-sm dark:border-gray-700 dark:bg-gray-800 dark:text-gray-200"
      />
      <div className="absolute top-3 right-3 flex flex-col items-end gap-1.5 print:hidden">
        <Button
          variant="outline"
          size="sm"
          className="bg-white dark:bg-gray-800"
          onClick={reset}
          aria-label={t("resetView")}
        >
          {t("resetView")}
        </Button>
        <button
          type="button"
          onClick={onHelp}
          aria-label={t("hintOpen")}
          title={t("hintOpen")}
          className="flex size-9 items-center justify-center rounded-lg border border-gray-300 bg-white text-sm font-semibold text-gray-600 shadow-theme-xs hover:bg-gray-50 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-300 dark:hover:bg-white/5"
        >
          ?
        </button>
        <div className="flex flex-col overflow-hidden rounded-lg border border-gray-300 bg-white shadow-theme-xs dark:border-gray-700 dark:bg-gray-800">
          <button
            type="button"
            onClick={() => zoomBy(1.6)}
            aria-label={t("zoomIn")}
            title={t("zoomIn")}
            className="flex size-9 items-center justify-center text-lg leading-none text-gray-600 hover:bg-gray-50 dark:text-gray-300 dark:hover:bg-white/5"
          >
            +
          </button>
          <button
            type="button"
            onClick={() => zoomBy(1 / 1.6)}
            aria-label={t("zoomOut")}
            title={t("zoomOut")}
            className="flex size-9 items-center justify-center border-t border-gray-200 text-gray-600 hover:bg-gray-50 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-white/5 [&_svg]:size-4"
          >
            <MinusIcon />
          </button>
        </div>
      </div>
    </div>
  );
}

const widths = new Map<string, number>();
/** text width in screen pixels, measured once per font and text */
function textWidth(ctx: CanvasRenderingContext2D, font: string, text: string) {
  const key = `${font}|${text}`;
  let w = widths.get(key);
  if (w == null) {
    ctx.font = font;
    w = ctx.measureText(text).width;
    if (widths.size > 2000) widths.clear();
    widths.set(key, w);
  }
  return w;
}

function labelsMoving(alpha: Map<number, number>) {
  for (const v of alpha.values()) if (v > 0 && v < 1) return true;
  return false;
}
