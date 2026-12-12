import {
  AppWindow,
  Boxes,
  Building2,
  Cpu,
  Gauge,
  Globe,
  KeyRound,
  Layers,
  Network,
  PieChart,
  ScrollText,
  Settings as SettingsIcon,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import type { MenuGroup } from "@/components/LeftNav";
import { all_admin_roles, isProxyAdminRole } from "../utils/roles";


const ICON = { strokeWidth: 1.75 } as const;

export const customerPortalGroups: MenuGroup[] = [
  {
    groupLabel: "CUSTOMER MANAGEMENT",
    items: [
      {
        key: "customers",
        page: "customers",
        label: "shell.nav.items.customers",
        icon: <Building2 {...ICON} />,
        roles: all_admin_roles.filter(isProxyAdminRole),
      },
      {
        key: "apps",
        page: "apps",
        label: "apps.title",
        icon: <AppWindow {...ICON} />,
        roles: all_admin_roles.filter(isProxyAdminRole),
      },
      {
        key: "app-groups",
        page: "app-groups",
        label: "apps.groups.title",
        icon: <Layers {...ICON} />,
        roles: all_admin_roles.filter(isProxyAdminRole),
      },
      {
        key: "customer-access",
        page: "customers/access",
        label: "apps.internalAccess.title",
        icon: <ShieldCheck {...ICON} />,
        roles: all_admin_roles.filter(isProxyAdminRole),
      },
      {
        key: "customer-settings",
        page: "customers/settings",
        label: "customerPortal.budgetGroups.title",
        icon: <SettingsIcon {...ICON} />,
        roles: all_admin_roles.filter(isProxyAdminRole),
      },
    ],
  },
];

export const pleiadesGroup: MenuGroup = {
  groupLabel: "PLEIADES",
  roles: all_admin_roles,
  items: [
    { key: "pleiades-cluster", page: "pleiades-cluster", label: "pleiades.nav.cluster", icon: <Network {...ICON} />, roles: all_admin_roles },
    { key: "pleiades-models", page: "pleiades-models", label: "pleiades.nav.models", icon: <Boxes {...ICON} />, roles: all_admin_roles },
    { key: "pleiades-benchmarks", page: "pleiades-benchmarks", label: "pleiades.nav.benchmarks", icon: <Gauge {...ICON} />, roles: all_admin_roles },
    { key: "pleiades-allocations", page: "pleiades-allocations", label: "pleiades.nav.allocations", icon: <Cpu {...ICON} />, roles: all_admin_roles },
    { key: "pleiades-quotas", page: "pleiades-quotas", label: "pleiades.nav.quotas", icon: <PieChart {...ICON} />, roles: all_admin_roles },
    { key: "pleiades-auto", page: "pleiades-auto", label: "pleiades.nav.auto", icon: <Sparkles {...ICON} />, roles: all_admin_roles },
    { key: "pleiades-access", page: "pleiades-access", label: "pleiades.nav.access", icon: <Globe {...ICON} />, roles: all_admin_roles },
    { key: "pleiades-workers", page: "pleiades-workers", label: "pleiades.nav.workers", icon: <KeyRound {...ICON} />, roles: all_admin_roles },
    { key: "pleiades-audit", page: "pleiades-audit", label: "pleiades.nav.audit", icon: <ScrollText {...ICON} />, roles: all_admin_roles },
  ],
};
