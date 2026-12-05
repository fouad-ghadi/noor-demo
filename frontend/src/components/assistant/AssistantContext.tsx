/**
 * Contexte de la page courante, transmis au panneau « Assistant NOOR ».
 *
 * Chaque page déclare ce qu'elle affiche avec `usePageContext(...)` :
 *   usePageContext({ page: "doctor_detail", title: "Dr Bennani", doctorId: 12 })
 *
 * Le panneau assistant (AssistantPanel) reçoit ce contexte en props. Plus tard,
 * l'assistant IA s'en servira pour répondre « dans le contexte » : par exemple
 * proposer les produits adaptés au médecin affiché, ou pré-remplir un compte-rendu.
 */
import { createContext, useCallback, useContext, useEffect, useState, type Dispatch, type ReactNode, type SetStateAction } from "react";

import type { AskResponse } from "@/api/ai";
import { useAuth } from "@/auth/AuthContext";

export type PageName =
  | "dashboard"
  | "team"
  | "doctors"
  | "doctor_detail"
  | "doctor_form"
  | "planning"
  | "visit_report"
  | "products"
  | "product_detail"
  | "objectives"
  | "stats"
  | "sales"
  | "pharmacovigilance"
  | "other";

export interface PageContext {
  page: PageName;
  title: string;
  doctorId?: number;
  visitId?: number;
  productId?: number;
  delegueId?: number;
}

/** Un échange avec l'assistant : la question, puis la réponse (ou l'erreur). */
export interface Exchange {
  question: string;
  response?: AskResponse;
  error?: string;
}

interface AssistantState {
  context: PageContext;
  setContext: (ctx: PageContext) => void;
  open: boolean;
  setOpen: (open: boolean) => void;
  /** La conversation est gardée ici (et non dans le panneau) : elle survit à la fermeture du panneau,
   *  par exemple quand on clique sur un médecin de la liste puis qu'on rouvre l'assistant. */
  exchanges: Exchange[];
  setExchanges: Dispatch<SetStateAction<Exchange[]>>;
}

const DEFAULT_CONTEXT: PageContext = { page: "other", title: "NOOR" };
const AssistantCtx = createContext<AssistantState | null>(null);

export function AssistantProvider({ children }: { children: ReactNode }) {
  const [context, setContext] = useState<PageContext>(DEFAULT_CONTEXT);
  const [open, setOpen] = useState(false);
  // Conversation rangée avec l'identifiant de son auteur : si une autre personne se connecte,
  // elle repart d'une conversation vide (on ne montre pas les chiffres du compte précédent)
  const userId = useAuth().user?.id;
  const [store, setStore] = useState<{ owner: number | undefined; list: Exchange[] }>({ owner: undefined, list: [] });
  const exchanges = store.owner === userId ? store.list : [];
  const setExchanges: Dispatch<SetStateAction<Exchange[]>> = useCallback(
    (update) =>
      setStore((prev) => {
        const current = prev.owner === userId ? prev.list : [];
        return { owner: userId, list: typeof update === "function" ? update(current) : update };
      }),
    [userId],
  );
  return (
    <AssistantCtx.Provider value={{ context, setContext, open, setOpen, exchanges, setExchanges }}>
      {children}
    </AssistantCtx.Provider>
  );
}

export function useAssistant(): AssistantState {
  const ctx = useContext(AssistantCtx);
  if (!ctx) throw new Error("useAssistant doit être utilisé dans <AssistantProvider>");
  return ctx;
}

/** À appeler dans chaque page pour déclarer le contexte courant. */
export function usePageContext(ctx: PageContext) {
  const { setContext } = useAssistant();
  const { page, title, doctorId, visitId, productId, delegueId } = ctx;
  useEffect(() => {
    setContext({ page, title, doctorId, visitId, productId, delegueId });
  }, [setContext, page, title, doctorId, visitId, productId, delegueId]);
}
