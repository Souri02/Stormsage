/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        stormsage: {
          ink: "#0f172a",
          panel: "#f4f1ea",
          "panel-border": "#d6d0c4",
          muted: "#57534e",
          accent: "#0369a1",
          "accent-soft": "#e0f2fe"
        }
      },
      fontFamily: {
        sans: [
          "Segoe UI",
          "Inter",
          "system-ui",
          "-apple-system",
          "Roboto",
          "Helvetica Neue",
          "Arial",
          "sans-serif"
        ]
      }
    }
  },
  plugins: []
};

