"use client";

import { useTranslation } from "react-i18next";

import useAuthorized from "@/app/(dashboard)/hooks/useAuthorized";
import LoadingScreen from "@/components/common_components/LoadingScreen";

const DOCUMENTS = [
  { path: "docs/architecture.md", description: "documentation.files.architecture" },
  { path: "docs/rocket-api-contract.md", description: "documentation.files.clientApi" },
  { path: "docs/outbound-connections.md", description: "documentation.files.outbound" },
  { path: "docs/gateway-update.md", description: "documentation.files.update" },
  { path: "docs/credential-rotation.md", description: "documentation.files.credentials" },
  { path: "gateway/UPSTREAM.md", description: "documentation.files.upstream" },
] as const;

export default function DocumentationPage() {
  const { t } = useTranslation();
  const { isLoading, isAuthorized } = useAuthorized();

  if (isLoading || !isAuthorized) {
    return <LoadingScreen />;
  }

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-6 p-6">
      <div>
        <h1 className="text-2xl font-semibold text-foreground">{t("documentation.title")}</h1>
        <p className="mt-1 text-sm text-muted-foreground">{t("documentation.intro")}</p>
      </div>
      <section aria-labelledby="documentation-files" className="flex flex-col gap-2">
        <h2 id="documentation-files" className="text-lg font-semibold text-foreground">
          {t("documentation.files.heading")}
        </h2>
        <ul className="flex flex-col gap-2 text-sm">
          {DOCUMENTS.map(({ path, description }) => (
            <li key={path} className="flex flex-col">
              <code className="font-mono text-foreground">{path}</code>
              <span className="text-muted-foreground">{t(description)}</span>
            </li>
          ))}
        </ul>
      </section>
      <section id="translations" aria-labelledby="documentation-translations" className="flex flex-col gap-2">
        <h2 id="documentation-translations" className="text-lg font-semibold text-foreground">
          {t("documentation.translations.heading")}
        </h2>
        <p className="text-sm text-muted-foreground">{t("documentation.translations.body")}</p>
      </section>
    </div>
  );
}
