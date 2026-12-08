"use client";

import { createContext, useCallback, useContext, useState, type ReactNode } from "react";

import { Icon } from "./Icon";

type Toast = { id: number; message: string };

const ToastContext = createContext<(message: string) => void>(() => {});

/** Shows a short confirmation ("Run started"). Outside a ToastProvider it does nothing. */
export function useToast() {
  return useContext(ToastContext);
}

const SHOWN_MS = 3500;

/**
 * Confirmations in the corner of the screen. Screen readers hear them through a polite live
 * region; nothing has to be dismissed, and the action's own page shows the result as well.
 */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const show = useCallback((message: string) => {
    const id = Date.now() + Math.random();
    setToasts((all) => [...all.slice(-2), { id, message }]);
    setTimeout(() => setToasts((all) => all.filter((t) => t.id !== id)), SHOWN_MS);
  }, []);
  return (
    <ToastContext.Provider value={show}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed right-4 bottom-4 z-50 flex flex-col items-end gap-2">
        {toasts.map((t) => (
          <p
            key={t.id}
            className="flex animate-slide-up items-center gap-2.5 rounded-xl bg-slate-900 py-3 pr-5 pl-3 text-sm font-medium text-white shadow-lifted"
          >
            <span aria-hidden="true" className="grid size-6 place-items-center rounded-full bg-emerald-500 text-white">
              <Icon name="check" className="size-3.5" />
            </span>
            {t.message}
          </p>
        ))}
      </div>
    </ToastContext.Provider>
  );
}
