/**
 * Demandes de fiches médecins : le délégué propose, l'administrateur CRM valide.
 * Backend : app/api/doctor_requests.py et app/services/doctor_request_service.py.
 */
import type { DuplicateMatch } from "./ai";
import { apiDownload, apiRequest } from "./client";
import type { DoctorInput } from "./types";

export type DoctorRequestStatus = "en_attente" | "validee" | "refusee";

export interface DoctorRequest {
  id: number;
  delegue_id: number;
  delegue_name: string;
  delegue_region: string;
  created_at: string;
  source: "carte_de_visite" | "manuel" | "import";
  kind: "creation" | "modification";   // modification : le délégué a cliqué « Modifier » sur une fiche
  target_doctor_id: number | null;     // fiche à modifier
  target_doctor_name: string | null;
  doctor: DoctorInput;            // fiche proposée par le délégué
  doctor_name: string;            // « Dr Prénom Nom » tel que soumis
  has_image: boolean;
  uncertain_fields: string[];
  message: string | null;
  status: DoctorRequestStatus;
  decision: "creation" | "mise_a_jour" | null;
  doctor_id: number | null;       // fiche créée ou mise à jour
  result_doctor_name: string | null;
  reviewer_name: string | null;
  reviewed_at: string | null;
  rejection_reason: string | null;
  applied_changes: { label: string; old: string | null; new: string | null }[] | null;
  possible_duplicates: number;
}

/** Une ligne du tableau « fiche actuelle / demande ». */
export interface FieldComparison {
  field: string;
  label: string;
  current: string | number | null;
  proposed: string | number | null;
  current_display: string;   // valeur lisible (« Hors cible », « mar., jeu. »...) ; "" = vide
  proposed_display: string;
  action: "ajout" | "remplacement" | "orthographe" | "identique" | "suppression";
  selected: boolean;
}

export interface RequestCandidate extends DuplicateMatch {
  comparison: FieldComparison[];
}

export interface DoctorRequestDetail extends DoctorRequest {
  raw_text: string | null;
  image: string | null;
  candidates: RequestCandidate[];
  changes: FieldComparison[];  // demande de modification : ce qui change, champ par champ
}

export interface DoctorRequestInput {
  doctor: DoctorInput & { source: string };
  raw_text?: string | null;
  image?: string | null;
  uncertain_fields?: string[];
  message?: string | null;
  target_doctor_id?: number | null;  // demande de modification d'une fiche existante
}

export const requestsApi = {
  list: () => apiRequest<DoctorRequest[]>("GET", "/doctor-requests"),
  get: (id: number) => apiRequest<DoctorRequestDetail>("GET", `/doctor-requests/${id}`),
  submit: (data: DoctorRequestInput) => apiRequest<DoctorRequest>("POST", "/doctor-requests", data),
  create: (id: number) => apiRequest<DoctorRequest>("POST", `/doctor-requests/${id}/create`),
  update: (id: number, doctor_id: number, fields: string[]) =>
    apiRequest<DoctorRequest>("POST", `/doctor-requests/${id}/update`, { doctor_id, fields }),
  reject: (id: number, reason: string) => apiRequest<DoctorRequest>("POST", `/doctor-requests/${id}/reject`, { reason }),
  /** Fichier Excel au format du tableau de création du laboratoire (toutes les demandes, ou une seule). */
  exportCreationTable: (request_id?: number) =>
    apiDownload(
      `/doctor-requests/export.xlsx${request_id ? `?request_id=${request_id}` : ""}`,
      request_id ? `tableau_creation_demande_${request_id}.xlsx` : "tableau_creation_medecins.xlsx",
    ),
};

/** Statut affiché (point de couleur + libellé, comme les autres statuts de NOOR). */
export const REQUEST_STATUS: Record<DoctorRequestStatus, { label: string; dot: string }> = {
  en_attente: { label: "En attente de validation", dot: "bg-amber-400" },
  validee: { label: "Validée", dot: "bg-emerald-500" },
  refusee: { label: "Refusée", dot: "bg-rose-500" },
};
