import { uiHref } from "@/utils/uiHref";

/** Version of the Pleiades gateway shown in the panel. */
export const PLEIADES_VERSION = "1.0.0";

/** Panel logos shipped in public/assets/pleiades (copies of docs/brand/assets). */
export function pleiadesLogoSrc({ dark, symbol }: { dark: boolean; symbol: boolean }): string {
  return uiHref(`assets/pleiades/${symbol ? "symbol" : "logo"}-${dark ? "dark" : "light"}.svg`);
}