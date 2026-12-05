/**
 * Note d'arbitrage du copilote (backend : week_planner._breakdown).
 *
 * Trois critères notés sur 100, chacun avec sa raison en clair :
 *   Ciblage (40)   : F2 > F1 > hors cible, puis potentiel A > B > C ;
 *   Fréquence (35) : visites du mois dues pour le CPA, retard depuis la dernière visite ;
 *   Proximité (25) : distance au centre de la tournée du jour (ou à l'arrêt voisin).
 * Barre empilée + total toujours visibles ; le détail s'ouvre d'un toucher (tablette, pas de survol).
 */
import { useId, useState } from "react";
import { ChevronDown } from "lucide-react";

import type { ScoreBreakdown } from "@/api/ai";
import { ARBITRATION_COLORS } from "@/lib/chartColors";
import { cn } from "@/lib/utils";

const CRITERIA = [
  { key: "ciblage", label: "Ciblage", max: 40 },
  { key: "frequence", label: "Fréquence", max: 35 },
  { key: "proximite", label: "Proximité", max: 25 },
] as const;

export function ArbitrationScore({ breakdown, defaultOpen = false, className }: { breakdown: ScoreBreakdown; defaultOpen?: boolean; className?: string }) {
  const [open, setOpen] = useState(defaultOpen);
  const id = useId();
  return (
    <div className={cn("min-w-0", className)}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-controls={id}
        className="group text-ink flex min-h-8 cursor-pointer items-center gap-2 rounded-md text-xs"
      >
        <span
          className="bg-line flex h-2 w-24 overflow-hidden rounded-full sm:w-28"
          role="img"
          aria-label={`Note ${breakdown.total} sur 100 : ciblage ${breakdown.ciblage}, fréquence ${breakdown.frequence}, proximité ${breakdown.proximite}`}
        >
          {CRITERIA.map((c) => (
            <span key={c.key} style={{ width: `${breakdown[c.key]}%`, background: ARBITRATION_COLORS[c.key] }} className="h-full border-r border-white last:border-r-0" />
          ))}
        </span>
        <span className="tabular font-semibold">{breakdown.total}/100</span>
        <span className="text-pine flex items-center gap-0.5 font-medium underline-offset-4 group-hover:underline">
          <span className="hidden sm:inline">Pourquoi cette note</span>
          <span className="sm:hidden">Détail</span>
          <ChevronDown className={cn("size-3.5 transition-transform", open && "rotate-180")} />
        </span>
      </button>
      {open && (
        <dl id={id} className="mt-1.5 grid gap-1.5">
          {CRITERIA.map((c) => (
            <div key={c.key} className="grid grid-cols-[1fr_auto] items-center gap-x-2 text-xs sm:grid-cols-[5.5rem_4.5rem_3rem_1fr]">
              <dt className="text-ink flex items-center gap-1.5 font-medium">
                <span className="size-2 rounded-sm" style={{ background: ARBITRATION_COLORS[c.key] }} aria-hidden />
                {c.label}
              </dt>
              <span className="bg-line hidden h-1.5 overflow-hidden rounded-full sm:block" aria-hidden>
                <span className="block h-full rounded-full" style={{ width: `${(breakdown[c.key] / c.max) * 100}%`, background: ARBITRATION_COLORS[c.key] }} />
              </span>
              <span className="tabular text-ink">
                {breakdown[c.key]}/{c.max}
              </span>
              <dd className="text-muted-foreground col-span-2 min-w-0 sm:col-span-1">{breakdown[`${c.key}_why`]}</dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}
