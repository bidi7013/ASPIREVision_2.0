import { createContext, useCallback, useContext, useRef, useState, type ReactNode } from 'react';

interface Toast {
  id: number;
  title: string;
  message: string;
  tone: 'info' | 'error';
  onClick?: () => void;
}

type Show = (toast: Omit<Toast, 'id' | 'tone'> & { tone?: Toast['tone']; ms?: number }) => void;

const ToastContext = createContext<Show | null>(null);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const next = useRef(1);

  const show = useCallback<Show>(({ ms = 7000, tone = 'info', ...toast }) => {
    const id = next.current++;
    setToasts((list) => [...list, { ...toast, id, tone }]);
    window.setTimeout(() => setToasts((list) => list.filter((t) => t.id !== id)), ms);
  }, []);

  return (
    <ToastContext.Provider value={show}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {toasts.map((t) =>
          t.onClick ? (
            <button key={t.id} className={`toast ${t.tone}`} onClick={t.onClick}>
              <b>{t.title}</b>
              <span>{t.message}</span>
            </button>
          ) : (
            <div key={t.id} className={`toast ${t.tone}`}>
              <b>{t.title}</b>
              <span>{t.message}</span>
            </div>
          ),
        )}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): Show {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error('useToast must be used inside ToastProvider');
  return ctx;
}
