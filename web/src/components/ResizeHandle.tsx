// The bar between the CT viewer and the chat: drag to make the chat wider or narrower,
// double-click to go back to the default width, or use the arrow keys when it has focus.
import { useEffect, useState, type KeyboardEvent, type PointerEvent } from "react";
import { clampChat, saveChatWidth, savedChatWidth } from "../lib/panelWidth.ts";

export function useChatWidth() {
  const [width, setWidth] = useState<number | null>(() => {
    const w = savedChatWidth();
    return w === null ? null : clampChat(w, window.innerWidth);
  });
  useEffect(() => {
    const onResize = () => setWidth((w) => (w === null ? null : clampChat(w, window.innerWidth)));
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  const set = (w: number | null) => {
    const v = w === null ? null : clampChat(w, window.innerWidth);
    setWidth(v);
    saveChatWidth(v);
  };
  return [width, set] as const;
}

export function ResizeHandle({ width, onWidth }: { width: number | null; onWidth: (w: number | null) => void }) {
  const [dragging, setDragging] = useState(false);
  const current = () => width ?? document.querySelector(".workspace > .panel")?.getBoundingClientRect().width ?? 400;

  const down = (e: PointerEvent<HTMLDivElement>) => {
    e.currentTarget.setPointerCapture(e.pointerId);
    setDragging(true);
  };
  const move = (e: PointerEvent<HTMLDivElement>) => {
    if (dragging) onWidth(window.innerWidth - e.clientX - 8); // 8 px page padding on the right
  };
  const up = () => setDragging(false);
  const key = (e: KeyboardEvent<HTMLDivElement>) => {
    const step = e.shiftKey ? 80 : 24;
    if (e.key === "ArrowLeft") onWidth(current() + step);
    else if (e.key === "ArrowRight") onWidth(current() - step);
    else if (e.key === "Home" || e.key === "Enter") onWidth(null);
    else return;
    e.preventDefault();
  };

  useEffect(() => {
    document.body.classList.toggle("is-resizing", dragging);
  }, [dragging]);

  return (
    <div
      className={`resize-handle${dragging ? " is-dragging" : ""}`}
      role="separator"
      aria-orientation="vertical"
      aria-label="Chat width: drag, or use the arrow keys. Double-click to reset."
      title="Drag to resize the chat · double-click to reset"
      tabIndex={0}
      onPointerDown={down}
      onPointerMove={move}
      onPointerUp={up}
      onPointerCancel={up}
      onDoubleClick={() => onWidth(null)}
      onKeyDown={key}
    >
      <span className="resize-grip" />
    </div>
  );
}
