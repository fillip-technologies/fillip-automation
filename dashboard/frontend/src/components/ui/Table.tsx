import React from "react"

interface TableProps {
  children: React.ReactNode
  className?: string
}

export function Table({ children, className = "" }: TableProps) {
  return <div className={`overflow-x-auto ${className}`}><table className="w-full">{children}</table></div>
}

export function TableHeader({ children, className = "" }: TableProps) {
  return <thead className={`bg-fillip-purple-50 ${className}`}>{children}</thead>
}

export function TableBody({ children, className = "" }: TableProps) {
  return <tbody className={`divide-y divide-border ${className}`}>{children}</tbody>
}

export function TableRow({ children, className = "", ...props }: React.HTMLAttributes<HTMLTableRowElement>) {
  return <tr className={`${className}`} {...props}>{children}</tr>
}

export function Th({ children, className = "", ...props }: React.ThHTMLAttributes<HTMLTableCellElement>) {
  return (
    <th className={`px-4 py-3 text-left text-xs font-semibold text-fillip-purple-600 uppercase tracking-wider ${className}`} {...props}>
      {children}
    </th>
  )
}

export function Td({ children, className = "", ...props }: React.TdHTMLAttributes<HTMLTableCellElement>) {
  return <td className={`px-4 py-3 text-sm text-fillip-purple-800 ${className}`} {...props}>{children}</td>
}