/**
 * Encadré « Ce qui fonctionne dans cette démonstration » des demandes de fiches médecins :
 * en direct (marche vraiment, sur nos données fictives), simulé, ou à intégrer dans le vrai NOOR.
 */
import { DemoStatus, type DemoStatusKind } from "@/components/shared/DemoStatus";
import { cn } from "@/lib/utils";

const ITEMS: { status: DemoStatusKind; text: string }[] = [
  { status: "direct", text: "Lecture de la carte, recherche des doublons dans les 860 fiches, file de validation, création et mise à jour champ par champ." },
  { status: "simule", text: "Médecins et comptes fictifs, connexion sans mot de passe réel, pas de notification : le délégué voit la décision dans « Mes demandes »." },
  { status: "a_integrer", text: "Lecture et écriture dans la base médecins du vrai NOOR, droits des comptes administrateurs, notification push au délégué." },
];

export function RequestDemoScope({ className }: { className?: string }) {
  return (
    <details className={cn("border-line group rounded-xl border bg-white px-4 py-3", className)}>
      <summary className="text-ink flex cursor-pointer flex-wrap items-center gap-2 text-sm font-medium">
        Ce qui fonctionne dans cette démonstration
        <span className="flex flex-wrap gap-1.5">
          <DemoStatus status="direct" />
          <DemoStatus status="simule" />
          <DemoStatus status="a_integrer" />
        </span>
      </summary>
      <ul className="mt-3 space-y-2">
        {ITEMS.map((item) => (
          <li key={item.status}>
            <DemoStatus status={item.status} text={item.text} />
          </li>
        ))}
      </ul>
    </details>
  );
}
