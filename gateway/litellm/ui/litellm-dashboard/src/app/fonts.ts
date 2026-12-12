import localFont from "next/font/local";

/**
 * Pleiades identity fonts (docs/brand/assets/fonts, OFL-1.1, see ./fonts/LICENSES.md).
 * Loaded from files in the image, with no request to an external font service.
 */
export const fontDisplay = localFont({
  src: "./fonts/fraunces-latin-wght-normal.woff2",
  weight: "100 900",
  variable: "--font-pleiades-display",
  display: "swap",
  fallback: ["Georgia", "serif"],
});

export const fontBody = localFont({
  src: [
    { path: "./fonts/hanken-grotesk-latin-wght-normal.woff2", weight: "100 900", style: "normal" },
    { path: "./fonts/hanken-grotesk-latin-wght-italic.woff2", weight: "100 900", style: "italic" },
  ],
  variable: "--font-pleiades-body",
  display: "swap",
  fallback: ["Segoe UI", "sans-serif"],
});

export const fontMono = localFont({
  src: "./fonts/jetbrains-mono-latin-400-normal.woff2",
  weight: "400",
  variable: "--font-pleiades-mono",
  display: "swap",
  fallback: ["Consolas", "monospace"],
});

export const pleiadesFontClassName = `${fontDisplay.variable} ${fontBody.variable} ${fontMono.variable}`;