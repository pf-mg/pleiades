"use client";

import { BookOpen } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/cva.config";
import { uiHref } from "@/utils/uiHref";

export function DashboardResources({ children }: { children?: ReactNode }) {
  const { t } = useTranslation();
  return (
    <div className="sticky bottom-0 border-t border-border bg-popover p-2">
      <nav aria-label={t("shell.dashboardResources.helpAndResources")} className="grid grid-cols-3 gap-1">
        <a
          href={uiHref("documentation")}
          className={cn(
            buttonVariants({ variant: "ghost", size: "sm" }),
            "justify-start gap-2 text-xs font-normal text-muted-foreground",
          )}
        >
          <BookOpen />
          {t("shell.dashboardResources.links.docs")}
        </a>
      </nav>
      {children}
    </div>
  );
}
