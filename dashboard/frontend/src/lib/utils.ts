export function formatDate(dateString: string | null | undefined): string {
  if (!dateString) return "—"
  try {
    return new Date(dateString).toLocaleString()
  } catch {
    return dateString
  }
}

export function formatRelativeTime(dateString: string | null | undefined): string {
  if (!dateString) return "—"
  try {
    const date = new Date(dateString)
    const now = new Date()
    const diffMs = date.getTime() - now.getTime()
    const diffMins = Math.round(diffMs / 60000)
    const diffHours = Math.round(diffMs / 3600000)
    const diffDays = Math.round(diffMs / 86400000)

    if (diffMs < 0) {
      if (diffHours < -24) return `${Math.abs(diffDays)} days ago`
      if (diffHours < -1) return `${Math.abs(diffHours)} hours ago`
      return `${Math.abs(diffMins)} minutes ago`
    } else {
      if (diffDays > 1) return `in ${diffDays} days`
      if (diffHours > 1) return `in ${diffHours} hours`
      return `in ${diffMins} minutes`
    }
  } catch {
    return dateString
  }
}

export function truncate(str: string, length: number): string {
  if (!str) return ""
  if (str.length <= length) return str
  return str.slice(0, length) + "..."
}

export function getStatusColor(status: string): "default" | "success" | "warning" | "danger" | "info" {
  switch (status?.toLowerCase()) {
    case "published":
    case "completed":
    case "imported":
    case "connected":
      return "success"
    case "draft":
    case "scheduled":
    case "pending":
    case "publishing":
      return "warning"
    case "failed":
    case "error":
      return "danger"
    case "cancelled":
    case "skipped":
    case "unpublished":
      return "default"
    default:
      return "info"
  }
}

export const PLATFORM_LABELS: Record<string, string> = {
  blog: "Blog",
  linkedin: "LinkedIn",
  facebook: "Facebook",
  instagram: "Instagram",
  x: "X (Twitter)",
  youtube: "YouTube",
}

export function platformLabel(platform: string | null | undefined): string {
  if (!platform) return "—"
  return PLATFORM_LABELS[platform.toLowerCase()] || platform
}

export function generateIdempotencyKey(prefix = "dash"): string {
  const random =
    typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
  return `${prefix}-${random}`
}

function validTimezone(timeZone: string | undefined | null): string {
  const candidate = (timeZone || "").trim()
  if (!candidate) return "UTC"
  try {
    new Intl.DateTimeFormat("en-US", { timeZone: candidate }).format(new Date())
    return candidate
  } catch {
    return "UTC"
  }
}

export function formatInTimezone(
  dateString: string | null | undefined,
  timeZone?: string | null
): string {
  if (!dateString) return "—"
  try {
    const date = new Date(dateString)
    if (Number.isNaN(date.getTime())) return dateString
    return new Intl.DateTimeFormat(undefined, {
      timeZone: validTimezone(timeZone),
      year: "numeric",
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    }).format(date)
  } catch {
    return formatDate(dateString)
  }
}

/** Current wall-clock time in a timezone as a `datetime-local` value. */
export function nowPlusInZone(minutesAhead: number, timeZone?: string | null): string {
  const tz = validTimezone(timeZone)
  const target = new Date(Date.now() + minutesAhead * 60000)
  try {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: tz,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    }).formatToParts(target)
    const get = (type: string) =>
      parts.find((part) => part.type === type)?.value || "00"
    return `${get("year")}-${get("month")}-${get("day")}T${get("hour")}:${get("minute")}`
  } catch {
    const local = new Date(target.getTime() - target.getTimezoneOffset() * 60000)
    return local.toISOString().slice(0, 16)
  }
}

/** Convert a `datetime-local` value understood in `timeZone` to an ISO UTC string. */
export function zonedInputToUtcIso(local: string, timeZone?: string | null): string {
  const tz = validTimezone(timeZone)
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(local)
  if (!match) return local
  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  const hour = Number(match[4])
  const minute = Number(match[5])
  const wallAsUtc = Date.UTC(year, month - 1, day, hour, minute, 0)
  let guess = wallAsUtc
  try {
    for (let i = 0; i < 3; i++) {
      const parts = new Intl.DateTimeFormat("en-US", {
        timeZone: tz,
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hourCycle: "h23",
      }).formatToParts(new Date(guess))
      const get = (type: string) =>
        Number(parts.find((part) => part.type === type)?.value || 0)
      const asIfUtc = Date.UTC(
        get("year"),
        get("month") - 1,
        get("day"),
        get("hour"),
        get("minute"),
        get("second")
      )
      const diff = wallAsUtc - asIfUtc
      guess += diff
      if (diff === 0) break
    }
    return new Date(guess).toISOString()
  } catch {
    return new Date(wallAsUtc).toISOString()
  }
}

export function summarizeValidationError(errors: unknown): string[] {
  if (!Array.isArray(errors)) return []
  return errors
    .map((item: any) => {
      const loc = Array.isArray(item?.loc) ? item.loc.slice(1).join(".") : ""
      const msg = typeof item?.msg === "string" ? item.msg : ""
      return loc ? `${loc}: ${msg}` : msg
    })
    .filter(Boolean)
}
