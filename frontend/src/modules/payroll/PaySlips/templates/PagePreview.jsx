// A template preview drawn at the PDF's own page width, then scaled to the space it has (like a PDF viewer zooms). Text and columns shrink
// together, so a label wraps in the preview exactly where it wraps in the downloaded PDF (2026-12-29: an imported grid wrapped "Mode of
// Payment" only in the half-width live preview, because the columns shrank to the pane while the text kept its real size).
import { useEffect, useRef, useState } from "react";
import { pageContentPx } from "./templatePage";

export default function PagePreview({ doc, config, title, maxScale = 1.25, className = "" }) {
  const box = useRef(null);
  const [room, setRoom] = useState(0);
  const { width, height } = pageContentPx(config);
  useEffect(() => {
    const el = box.current;
    if (!el) return undefined;
    const measure = () => setRoom(el.clientWidth);
    measure();
    if (typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  const scale = room ? Math.min(maxScale, room / width) : 1;
  const tall = Math.round(height * 1.4);          // room for a payslip that runs onto a second page
  return (
    <div ref={box} className={`w-full ${className}`} data-testid="template-page-preview">
      <div style={{ width: width * scale, height: tall * scale }} className="mx-auto overflow-hidden rounded-md bg-white shadow">
        <iframe srcDoc={doc} title={title} sandbox="" referrerPolicy="no-referrer"
          className="origin-top-left border-0 bg-white"
          style={{ width, height: tall, transform: `scale(${scale})` }} />
      </div>
    </div>
  );
}
