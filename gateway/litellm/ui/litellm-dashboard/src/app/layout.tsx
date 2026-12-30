import type { Metadata } from "next";
import { pleiadesFontClassName } from "./fonts";
import "./globals.css";

import { NuqsAdapter } from "nuqs/adapters/next/app";

import { AuthProvider } from "@/contexts/AuthContext";
import ReactQueryProvider from "@/contexts/ReactQueryProvider";
import HotkeysProvider from "@/contexts/HotkeysProvider";
import { TerminologyProvider } from "@/contexts/TerminologyContext";
import { Toaster } from "@/components/ui/sonner";
import I18nProvider from "@/i18n/I18nProvider";
import ThemeProvider from "@/theme/ThemeProvider";
import { PRE_PAINT_THEME_SCRIPT } from "@/theme/themeScript";

export const metadata: Metadata = {
  title: "Pleiades",
  description: "Pleiades administration panel",
  icons: {
    icon: [
      { url: "/ui/assets/pleiades/favicon-dark.svg", type: "image/svg+xml", media: "(prefers-color-scheme: dark)" },
      { url: "/ui/assets/pleiades/favicon-light.svg", type: "image/svg+xml", media: "(prefers-color-scheme: light)" },
    ],
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    // The pre-paint script stamps the theme class on <html> before paint, which the exported markup
    // cannot predict; suppressHydrationWarning confines that mismatch to this element.
    <html lang="en-US" suppressHydrationWarning>
      <head>
        {/* eslint-disable-next-line react/no-danger -- constant script with no user input */}
        <script dangerouslySetInnerHTML={{ __html: PRE_PAINT_THEME_SCRIPT }} />
      </head>
      <body className={`${pleiadesFontClassName} font-sans antialiased`}>
        <I18nProvider>
          <ThemeProvider>
            <NuqsAdapter>
              <ReactQueryProvider>
                <TerminologyProvider>
                  <HotkeysProvider>
                    <AuthProvider>{children}</AuthProvider>
                  </HotkeysProvider>
                </TerminologyProvider>
                <Toaster />
              </ReactQueryProvider>
            </NuqsAdapter>
          </ThemeProvider>
        </I18nProvider>
      </body>
    </html>
  );
}
