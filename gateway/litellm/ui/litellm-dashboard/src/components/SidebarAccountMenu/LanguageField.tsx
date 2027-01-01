import { Select as SelectPrimitive } from "@base-ui/react/select";
import { CheckIcon } from "lucide-react";
import { Trans, useTranslation } from "react-i18next";
import BetaBadge from "@/components/BetaBadge";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Select, SelectContent, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useLanguage } from "@/i18n/I18nProvider";
import { nativeName } from "@/i18n/languages";
import { SUPPORTED_LANGUAGES, type SupportedLanguage } from "@/i18n/resolve";
import { uiHref } from "@/utils/uiHref";

const TRANSLATIONS_HREF = uiHref("documentation#translations");
const CONTROL_ID = "account-menu-language";

export default function LanguageField() {
  const { t } = useTranslation();
  const { language, select } = useLanguage();

  const choose = (next: SupportedLanguage | null) => {
    if (next === null || next === language) return;
    select(next);
  };

  return (
    <Field className="gap-1.5 px-3 pt-2 pb-2.5">
      <FieldLabel htmlFor={CONTROL_ID} className="text-[13px] font-normal">
        <BetaBadge>{t("shell.sidebarAccountMenu.language.label")}</BetaBadge>
      </FieldLabel>
      <Select
        items={SUPPORTED_LANGUAGES.map((value) => ({ value, label: nativeName(value) }))}
        value={language}
        onValueChange={choose}
      >
        <SelectTrigger id={CONTROL_ID} size="sm" className="w-full">
          <SelectValue />
        </SelectTrigger>
        <SelectContent align="start" className="w-auto min-w-(--anchor-width)">
          {SUPPORTED_LANGUAGES.map((value) => (
            <SelectPrimitive.Item
              key={value}
              value={value}
              className="flex w-full cursor-default items-center gap-1.5 rounded-sm px-2 py-1.5 text-sm outline-hidden select-none focus:bg-accent focus:text-accent-foreground"
            >
              <SelectPrimitive.ItemText className="whitespace-nowrap">{nativeName(value)}</SelectPrimitive.ItemText>
              <SelectPrimitive.ItemIndicator className="flex">
                <CheckIcon className="size-4" />
              </SelectPrimitive.ItemIndicator>
            </SelectPrimitive.Item>
          ))}
        </SelectContent>
      </Select>
      <FieldDescription className="text-xs">
        <Trans
          i18nKey="shell.sidebarAccountMenu.language.fallbackNote"
          components={{
            githubLink: <a href={TRANSLATIONS_HREF} className="whitespace-nowrap" />,
          }}
        />
      </FieldDescription>
    </Field>
  );
}
