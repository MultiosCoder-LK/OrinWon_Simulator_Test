import { BookOpenText, ChartColumn, Folder, House, Landmark, Plane, Users, Wallet, type LucideIcon } from "lucide-react";

const ICONS: Record<string, LucideIcon> = {
  home: House,
  finance: Landmark,
  accounting: BookOpenText,
  payroll: Wallet,
  travel: Plane,
  reporting: ChartColumn,
  hr: Users,
};

/** A section's icon. New sections get a folder until one is chosen here. */
export function SectionIcon({ name, size = 20 }: { name: string; size?: number }) {
  const Icon = ICONS[name] ?? Folder;
  return <Icon size={size} strokeWidth={1.75} aria-hidden />;
}
