import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { HashRouter } from "react-router";
import { App } from "./App";
import { WhenReady } from "./demo/Demo";
import "./style.css";
import "./budget/budget.css";
import "./ledger/ledger.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {/* The part after # never reaches GitHub, which has only one page to give. */}
    <HashRouter>
      <WhenReady>
        <App />
      </WhenReady>
    </HashRouter>
  </StrictMode>,
);
