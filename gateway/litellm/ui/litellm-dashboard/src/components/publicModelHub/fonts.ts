import localFont from "next/font/local";
import styles from "./catalog.module.css";

// Pleiades identity fonts, served from files in the image (no external font service).
const sans = localFont({
  src: "../../app/fonts/hanken-grotesk-latin-wght-normal.woff2",
  weight: "100 900",
  variable: "--font-catalog-sans",
  display: "swap",
  fallback: ["Segoe UI", "sans-serif"],
});
const mono = localFont({
  src: "../../app/fonts/jetbrains-mono-latin-400-normal.woff2",
  weight: "400",
  variable: "--font-catalog-mono",
  display: "swap",
  fallback: ["Consolas", "monospace"],
});
const display = localFont({
  src: "../../app/fonts/fraunces-latin-wght-normal.woff2",
  weight: "100 900",
  variable: "--font-catalog-display",
  display: "swap",
  fallback: ["Georgia", "serif"],
});

export const catalogTypography = `${styles.typography} ${sans.variable} ${mono.variable} ${display.variable}`;