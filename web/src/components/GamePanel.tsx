// The game area shown while a scan is processing: Organ Ninja and Organ Sort take
// turns every 30 s (lib/rotation.ts), but never while someone is playing.
// The tabs still switch by hand; the last pick is remembered in this browser (localStorage).
import { useEffect, useRef, useState } from "react";
import { rotateProgress, shouldRotate } from "../lib/rotation.ts";
import { OrganNinja } from "./OrganNinja.tsx";
import { OrganSort } from "./OrganSort.tsx";

type Game = "ninja" | "sort";
const KEY = "ttyct.game";

const GAMES: [Game, string, string][] = [
  ["ninja", "Organ Ninja", "Swipe to scan organs and learn a fact"],
  ["sort", "Organ Sort", "Steer each organ to its body region"],
];

export function GamePanel() {
  const [game, setGame] = useState<Game>(() => (localStorage.getItem(KEY) === "sort" ? "sort" : "ninja"));
  const [progress, setProgress] = useState(0);
  const since = useRef(performance.now());
  const lastInput = useRef(-Infinity);

  const show = (g: Game) => {
    setGame(g);
    since.current = performance.now();
    setProgress(0);
  };
  const pick = (g: Game) => {
    show(g);
    localStorage.setItem(KEY, g);
  };

  useEffect(() => {
    const played = () => (lastInput.current = performance.now());
    window.addEventListener("keydown", played); // Organ Sort listens to the arrow keys on the window
    const t = window.setInterval(() => {
      const now = performance.now();
      setProgress(rotateProgress(now, since.current));
      if (shouldRotate(now, since.current, lastInput.current)) show(game === "ninja" ? "sort" : "ninja");
    }, 250);
    return () => {
      window.clearInterval(t);
      window.removeEventListener("keydown", played);
    };
  }, [game]);

  const about = GAMES.find((g) => g[0] === game)![2];
  return (
    <div className="game-panel">
      <div className="game-bar">
        <div className="seg" role="tablist" aria-label="Game">
          {GAMES.map(([g, label]) => (
            <button key={g} role="tab" aria-selected={game === g} className={game === g ? "is-on" : ""} onClick={() => pick(g)}>
              {label}
            </button>
          ))}
        </div>
        <span className="game-about">{about}</span>
        <span className="game-next" style={{ transform: `scaleX(${progress})` }} title="The next game starts every 30 s, but not while you play" />
      </div>
      <div className="game-area" onPointerDownCapture={() => (lastInput.current = performance.now())} onPointerMoveCapture={(e) => e.buttons && (lastInput.current = performance.now())}>
        {game === "ninja" ? <OrganNinja key="ninja" /> : <OrganSort key="sort" />}
      </div>
    </div>
  );
}
