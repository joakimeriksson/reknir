import React, { createContext, useContext, useState, useCallback, ReactNode } from 'react';
import { CheckCircle, XCircle, Info, X } from 'lucide-react';
import SimpleDialog from '@/components/SimpleDialog';

type ToastType = 'success' | 'error' | 'info';

interface Toast {
  id: number;
  message: string;
  type: ToastType;
}

interface ToastContextType {
  showToast: (message: string, type?: ToastType) => void;
  /** A box that stays until it is closed, for what the user has to act on. */
  showMessage: (title: string, message: string) => void;
}

const ToastContext = createContext<ToastContextType | undefined>(undefined);

let nextId = 0;

export const useToast = () => {
  const context = useContext(ToastContext);
  if (!context) {
    throw new Error('useToast must be used within a ToastProvider');
  }
  return context;
};

interface ToastProviderProps {
  children: ReactNode;
}

const toastConfig = {
  success: {
    icon: CheckCircle,
    classes: 'bg-green-100 text-green-800 border-green-300',
    iconClass: 'text-green-500',
  },
  error: {
    icon: XCircle,
    classes: 'bg-red-100 text-red-800 border-red-300',
    iconClass: 'text-red-500',
  },
  info: {
    icon: Info,
    classes: 'bg-blue-100 text-blue-800 border-blue-300',
    iconClass: 'text-blue-500',
  },
};

export const ToastProvider: React.FC<ToastProviderProps> = ({ children }) => {
  const [toasts, setToasts] = useState<Toast[]>([]);

  const [box, setBox] = useState<{ title: string; message: string } | null>(null);
  const closeBox = useCallback(() => setBox(null), []);
  const showMessage = useCallback((title: string, message: string) => setBox({ title, message }), []);

  const removeToast = useCallback((id: number) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const showToast = useCallback((message: string, type: ToastType = 'success') => {
    const id = nextId++;
    setToasts((prev) => [...prev, { id, message, type }]);
    // long enough to read a message that says what to do
    setTimeout(() => removeToast(id), Math.max(4000, message.length * 70));
  }, [removeToast]);

  return (
    <ToastContext.Provider value={{ showToast, showMessage }}>
      {children}
      <div className="fixed top-4 left-1/2 transform -translate-x-1/2 z-50 flex flex-col items-center gap-2 pointer-events-none">
        {toasts.map((toast) => {
          const config = toastConfig[toast.type];
          const Icon = config.icon;
          return (
            <div
              key={toast.id}
              className={`pointer-events-auto flex items-center gap-3 px-4 py-3 rounded-lg shadow-lg border max-w-xl animate-slide-in ${config.classes}`}
            >
              <Icon className={`w-5 h-5 flex-shrink-0 ${config.iconClass}`} />
              <span className="text-sm font-medium">{toast.message}</span>
              <button
                onClick={() => removeToast(toast.id)}
                className="ml-2 flex-shrink-0 opacity-60 hover:opacity-100 transition-opacity"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          );
        })}
      </div>
      {box && (
        <SimpleDialog
          title={box.title}
          tone="info"
          icon={Info}
          widthClass="max-w-md"
          onClose={closeBox}
          footer={
            <button type="button" onClick={closeBox} className="btn btn-primary">
              Stäng
            </button>
          }
        >
          <p className="text-gray-700">{box.message}</p>
        </SimpleDialog>
      )}
    </ToastContext.Provider>
  );
};
