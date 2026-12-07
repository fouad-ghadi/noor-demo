/**
 * Liste « bonne fréquence » : les médecins ciblés du mois avec leur nombre de visites,
 * comme le clic sur le nombre de médecins dans le CRM du laboratoire.
 * Les non conformes (pas vus, ou vus moins souvent que prévu) sont affichés en premier.
 *
 * Données : GET /api/activity/cpa-doctors (backend/app/services/activity_service.py, cpa_doctors).
 */
import { useQuery } from "@tanstack/react-query";
import { ChevronRight } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { api } from "@/api/client";
import { FrequencyBadge, StatusPill } from "@/components/shared/badges";
import { ErrorState, LoadingState } from "@/components/shared/states";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { capitalize, plural } from "@/lib/format";
import { cn } from "@/lib/utils";

type Freq = "F1" | "F2" | "tous";
type Status = "non_conformes" | "conformes" | "tous";

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  period?: string;
  delegueId?: number;
  /** Filtre de départ (ex. clic sur la ligne F2 du tableau CPA). */
  initialFrequency?: Freq;
  initialStatus?: Status;
}

export function CpaDoctorsSheet({ open, onOpenChange, period, delegueId, initialFrequency = "tous", initialStatus = "conformes" }: Props) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="overflow-y-auto sm:max-w-lg">
        {/* La clé remet les filtres à zéro à chaque ouverture */}
        {open && (
          <SheetBody
            key={`${initialFrequency}-${initialStatus}`}
            period={period}
            delegueId={delegueId}
            initialFrequency={initialFrequency}
            initialStatus={initialStatus}
          />
        )}
      </SheetContent>
    </Sheet>
  );
}

function SheetBody({ period, delegueId, initialFrequency, initialStatus }: Omit<Props, "open" | "onOpenChange">) {
  const [freq, setFreq] = useState<Freq>(initialFrequency ?? "tous");
  const [status, setStatus] = useState<Status>(initialStatus ?? "conformes");
  const query = useQuery({
    queryKey: ["activity", "cpa-doctors", period ?? "current", delegueId ?? "all"],
    queryFn: () => api.cpaDoctors(period, delegueId),
  });
  const all = query.data?.doctors ?? [];
  const byFreq = all.filter((d) => freq === "tous" || d.frequency === freq);
  const okCount = byFreq.filter((d) => d.ok).length;
  const shown = byFreq.filter((d) => (status === "tous" ? true : status === "conformes" ? d.ok : !d.ok));
  const showDelegue = new Set(all.map((d) => d.delegue_name)).size > 1;

  return (
    <>
      <SheetHeader className="border-line border-b px-5 pt-5 pb-4">
        <p className="text-pine text-xs font-medium">CPA, médecins à la bonne fréquence</p>
        <SheetTitle className="font-display text-ink text-xl">
          {query.data ? capitalize(query.data.period_label) : "Chargement…"}
        </SheetTitle>
        <SheetDescription>
          {query.data
            ? `${okCount} sur ${byFreq.length} médecins ciblés vus à la bonne fréquence. Objectifs du laboratoire : F1 ${query.data.objectives.F1} %, F2 ${query.data.objectives.F2} %.`
            : "Médecins ciblés et nombre de visites du mois."}
        </SheetDescription>
      </SheetHeader>

      <div className="flex flex-col gap-2 px-5">
        <Segmented
          label="Fréquence"
          value={freq}
          onChange={setFreq}
          options={[["tous", "F1 et F2"], ["F1", "F1"], ["F2", "F2"]]}
        />
        <Segmented
          label="Statut"
          value={status}
          onChange={setStatus}
          options={[["conformes", "Bonne fréquence"], ["non_conformes", "Non conformes"], ["tous", "Tous"]]}
        />
      </div>

      <div className="px-5 pb-6">
        {query.isLoading && <LoadingState rows={5} />}
        {query.isError && <ErrorState error={query.error} onRetry={() => query.refetch()} />}
        {query.data && shown.length === 0 && (
          <p className="text-muted-foreground py-6 text-center text-sm">Aucun médecin dans cette liste.</p>
        )}
        <ul className="divide-line divide-y">
          {shown.map((d) => (
            <li key={d.doctor_id}>
              <Link
                to={`/medecins/${d.doctor_id}`}
                className="hover:bg-mint-wash/60 -mx-2 flex items-center gap-3 rounded-lg px-2 py-2.5"
              >
                <div className="min-w-0 flex-1">
                  <p className="text-ink truncate font-medium">{d.name}</p>
                  <p className="text-muted-foreground truncate text-xs">
                    {d.specialty}, {d.city}
                    {showDelegue && `, suivi par ${d.delegue_name}`}
                  </p>
                </div>
                <div className="flex shrink-0 flex-col items-end gap-1">
                  <div className="flex items-center gap-1.5">
                    <FrequencyBadge frequency={d.frequency} />
                    <StatusPill
                      dot={d.ok ? "bg-emerald-500" : d.visits === 0 ? "bg-rose-500" : "bg-amber-400"}
                      label={`${plural(d.visits, "visite")} sur ${d.expected}`}
                    />
                  </div>
                </div>
                <ChevronRight className="text-muted-foreground size-4 shrink-0" />
              </Link>
            </li>
          ))}
        </ul>
      </div>
    </>
  );
}

function Segmented<T extends string>({
  label,
  value,
  onChange,
  options,
}: {
  label: string;
  value: T;
  onChange: (v: T) => void;
  options: [T, string][];
}) {
  return (
    <div role="group" aria-label={label} className="border-line flex w-full rounded-lg border bg-white p-0.5 text-sm">
      {options.map(([key, text]) => (
        <button
          key={key}
          type="button"
          aria-pressed={value === key}
          onClick={() => onChange(key)}
          className={cn(
            "flex-1 cursor-pointer rounded-md px-2 py-1.5 font-medium transition-colors",
            value === key ? "bg-pine text-white" : "text-ink/70 hover:bg-mint-wash",
          )}
        >
          {text}
        </button>
      ))}
    </div>
  );
}
