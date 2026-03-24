/**
 * Toast notification component for displaying errors and messages
 */

import * as React from "react";
import { X } from "lucide-react";
import { cn } from "@/lib/utils";

interface ToastProps {
  id: string;
  message: string;
  fullMessage?: string;
  onClose: (id: string) => void;
}

export function Toast({ id, message, fullMessage, onClose }: ToastProps) {
  const [isExpanded, setIsExpanded] = React.useState(false);

  return (
    <div
      className={cn(
        "mb-2 flex cursor-pointer flex-col rounded-lg bg-red-500 shadow-lg transition-all hover:bg-red-600",
        "w-[calc(100vw-2rem)] md:w-[29rem]",
        isExpanded && "md:w-[34rem]",
      )}
      style={{
        pointerEvents: "auto",
        marginBottom: "0.5rem",
        backgroundColor: "#ef4444",
        color: "white",
        padding: "1rem",
        borderRadius: "0.5rem",
        boxShadow: "0 10px 15px -3px rgba(0, 0, 0, 0.1)",
        cursor: "pointer",
        display: "flex",
        flexDirection: "column",
        maxWidth: "calc(100vw - 2rem)",
      }}
      onClick={() => fullMessage && setIsExpanded(!isExpanded)}
    >
      <div
        style={{
          display: "flex",
          alignItems: "flex-start",
          justifyContent: "space-between",
        }}
      >
        <div style={{ flex: 1, paddingRight: "0.5rem", minWidth: 0 }}>
          <p
            style={{
              fontSize: "0.875rem",
              fontWeight: 500,
              color: "white",
              margin: 0,
              wordBreak: "break-word",
            }}
          >
            {message}
          </p>
          {isExpanded && fullMessage && (
            <pre
              style={{
                marginTop: "0.5rem",
                maxHeight: "19rem",
                overflow: "auto",
                borderRadius: "0.25rem",
                backgroundColor: "rgba(0, 0, 0, 0.2)",
                padding: "0.625rem",
                fontSize: "0.875rem",
                color: "white",
                whiteSpace: "pre-wrap",
                wordBreak: "break-word",
                maxWidth: "100%",
                overflowWrap: "break-word",
              }}
            >
              {fullMessage}
            </pre>
          )}
        </div>
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            onClose(id);
          }}
          style={{
            color: "rgba(255, 255, 255, 0.8)",
            background: "none",
            border: "none",
            cursor: "pointer",
            padding: 0,
          }}
          aria-label="Close"
        >
          <X style={{ width: "1.25rem", height: "1.25rem" }} />
        </button>
      </div>
    </div>
  );
}

interface ToastContainerProps {
  toasts: Array<{
    id: string;
    message: string;
    fullMessage?: string;
  }>;
  onClose: (id: string) => void;
}

export function ToastContainer({ toasts, onClose }: ToastContainerProps) {
  return (
    <div
      className="pointer-events-none fixed bottom-4 left-2 right-2 z-50 flex flex-col items-center md:items-end md:left-auto md:right-4"
      style={{
        position: "fixed",
        bottom: "1rem",
        zIndex: 9999,
        pointerEvents: "none",
      }}
    >
      {toasts.map((toast) => (
        <Toast key={toast.id} {...toast} onClose={onClose} />
      ))}
    </div>
  );
}
