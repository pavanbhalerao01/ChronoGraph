import type { Config } from "tailwindcss";

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Inter", "system-ui", "Segoe UI", "Arial", "sans-serif"],
        mono: ["JetBrains Mono", "Consolas", "monospace"],
      },
      colors: {
        navy: { DEFAULT: "#14213d", light: "#e3edf8" },
        // edge-state colours (SPEC §15 Timeline)
        st: {
          supported: "#2f6db3",
          superseded: "#9aa3ad",
          retracted: "#c0392b",
          refined: "#14998a",
          contested: "#e0a106",
          rejected: "#f1a9a3",
        },
      },
    },
  },
  plugins: [],
} satisfies Config;
