"use client";
import { Select as SelectPrimitive } from "@base-ui/react/select";
import { CheckIcon } from "lucide-react";
import { useTranslation } from "react-i18next";
import LanguageBadge from "@/components/common/LanguageBadge";
import { Select, SelectContent, SelectTrigger } from "@/components/ui/select";
import { nativeName } from "@/i18n/languages";
import { SUPPORTED_LANGUAGES, type SupportedLanguage } from "@/i18n/resolve";

type LanguageSelectorProps = {
  value: SupportedLanguage;
  onSelect: (language: SupportedLanguage) => void;
};

export default function LanguageSelector({ value, onSelect }: LanguageSelectorProps) {
  const { t } = useTranslation();
  const label = `${t("shell.sidebarAccountMenu.language.label")}: ${nativeName(value)}`;
  return (
    <Select
      items={SUPPORTED_LANGUAGES.map((language) => ({ value: language, label: nativeName(language) }))}
      value={value}
      onValueChange={(next) => next !== null && next !== value && onSelect(next)}
    >
      <SelectTrigger size="sm" aria-label={label} title={label} data-slot="language-selector">
        <LanguageBadge language={value} />
      </SelectTrigger>
      <SelectContent align="end" className="w-auto min-w-44">
        {SUPPORTED_LANGUAGES.map((language) => (
          <SelectPrimitive.Item
            key={language}
            value={language}
            className="flex w-full cursor-default items-center gap-2 rounded-sm px-2 py-1.5 text-sm outline-hidden select-none focus:bg-accent focus:text-accent-foreground"
          >
            <LanguageBadge language={language} decorativeCode />
            <SelectPrimitive.ItemText className="whitespace-nowrap">{nativeName(language)}</SelectPrimitive.ItemText>
            <SelectPrimitive.ItemIndicator className="ml-auto flex pl-4">
              <CheckIcon className="size-4" />
            </SelectPrimitive.ItemIndicator>
          </SelectPrimitive.Item>
        ))}
      </SelectContent>
    </Select>
  );
}
