/**
 * Étiquette « En direct / Simulé / À intégrer » (demande du laboratoire, 5 déc. 2026) :
 * pour la démonstration sur tablette, chaque écran précise ce qui fonctionne vraiment,
 * ce qui est imité pour la démo, et ce qui reste à brancher sur le vrai NOOR.
 */
import { cn } from "@/lib/utils";

export type DemoStatusKind = "direct" | "simule" | "a_integrer";

const STATUS: Record<DemoStatusKind, { label: string; className: string; dot: string }> = {
  direct: { label: "En direct", className: "border-emerald-200 bg-emerald-50 text-emerald-900", dot: "bg-emerald-500" },
  simule: { label: "Simulé", className: "border-amber-200 bg-amber-50 text-amber-900", dot: "bg-amber-400" },
  a_integrer: { label: "À intégrer", className: "border-slate-300 bg-white text-slate-700", dot: "border border-slate-400 bg-white" },
};

export function DemoStatus({ status, text, className }: { status: DemoStatusKind; text?: string; className?: string }) {
  const s = STATUS[status];
  return (
    <span className={cn("inline-flex items-start gap-2 text-sm", className)}>
      <span className={cn("inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs font-medium", s.className)}>
        <span className={cn("size-1.5 rounded-full", s.dot)} aria-hidden />
        {s.label}
      </span>
      {text && <span className="text-ink leading-snug">{text}</span>}
    </span>
  );
}
