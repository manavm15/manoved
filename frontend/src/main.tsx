import "@glideapps/glide-data-grid/dist/index.css";
import "./styles.css";

import { ClerkProvider } from "@clerk/clerk-react";
import React from "react";
import ReactDOM from "react-dom/client";

import { App } from "./App";

const clerkKey = import.meta.env.VITE_CLERK_PUBLISHABLE_KEY as string | undefined;

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    {clerkKey ? (
      <ClerkProvider publishableKey={clerkKey}>
        <App authMode="clerk" />
      </ClerkProvider>
    ) : (
      <App authMode="mock" />
    )}
  </React.StrictMode>
);
