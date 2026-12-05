/**
 * Parcours d'une demande de fiche médecin, en 4 étapes reliées par un filet
 * (retour du laboratoire, 5 déc. 2026) : le délégué scanne, vérifie et soumet ; l'administrateur CRM valide.
 * Les étapes déjà faites sont pleines (vert pin), l'étape en cours est soulignée en menthe.
 */
import { Check } from "lucide-react";

import { cn } from "@/lib/utils";

const STEPS = [
  { title: "Scanner la carte", who: "Vous" },
  { title: "Vérifier les champs", who: "Vous" },
  { title: "Soumettre la demande", who: "Vous" },
  { title: "Validation", who: "Administrateur CRM" },
];

/** `current` : numéro de l'étape en cours (1 à 4). */
export function RequestSteps({ current, className }: { current: number; className?: string }) {
  return (
    <ol className={cn("border-line grid grid-cols-2 gap-3 rounded-xl border bg-white p-4 sm:grid-cols-4 sm:gap-0", className)} aria-label="Étapes de la demande">
      {STEPS.map((step, i) => {
        const n = i + 1;
        const done = n < current;
        const active = n === current;
        return (
          <li key={step.title} className="relative flex items-start gap-2.5 sm:pr-3" aria-current={active ? "step" : undefined}>
            {/* Filet qui relie les étapes (ordinateur et tablette) */}
            {n < STEPS.length && <span aria-hidden className={cn("absolute top-3.5 right-0 left-[38px] hidden h-px sm:block", done ? "bg-pine" : "bg-line")} />}
            <span
              className={cn(
                "relative z-10 flex size-7 shrink-0 items-center justify-center rounded-full border text-[13px] font-semibold",
                done && "bg-pine border-pine text-white",
                active && "border-pine text-pine bg-mint-wash ring-mint ring-2",
                !done && !active && "border-line text-muted-foreground bg-white",
              )}
            >
              {done ? <Check className="size-3.5" /> : n}
            </span>
            <span className="relative z-10 min-w-0 bg-white pr-2">
              <span className={cn("block text-sm leading-tight font-medium", active || done ? "text-ink" : "text-muted-foreground")}>{step.title}</span>
              <span className="text-muted-foreground block text-xs">{step.who}</span>
            </span>
          </li>
        );
      })}
    </ol>
  );
}
