import { useEffect, useRef } from "react";

// Purely decorative animated background: a faint drifting 5 × 5 p × t grid, softly pulsing cells,
// occasional thin probe lines and a slowly morphing contour. It shows no data, numbers or labels.
// Remove it by deleting the single <Backdrop /> line in App.tsx.
export function Backdrop() {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let w = 0, h = 0, raf = 0, last = 0, start = performance.now();
    const phase = Array.from({ length: 25 }, (_, i) => ((i * 7919) % 101) / 101 * Math.PI * 2);

    function resize() {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      w = innerWidth; h = innerHeight;
      canvas!.width = Math.round(w * dpr); canvas!.height = Math.round(h * dpr);
      ctx!.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    function draw(time: number) {
      const s = (time - start) / 1000;
      ctx!.clearRect(0, 0, w, h);
      const size = Math.max(w, h) / 5.2;
      const ox = (s * 6) % size, oy = (s * 3.5) % size;
      // Grid lines.
      ctx!.strokeStyle = "rgba(60, 58, 54, 0.07)";
      ctx!.lineWidth = 1;
      ctx!.beginPath();
      for (let x = -size + ox; x < w + size; x += size) { ctx!.moveTo(x, 0); ctx!.lineTo(x, h); }
      for (let y = -size + oy; y < h + size; y += size) { ctx!.moveTo(0, y); ctx!.lineTo(w, y); }
      ctx!.stroke();
      // Softly pulsing cells.
      let i = 0;
      for (let x = -size + ox; x < w + size; x += size) {
        for (let y = -size + oy; y < h + size; y += size, i++) {
          const a = Math.max(0, Math.sin(s * 0.35 + phase[i % 25])) * 0.045;
          if (a < 0.004) continue;
          ctx!.fillStyle = i % 3 ? `rgba(120, 116, 108, ${a})` : `rgba(255, 106, 40, ${a})`;
          ctx!.fillRect(x + 6, y + 6, size - 12, size - 12);
        }
      }
      // A probe line scans across every few seconds.
      const cycle = 9, pt = (s % cycle) / cycle;
      if (pt < 0.45) {
        const k = pt / 0.45, vertical = Math.floor(s / cycle) % 2 === 0;
        ctx!.strokeStyle = `rgba(255, 106, 40, ${0.14 * Math.sin(k * Math.PI)})`;
        ctx!.beginPath();
        if (vertical) { ctx!.moveTo(k * w, 0); ctx!.lineTo(k * w, h); } else { ctx!.moveTo(0, k * h); ctx!.lineTo(w, k * h); }
        ctx!.stroke();
      }
      // A slowly morphing contour.
      ctx!.strokeStyle = "rgba(255, 106, 40, 0.13)";
      ctx!.lineWidth = 1.5;
      ctx!.beginPath();
      for (let x = 0; x <= w; x += 12) {
        const u = x / w;
        const y = h * (0.62 - 0.3 * u) + Math.sin(u * 5 + s * 0.12) * 38 + Math.sin(u * 11 - s * 0.07) * 16;
        x === 0 ? ctx!.moveTo(x, y) : ctx!.lineTo(x, y);
      }
      ctx!.stroke();
    }

    function loop(time: number) {
      raf = requestAnimationFrame(loop);
      if (time - last < 1000 / 30) return;   // about 30 frames per second
      last = time;
      draw(time);
    }
    function onVisibility() {
      cancelAnimationFrame(raf);
      if (!document.hidden && !reduced) raf = requestAnimationFrame(loop);
    }
    function onResize() { resize(); if (reduced) draw(start + 4000); }

    resize();
    if (reduced) draw(start + 4000); else raf = requestAnimationFrame(loop);
    addEventListener("resize", onResize);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      cancelAnimationFrame(raf);
      removeEventListener("resize", onResize);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);
  return <canvas ref={ref} className="backdrop" aria-hidden="true" />;
}
