import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { captureToken } from "./api";
import { App } from "./App";
import "katex/dist/katex.min.css";
import "./styles/tokens.css";
import "./styles/app.css";

captureToken();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
