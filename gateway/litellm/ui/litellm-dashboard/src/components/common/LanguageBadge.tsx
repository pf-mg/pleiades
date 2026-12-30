import { flagFile, languageCode } from "@/i18n/languages";
import type { SupportedLanguage } from "@/i18n/resolve";
import { uiHref } from "@/utils/uiHref";

export default function LanguageBadge({
  language,
  decorativeCode = false,
}: {
  language: SupportedLanguage;
  decorativeCode?: boolean;
}) {
  return (
    <span className="inline-flex items-center gap-1.5" data-slot="language-badge">
      {/* eslint-disable-next-line @next/next/no-img-element -- static export serves the flag as a plain file */}
      <img
        src={uiHref(`flags/${flagFile(language)}.svg`)}
        alt=""
        width={18}
        height={12}
        className="h-3 w-[18px] shrink-0 rounded-[1px] ring-1 ring-foreground/20"
      />
      <span className="font-mono text-xs" aria-hidden={decorativeCode || undefined}>
        {languageCode(language)}
      </span>
    </span>
  );
}
