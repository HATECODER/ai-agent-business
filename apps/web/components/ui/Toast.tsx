"use client";

import { CheckCircle2, Info, X, XCircle } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";

type Tone = "success" | "info" | "error";
interface ToastItem { id: number; tone: Tone; title: string; description?: string; leaving?: boolean; }
type Push = (toast: { tone?: Tone; title: string; description?: string }) => void;

const ToastContext = createContext<Push>(() => undefined);
const ICONS = { success: CheckCircle2, info: Info, error: XCircle } as const;
const LIFETIME_MS = 4200;
const EXIT_MS = 200;

/** Short confirmations ("Copied", "Saved") in one polite live region, bottom right. */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const nextId = useRef(1);
  const timers = useRef(new Map<number, ReturnType<typeof setTimeout>>());

  const dismiss = useCallback((id: number) => {
    setItems(list => list.map(item => item.id === id ? { ...item, leaving: true } : item));
    setTimeout(() => setItems(list => list.filter(item => item.id !== id)), EXIT_MS);
    const timer = timers.current.get(id);
    if (timer) { clearTimeout(timer); timers.current.delete(id); }
  }, []);

  const push = useCallback<Push>(({ tone = "success", title, description }) => {
    const id = nextId.current++;
    setItems(list => [...list.slice(-3), { id, tone, title, description }]);
    timers.current.set(id, setTimeout(() => dismiss(id), LIFETIME_MS));
  }, [dismiss]);

  useEffect(() => {
    const pending = timers.current;
    return () => pending.forEach(timer => clearTimeout(timer));
  }, []);

  return <ToastContext.Provider value={push}>
    {children}
    <div className="toast-region" role="status" aria-live="polite" aria-label="Notifications">
      {items.map(item => {
        const Icon = ICONS[item.tone];
        return <div key={item.id} className={`toast ${item.tone}${item.leaving ? " leaving" : ""}`}>
          <Icon className="toast-icon" aria-hidden="true" size={18} />
          <div className="toast-text"><strong>{item.title}</strong>{item.description && <span>{item.description}</span>}</div>
          <button type="button" className="icon-button small" aria-label="Dismiss notification" onClick={() => dismiss(item.id)}><X size={16} aria-hidden="true" /></button>
        </div>;
      })}
    </div>
  </ToastContext.Provider>;
}

export function useToast(): Push {
  return useContext(ToastContext);
}
