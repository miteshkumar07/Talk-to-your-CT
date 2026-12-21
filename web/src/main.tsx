import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import "@fontsource/instrument-serif/400.css";
import "@fontsource/instrument-serif/400-italic.css";
import "./styles.css";
import App from "./App.tsx";
import { applyTheme, savedTheme } from "./lib/theme.ts";
import { Landing } from "./components/Landing.tsx";
import { Intro } from "./components/Intro.tsx";

// The site opens on a short welcome intro, then the app (a scan at /#<scan id>).
// The landing page is at /#welcome.
function Root() {
  const [hash, setHash] = useState(window.location.hash);
  const [intro, setIntro] = useState(() => !window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  useEffect(() => {
    const on = () => setHash(window.location.hash);
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return (
    <>
      {hash === "#welcome" ? <Landing /> : <App paused={intro} />}
      {intro && <Intro onDone={() => setIntro(false)} />}
    </>
  );
}

applyTheme(savedTheme()); // before the first paint, so a light page does not flash dark

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Root />
  </StrictMode>,
);
