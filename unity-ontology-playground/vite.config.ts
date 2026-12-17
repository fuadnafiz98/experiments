import tailwind from "@tailwindcss/vite";
import { defineConfig } from "vite";

const baseUi = ["button", "checkbox", "collapsible", "input", "merge-props", "separator", "slider", "switch", "tabs", "toast", "tooltip", "use-render"];

export default defineConfig({
  base: "./",
  plugins: [tailwind()],
  // The design system is installed from source, so the dev server does not discover its
  // dependencies up front. List them so they are prebundled once, including Base UI's
  // CommonJS store shim.
  optimizeDeps: {
    include: [
      "react",
      "react-dom/client",
      "react/jsx-runtime",
      "react/jsx-dev-runtime",
      "class-variance-authority",
      "cn",
      "nucleo-micro-bold-essential",
      "nucleo-ui-essential-fill-18",
      "nucleo-core-essential-fill-24",
      "use-sync-external-store/shim",
      "use-sync-external-store/shim/with-selector",
      ...baseUi.map((name) => `@base-ui/react/${name}`),
    ],
  },
});
