import React from "react"

interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  label?: string
  error?: string
  helperText?: string
}

export function Input({ label, error, helperText, className = "", id, ...props }: InputProps) {
  const inputId = id || label?.toLowerCase().replace(/\s+/g, "-")
  
  return (
    <div className="w-full">
      {label && (
        <label htmlFor={inputId} className="block text-sm font-medium text-fillip-purple-700 mb-1">
          {label}
        </label>
      )}
      <input
        id={inputId}
        className={`
          w-full px-3 py-2 border rounded-md shadow-sm
          placeholder:text-fillip-purple-400
          focus:outline-none focus:ring-2 focus:ring-fillip-purple-500 focus:border-transparent
          disabled:bg-fillip-purple-50 disabled:cursor-not-allowed
          ${error ? "border-red-300 text-red-900" : "border-fillip-purple-300 text-fillip-purple-900"}
          ${className}
        `}
        aria-invalid={error ? "true" : "false"}
        aria-describedby={error ? `${inputId}-error` : helperText ? `${inputId}-helper` : undefined}
        {...props}
      />
      {error && (
        <p id={`${inputId}-error`} className="mt-1 text-sm text-red-600" role="alert">
          {error}
        </p>
      )}
      {helperText && !error && (
        <p id={`${inputId}-helper`} className="mt-1 text-sm text-fillip-purple-500">
          {helperText}
        </p>
      )}
    </div>
  )
}