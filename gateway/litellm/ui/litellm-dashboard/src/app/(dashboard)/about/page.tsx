"use client";

import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import useAuthorized from "@/app/(dashboard)/hooks/useAuthorized";
import LoadingScreen from "@/components/common_components/LoadingScreen";
import { PLEIADES_VERSION, pleiadesLogoSrc } from "@/lib/pleiadesBrand";
import { uiHref } from "@/utils/uiHref";

const NOTICE_HREF = uiHref("licenses/NOTICE.txt");

/**
 * The "About" screen. The credit to the upstream project and the license text are read from
 * licenses/NOTICE.txt, a static file of the image, so the upstream name stays out of the code
 * of every other screen (checked by tests/unit/test_panel_brand.py).
 */
export default function AboutPage() {
  const { t } = useTranslation();
  const { isLoading, isAuthorized } = useAuthorized();
  const [notice, setNotice] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    fetch(NOTICE_HREF)
      .then((response) => (response.ok ? response.text() : Promise.reject(new Error(String(response.status)))))
      .then((text) => !cancelled && setNotice(text))
      .catch(() => !cancelled && setFailed(true));
    return () => {
      cancelled = true;
    };
  }, []);

  if (isLoading || !isAuthorized) {
    return <LoadingScreen />;
  }

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-6 p-6">
      <div className="flex items-center gap-4">
        <img src={pleiadesLogoSrc({ dark: false, symbol: false })} alt="Pleiades" className="h-10 w-auto dark:hidden" />
        <img src={pleiadesLogoSrc({ dark: true, symbol: false })} alt="" aria-hidden className="hidden h-10 w-auto dark:block" />
      </div>
      <div>
        <h1 className="text-2xl font-semibold text-foreground">{t("about.title")}</h1>
        <p className="mt-1 text-sm text-muted-foreground">{t("about.version", { version: PLEIADES_VERSION })}</p>
      </div>
      <section aria-labelledby="about-credits" className="flex flex-col gap-2">
        <h2 id="about-credits" className="text-lg font-semibold text-foreground">
          {t("about.credits")}
        </h2>
        {notice !== null && (
          <pre className="max-h-[60vh] overflow-auto whitespace-pre-wrap rounded-md border border-border bg-muted p-4 font-mono text-xs text-foreground">
            {notice}
          </pre>
        )}
        {notice === null && !failed && <p className="text-sm text-muted-foreground">{t("about.loading")}</p>}
        {failed && (
          <p className="text-sm text-muted-foreground">
            <a className="underline" href={NOTICE_HREF}>
              {t("about.openNotice")}
            </a>
          </p>
        )}
      </section>
    </div>
  );
}