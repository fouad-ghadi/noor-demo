/**
 * Légende « En direct / Simulé / À intégrer » d'un écran : une ligne par élément
 * (étiquette DemoStatus + explication), lisible sur tablette, sans survol.
 */
import { DemoStatus, type DemoStatusKind } from "@/components/shared/DemoStatus";
import { cn } from "@/lib/utils";

export function DemoStatusLegend({ items, className }: { items: { status: DemoStatusKind; text: string }[]; className?: string }) {
  return (
    <ul className={cn("border-line space-y-1.5 rounded-lg border bg-white px-3 py-2.5", className)} aria-label="Ce qui est en direct, simulé ou à intégrer">
      {items.map((item) => (
        <li key={item.text}>
          <DemoStatus status={item.status} text={item.text} className="text-xs" />
        </li>
      ))}
    </ul>
  );
}
