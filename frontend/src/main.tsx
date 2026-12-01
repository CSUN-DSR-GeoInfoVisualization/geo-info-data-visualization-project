
  import { createRoot } from "react-dom/client";
  import { IconContext } from "@phosphor-icons/react";
  import App from "./App.tsx";
  import "./index.css";

  // Site-wide icon style: Phosphor Duotone.
  createRoot(document.getElementById("root")!).render(
    <IconContext.Provider value={{ weight: "duotone" }}>
      <App />
    </IconContext.Provider>,
  );
