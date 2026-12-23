import React from "react"
import {
  AlertTriangle,
  CheckCircle2,
  Info,
  Loader2,
  RefreshCw,
  X,
  XCircle,
} from "lucide-react"
import { Button, Modal } from "./ui"

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string
  description?: string
  actions?: React.ReactNode
}) {
  return (
    <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-3 mb-6">
      <div>
        <h1 className="text-2xl font-semibold text-fillip-purple-900">{title}</h1>
        {description && (
          <p className="text-sm text-fillip-purple-600 mt-1 max-w-3xl">{description}</p>
        )}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  )
}

const alertStyles: Record<string, string> = {
  error: "bg-red-50 border-red-200 text-red-800",
  success: "bg-green-50 border-green-200 text-green-800",
  warning: "bg-yellow-50 border-yellow-200 text-yellow-900",
  info: "bg-fillip-purple-100 border-fillip-purple-200 text-fillip-purple-800",
}

const alertIcons: Record<string, React.ReactNode> = {
  error: <XCircle className="w-4 h-4 mt-0.5 flex-shrink-0" />,
  success: <CheckCircle2 className="w-4 h-4 mt-0.5 flex-shrink-0" />,
  warning: <AlertTriangle className="w-4 h-4 mt-0.5 flex-shrink-0" />,
  info: <Info className="w-4 h-4 mt-0.5 flex-shrink-0" />,
}

export function Alert({
  variant = "info",
  title,
  children,
  onDismiss,
  className = "",
}: {
  variant?: "error" | "success" | "warning" | "info"
  title?: string
  children?: React.ReactNode
  onDismiss?: () => void
  className?: string
}) {
  return (
    <div
      role={variant === "error" ? "alert" : "status"}
      className={`flex items-start gap-2 rounded-md border px-3 py-2 text-sm ${alertStyles[variant]} ${className}`}
    >
      {alertIcons[variant]}
      <div className="flex-1 min-w-0">
        {title && <p className="font-semibold">{title}</p>}
        {children && <div className="break-words">{children}</div>}
      </div>
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss message"
          className="opacity-60 hover:opacity-100"
        >
          <X className="w-4 h-4" />
        </button>
      )}
    </div>
  )
}

export function LoadingState({ label = "Loading..." }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-2 py-12 text-fillip-purple-600" role="status">
      <Loader2 className="w-5 h-5 animate-spin" />
      <span className="text-sm">{label}</span>
    </div>
  )
}

export function ErrorState({
  message,
  onRetry,
}: {
  message: string
  onRetry?: () => void
}) {
  return (
    <div className="rounded-lg border border-red-200 bg-red-50 p-6 text-center">
      <XCircle className="w-8 h-8 text-red-500 mx-auto mb-2" />
      <p className="text-sm font-medium text-red-800">{message}</p>
      {onRetry && (
        <Button variant="outline" size="sm" className="mt-3" onClick={onRetry}>
          <RefreshCw className="w-4 h-4 mr-1" />
          Try again
        </Button>
      )}
    </div>
  )
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string
  description?: string
  action?: React.ReactNode
}) {
  return (
    <div className="text-center py-10 px-4">
      <p className="text-sm font-medium text-fillip-purple-800">{title}</p>
      {description && <p className="text-sm text-fillip-purple-500 mt-1">{description}</p>}
      {action && <div className="mt-4 flex justify-center">{action}</div>}
    </div>
  )
}

export function ConfirmDialog({
  isOpen,
  title,
  message,
  confirmLabel = "Confirm",
  cancelLabel = "Cancel",
  danger = true,
  loading = false,
  onConfirm,
  onClose,
  children,
}: {
  isOpen: boolean
  title: string
  message?: React.ReactNode
  confirmLabel?: string
  cancelLabel?: string
  danger?: boolean
  loading?: boolean
  onConfirm: () => void
  onClose: () => void
  children?: React.ReactNode
}) {
  return (
    <Modal isOpen={isOpen} onClose={loading ? () => {} : onClose} title={title} size="sm">
      <div className="space-y-4">
        {message && <div className="text-sm text-fillip-purple-800">{message}</div>}
        {children}
        <div className="flex justify-end gap-2 pt-2">
          <Button variant="outline" onClick={onClose} disabled={loading}>
            {cancelLabel}
          </Button>
          <Button
            variant={danger ? "danger" : "primary"}
            onClick={onConfirm}
            loading={loading}
            disabled={loading}
          >
            {confirmLabel}
          </Button>
        </div>
      </div>
    </Modal>
  )
}

export function StatCard({
  label,
  value,
  hint,
  accent = "default",
}: {
  label: string
  value: React.ReactNode
  hint?: string
  accent?: "default" | "success" | "warning" | "danger"
}) {
  const accents: Record<string, string> = {
    default: "text-fillip-purple-900",
    success: "text-green-700",
    warning: "text-yellow-700",
    danger: "text-red-700",
  }
  return (
    <div className="bg-white rounded-lg border border-border shadow-sm px-4 py-3">
      <p className="text-xs font-medium uppercase tracking-wide text-fillip-purple-500">
        {label}
      </p>
      <p className={`text-2xl font-semibold mt-1 ${accents[accent]}`}>{value}</p>
      {hint && <p className="text-xs text-fillip-purple-500 mt-1">{hint}</p>}
    </div>
  )
}
