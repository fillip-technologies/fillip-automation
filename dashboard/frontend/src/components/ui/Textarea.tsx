import React from "react"

interface TextareaProps extends React.TextareaHTMLAttributes<HTMLTextAreaElement> {
  label?: string
  error?: string
  helperText?: string
}

export function Textarea({ label, error, helperText, className = "", id, ...props }: TextareaProps) {
  const textareaId = id || label?.toLowerCase().replace(/\s+/g, "-")
  
  return (
    <div className="w-full">
      {label && (
        <label htmlFor={textareaId} className="block text-sm font-medium text-fillip-purple-700 mb-1">
          {label}
        </label>
      )}
      <textarea
        id={textareaId}
        className={`
          w-full px-3 py-2 border rounded-md shadow-sm
          placeholder:text-fillip-purple-400
          focus:outline-none focus:ring-2 focus:ring-fillip-purple-500 focus:border-transparent
          disabled:bg-fillip-purple-50 disabled:cursor-not-allowed
          resize-y min-h-[100px]
          ${error ? "border-red-300 text-red-900" : "border-fillip-purple-300 text-fillip-purple-900"}
          ${className}
        `}
        aria-invalid={error ? "true" : "false"}
        aria-describedby={error ? `${textareaId}-error` : helperText ? `${textareaId}-helper` : undefined}
        {...props}
      />
      {error && (
        <p id={`${textareaId}-error`} className="mt-1 text-sm text-red-600" role="alert">
          {error}
        </p>
      )}
      {helperText && !error && (
        <p id={`${textareaId}-helper`} className="mt-1 text-sm text-fillip-purple-500">
          {helperText}
        </p>
      )}
    </div>
  )
}