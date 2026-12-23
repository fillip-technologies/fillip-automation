import React, { useCallback, useEffect, useMemo, useState } from "react"
import { Link } from "react-router-dom"
import {
  Calendar,
  ChevronLeft,
  ChevronRight,
  Clock,
  Play,
  RefreshCw,
  RotateCcw,
  XCircle,
} from "lucide-react"
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Modal,
  Select,
  Table,
  TableBody,
  TableHeader,
  TableRow,
  Td,
  Th,
} from "../components/ui"
import {
  Alert,
  ConfirmDialog,
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
} from "../components/Feedback"
import { api, errorMessage } from "../lib/api"
import {
  formatInTimezone,
  formatRelativeTime,
  getStatusColor,
  nowPlusInZone,
  platformLabel,
  truncate,
  zonedInputToUtcIso,
} from "../lib/utils"

const DEFAULT_TIMEZONES = [
  "UTC",
  "Asia/Kolkata",
  "Asia/Dubai",
  "Asia/Singapore",
  "Europe/London",
  "Europe/Berlin",
  "America/New_York",
  "America/Chicago",
  "America/Los_Angeles",
  "Australia/Sydney",
]

const KIND_OPTIONS = [
  { value: "all", label: "Blogs + Social" },
  { value: "blog", label: "Blogs only" },
  { value: "social", label: "Social only" },
]

const STATUS_OPTIONS = [
  { value: "all", label: "All statuses" },
  { value: "scheduled", label: "Scheduled" },
  { value: "failed", label: "Failed" },
  { value: "published", label: "Published" },
  { value: "cancelled", label: "Cancelled" },
]

const PLATFORM_COLORS: Record<string, string> = {
  blog: "bg-fillip-purple-600",
  linkedin: "bg-blue-600",
  facebook: "bg-blue-700",
  instagram: "bg-pink-600",
  x: "bg-gray-800",
  youtube: "bg-red-600",
}

function dateKeyInZone(iso: string | null | undefined, timeZone: string): string {
  if (!iso) return ""
  try {
    const parts = new Intl.DateTimeFormat("en-CA", {
      timeZone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).formatToParts(new Date(iso))
    const get = (type: string) => parts.find((part) => part.type === type)?.value || ""
    return `${get("year")}-${get("month")}-${get("day")}`
  } catch {
    return ""
  }
}

export default function ScheduledPostsPage() {
  const [items, setItems] = useState<any[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [settings, setSettings] = useState<any>(null)

  const [kind, setKind] = useState("all")
  const [status, setStatus] = useState("all")
  const [selectedDay, setSelectedDay] = useState<string | null>(null)

  const today = new Date()
  const [monthCursor, setMonthCursor] = useState({ year: today.getFullYear(), month: today.getMonth() })

  const [rescheduleTarget, setRescheduleTarget] = useState<any>(null)
  const [rescheduleAt, setRescheduleAt] = useState("")
  const [rescheduleTz, setRescheduleTz] = useState("UTC")
  const [rescheduleError, setRescheduleError] = useState<string | null>(null)
  const [rescheduling, setRescheduling] = useState(false)

  const [cancelTarget, setCancelTarget] = useState<any>(null)
  const [cancelling, setCancelling] = useState(false)

  const [retryTarget, setRetryTarget] = useState<any>(null)
  const [retrying, setRetrying] = useState(false)

  const [processOpen, setProcessOpen] = useState(false)
  const [processing, setProcessing] = useState(false)
  const [processResult, setProcessResult] = useState<any>(null)

  const defaultTz = settings?.scheduler_timezone || settings?.timezone?.default || "UTC"

  const timezoneOptions = useMemo(() => {
    const opts: string[] = settings?.timezone?.options || DEFAULT_TIMEZONES
    return opts.map((tz: string) => ({ value: tz, label: tz }))
  }, [settings])

  const fetchSchedule = useCallback(async () => {
    try {
      setLoading(true)
      setError(null)
      const data = await api.scheduledPosts.calendar({
        kind,
        status,
        limit: 500,
      })
      setItems(data.items || [])
      setTotal(data.total || 0)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [kind, status])

  useEffect(() => {
    fetchSchedule()
  }, [fetchSchedule])

  useEffect(() => {
    api.settings
      .overview()
      .then((data) => {
        setSettings(data)
        setRescheduleTz(data.scheduler_timezone || data.timezone?.default || "UTC")
      })
      .catch(() => {})
  }, [])

  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(null), 7000)
    return () => clearTimeout(timer)
  }, [notice])

  const byDay = useMemo(() => {
    const map: Record<string, any[]> = {}
    for (const item of items) {
      const key = dateKeyInZone(item.scheduled_at, defaultTz) || dateKeyInZone(item.scheduled_at, "UTC")
      if (!key) continue
      ;(map[key] = map[key] || []).push(item)
    }
    return map
  }, [items, defaultTz])

  const monthDays = useMemo(() => {
    const first = new Date(Date.UTC(monthCursor.year, monthCursor.month, 1))
    const startWeekday = first.getUTCDay()
    const daysInMonth = new Date(Date.UTC(monthCursor.year, monthCursor.month + 1, 0)).getUTCDate()
    const cells: Array<{ key: string; day: number } | null> = []
    for (let i = 0; i < startWeekday; i++) cells.push(null)
    for (let day = 1; day <= daysInMonth; day++) {
      const month = String(monthCursor.month + 1).padStart(2, "0")
      const dayStr = String(day).padStart(2, "0")
      cells.push({ key: `${monthCursor.year}-${month}-${dayStr}`, day })
    }
    return cells
  }, [monthCursor])

  const monthLabel = new Date(Date.UTC(monthCursor.year, monthCursor.month, 1)).toLocaleString(
    undefined,
    { month: "long", year: "numeric", timeZone: "UTC" }
  )

  const todayKey = dateKeyInZone(new Date().toISOString(), defaultTz)

  const visibleItems = useMemo(() => {
    if (!selectedDay) return items
    return items.filter(
      (item) => (dateKeyInZone(item.scheduled_at, defaultTz) || dateKeyInZone(item.scheduled_at, "UTC")) === selectedDay
    )
  }, [items, selectedDay, defaultTz])

  const statusCounts = useMemo(() => {
    const counts: Record<string, number> = { scheduled: 0, failed: 0, published: 0, cancelled: 0 }
    for (const item of items) counts[item.status] = (counts[item.status] || 0) + 1
    return counts
  }, [items])

  function moveMonth(delta: number) {
    setMonthCursor((current) => {
      const next = new Date(Date.UTC(current.year, current.month + delta, 1))
      return { year: next.getUTCFullYear(), month: next.getUTCMonth() }
    })
  }

  function openReschedule(item: any) {
    setRescheduleError(null)
    setRescheduleTarget(item)
    setRescheduleAt(nowPlusInZone(60, defaultTz))
    setRescheduleTz(defaultTz)
  }

  async function handleReschedule() {
    if (!rescheduleTarget || rescheduling) return
    if (!rescheduleAt) {
      setRescheduleError("Choose a new date and time.")
      return
    }
    const iso = zonedInputToUtcIso(rescheduleAt, rescheduleTz)
    try {
      setRescheduling(true)
      setRescheduleError(null)
      if (rescheduleTarget.kind === "blog") {
        await api.blogSchedule.reschedule(rescheduleTarget.schedule_id, {
          scheduled_at: iso,
          timezone: rescheduleTz,
        })
      } else {
        await api.scheduledPosts.reschedule(rescheduleTarget.post_id, {
          scheduled_at: iso,
          timezone: rescheduleTz,
        })
      }
      setNotice("Rescheduled successfully.")
      setRescheduleTarget(null)
      await fetchSchedule()
    } catch (err) {
      setRescheduleError(errorMessage(err))
    } finally {
      setRescheduling(false)
    }
  }

  async function handleCancel() {
    if (!cancelTarget || cancelling) return
    try {
      setCancelling(true)
      if (cancelTarget.kind === "blog") {
        await api.blogSchedule.cancel(cancelTarget.schedule_id)
      } else {
        await api.scheduledPosts.cancel(cancelTarget.post_id)
      }
      setNotice("Cancelled.")
      setCancelTarget(null)
      await fetchSchedule()
    } catch (err) {
      setError(errorMessage(err))
      setCancelTarget(null)
    } finally {
      setCancelling(false)
    }
  }

  async function handleRetry() {
    if (!retryTarget || retrying) return
    try {
      setRetrying(true)
      if (retryTarget.kind === "blog") {
        const result = await api.blogSchedule.retry(retryTarget.schedule_id, true)
        setNotice(`Blog retry finished: ${result.status}.`)
      } else {
        const result = await api.scheduledPosts.retry(retryTarget.post_id)
        setNotice(`Social retry finished: ${result.status}.`)
      }
      setRetryTarget(null)
      await fetchSchedule()
    } catch (err) {
      setError(errorMessage(err))
      setRetryTarget(null)
    } finally {
      setRetrying(false)
    }
  }

  async function handleProcessDue() {
    if (processing) return
    try {
      setProcessing(true)
      const result = await api.scheduledPosts.processDue(25)
      setProcessResult(result)
      setProcessOpen(false)
      await fetchSchedule()
    } catch (err) {
      setError(errorMessage(err))
      setProcessOpen(false)
    } finally {
      setProcessing(false)
    }
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Scheduler"
        description="One calendar for scheduled blog publications and social posts. Reschedule, cancel or retry without touching the command line."
        actions={
          <>
            <Button variant="outline" size="sm" onClick={fetchSchedule} loading={loading}>
              <RefreshCw className="w-4 h-4 mr-1" />
              Refresh
            </Button>
            <Button size="sm" onClick={() => setProcessOpen(true)}>
              <Play className="w-4 h-4 mr-1" />
              Process due now
            </Button>
          </>
        }
      />

      {notice && (
        <Alert variant="success" onDismiss={() => setNotice(null)}>
          {notice}
        </Alert>
      )}
      {error && (
        <Alert variant="error" onDismiss={() => setError(null)}>
          {error}
        </Alert>
      )}
      {processResult && (
        <Alert variant="info" title="Due processing result" onDismiss={() => setProcessResult(null)}>
          <p>
            Published: {processResult.published ?? 0} · Failed: {processResult.failed ?? 0} · Retried:{" "}
            {processResult.retried ?? 0} · Blogs published: {processResult.blogs_published ?? 0} · Blogs failed:{" "}
            {processResult.blogs_failed ?? 0} · Automations run: {processResult.automations_run ?? 0}
          </p>
          {(processResult.messages || []).length > 0 && (
            <ul className="list-disc pl-4 mt-1 space-y-0.5">
              {processResult.messages.map((message: string, index: number) => (
                <li key={index}>{message}</li>
              ))}
            </ul>
          )}
        </Alert>
      )}

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        {(["scheduled", "failed", "published", "cancelled"] as const).map((key) => (
          <button
            key={key}
            type="button"
            onClick={() => setStatus(status === key ? "all" : key)}
            className={`text-left bg-white rounded-lg border px-4 py-3 shadow-sm transition-colors ${
              status === key ? "border-fillip-purple-500" : "border-border hover:border-fillip-purple-300"
            }`}
          >
            <p className="text-xs uppercase tracking-wide text-fillip-purple-500">{key}</p>
            <p className="text-2xl font-semibold text-fillip-purple-900">{statusCounts[key] ?? 0}</p>
          </button>
        ))}
      </div>

      <Card>
        <CardContent className="grid grid-cols-1 sm:grid-cols-4 gap-3 items-end">
          <Select
            label="Show"
            options={KIND_OPTIONS}
            value={kind}
            onChange={(event) => {
              setKind(event.target.value)
              setSelectedDay(null)
            }}
          />
          <Select label="Status" options={STATUS_OPTIONS} value={status} onChange={(event) => setStatus(event.target.value)} />
          <div className="sm:col-span-2 text-sm text-fillip-purple-600 sm:text-right">
            <span className="inline-flex items-center gap-1">
              <Clock className="w-4 h-4" />
              Times shown in {defaultTz}
            </span>
          </div>
        </CardContent>
      </Card>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
        <Card className="xl:col-span-2">
          <CardHeader className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Button variant="ghost" size="sm" onClick={() => moveMonth(-1)} aria-label="Previous month">
                <ChevronLeft className="w-4 h-4" />
              </Button>
              <CardTitle className="min-w-[160px] text-center">{monthLabel}</CardTitle>
              <Button variant="ghost" size="sm" onClick={() => moveMonth(1)} aria-label="Next month">
                <ChevronRight className="w-4 h-4" />
              </Button>
            </div>
            <div className="flex items-center gap-2">
              {selectedDay && (
                <Button variant="ghost" size="sm" onClick={() => setSelectedDay(null)}>
                  Show all days
                </Button>
              )}
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  const now = new Date()
                  setMonthCursor({ year: now.getFullYear(), month: now.getMonth() })
                  setSelectedDay(todayKey || null)
                }}
              >
                Today
              </Button>
            </div>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-7 gap-1 text-center text-xs font-medium text-fillip-purple-500 mb-1">
              {["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].map((day) => (
                <div key={day} className="py-1">
                  {day}
                </div>
              ))}
            </div>
            <div className="grid grid-cols-7 gap-1">
              {monthDays.map((cell, index) => {
                if (!cell) return <div key={`empty-${index}`} className="min-h-[76px]" />
                const dayItems = byDay[cell.key] || []
                const isToday = cell.key === todayKey
                const isSelected = cell.key === selectedDay
                return (
                  <button
                    key={cell.key}
                    type="button"
                    onClick={() => setSelectedDay(isSelected ? null : cell.key)}
                    className={`min-h-[76px] rounded-md border p-1.5 text-left align-top transition-colors ${
                      isSelected
                        ? "border-fillip-purple-600 bg-fillip-purple-100"
                        : isToday
                        ? "border-fillip-purple-400 bg-fillip-purple-50"
                        : "border-border bg-white hover:bg-fillip-purple-50"
                    }`}
                    aria-label={`${cell.key}: ${dayItems.length} scheduled items`}
                  >
                    <div className="flex items-center justify-between">
                      <span className={`text-xs font-medium ${isToday ? "text-fillip-purple-800" : "text-fillip-purple-600"}`}>
                        {cell.day}
                      </span>
                      {dayItems.length > 0 && (
                        <span className="text-[10px] font-semibold text-fillip-purple-700 bg-fillip-purple-200 rounded-full px-1.5">
                          {dayItems.length}
                        </span>
                      )}
                    </div>
                    <div className="mt-1 space-y-0.5">
                      {dayItems.slice(0, 2).map((item: any) => (
                        <div key={`${item.kind}-${item.id}`} className="flex items-center gap-1">
                          <span
                            className={`w-1.5 h-1.5 rounded-full flex-shrink-0 ${
                              PLATFORM_COLORS[item.platform] || "bg-fillip-purple-500"
                            }`}
                          />
                          <span className="text-[10px] text-fillip-purple-700 truncate">
                            {truncate(item.title || platformLabel(item.platform), 14)}
                          </span>
                        </div>
                      ))}
                      {dayItems.length > 2 && (
                        <p className="text-[10px] text-fillip-purple-500">+{dayItems.length - 2} more</p>
                      )}
                    </div>
                  </button>
                )
              })}
            </div>
            <div className="flex flex-wrap gap-3 mt-3 text-xs text-fillip-purple-500">
              {["blog", "linkedin", "facebook", "instagram", "x", "youtube"].map((platform) => (
                <span key={platform} className="inline-flex items-center gap-1">
                  <span className={`w-2 h-2 rounded-full ${PLATFORM_COLORS[platform]}`} />
                  {platformLabel(platform)}
                </span>
              ))}
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex items-center justify-between">
            <CardTitle>At a glance</CardTitle>
            <Badge variant="info">{total} items</Badge>
          </CardHeader>
          <CardContent>
            {loading && items.length === 0 ? (
              <LoadingState label="Loading schedule..." />
            ) : items.length === 0 ? (
              <EmptyState
                title="Nothing scheduled"
                description="Schedule a blog or social post to see it on the calendar."
                action={
                  <Link to="/social">
                    <Button size="sm" variant="outline">Open Social</Button>
                  </Link>
                }
              />
            ) : selectedDay ? (
              <div>
                <p className="text-sm font-medium text-fillip-purple-800 mb-2">
                  {selectedDay} ({visibleItems.length})
                </p>
                {visibleItems.length === 0 ? (
                  <p className="text-sm text-fillip-purple-500">Nothing scheduled on this day.</p>
                ) : (
                  <ul className="divide-y divide-border">
                    {visibleItems.map((item: any) => (
                      <ScheduleSummary key={`${item.kind}-${item.id}`} item={item} tz={defaultTz} />
                    ))}
                  </ul>
                )}
              </div>
            ) : (
              <ul className="divide-y divide-border">
                {items.slice(0, 8).map((item: any) => (
                  <ScheduleSummary key={`${item.kind}-${item.id}`} item={item} tz={defaultTz} />
                ))}
              </ul>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader className="flex items-center justify-between">
          <CardTitle>
            {selectedDay ? `Items on ${selectedDay}` : "All scheduled items"} ({visibleItems.length})
          </CardTitle>
          {loading && <span className="text-xs text-fillip-purple-500">Refreshing...</span>}
        </CardHeader>
        <CardContent className="p-0">
          {error && items.length === 0 ? (
            <div className="p-4">
              <ErrorState message={error} onRetry={fetchSchedule} />
            </div>
          ) : loading && items.length === 0 ? (
            <LoadingState label="Loading schedule..." />
          ) : visibleItems.length === 0 ? (
            <EmptyState
              title="No items to show"
              description="Try clearing the day selection or changing filters."
            />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <Th>Item</Th>
                  <Th>Type</Th>
                  <Th>Status</Th>
                  <Th>Scheduled time</Th>
                  <Th className="text-right">Actions</Th>
                </TableRow>
              </TableHeader>
              <TableBody>
                {visibleItems.map((item: any) => (
                  <TableRow key={`${item.kind}-${item.id}`}>
                    <Td>
                      <div className="max-w-sm">
                        <p className="font-medium text-fillip-purple-900 truncate" title={item.title}>
                          {item.title || "Untitled"}
                        </p>
                        {item.preview && (
                          <p className="text-xs text-fillip-purple-500 truncate">{item.preview}</p>
                        )}
                        {item.error && <p className="text-xs text-red-700 break-words">{item.error}</p>}
                        {item.attempts > 0 && (
                          <p className="text-xs text-fillip-purple-500">Attempts: {item.attempts}</p>
                        )}
                      </div>
                    </Td>
                    <Td>
                      <div className="flex flex-wrap items-center gap-1">
                        <Badge variant="info">{platformLabel(item.platform)}</Badge>
                        {item.simulated && <Badge variant="warning">simulated</Badge>}
                      </div>
                    </Td>
                    <Td>
                      <Badge variant={getStatusColor(item.status)}>{item.status}</Badge>
                    </Td>
                    <Td>
                      <div className="text-xs">
                        <p>{formatInTimezone(item.scheduled_at, defaultTz)}</p>
                        <p className="text-fillip-purple-500">
                          {formatRelativeTime(item.scheduled_at)}
                          {item.kind === "blog" && item.timezone ? ` · ${item.timezone}` : ""}
                        </p>
                      </div>
                    </Td>
                    <Td>
                      <div className="flex flex-wrap justify-end gap-1.5">
                        {(item.status === "scheduled" || item.status === "failed") && (
                          <Button size="sm" variant="outline" onClick={() => openReschedule(item)}>
                            <Calendar className="w-3.5 h-3.5 mr-1" />
                            Reschedule
                          </Button>
                        )}
                        {item.status === "failed" && (
                          <Button size="sm" onClick={() => setRetryTarget(item)}>
                            <RotateCcw className="w-3.5 h-3.5 mr-1" />
                            Retry
                          </Button>
                        )}
                        {(item.status === "scheduled" || item.status === "publishing") && (
                          <Button size="sm" variant="danger" onClick={() => setCancelTarget(item)}>
                            <XCircle className="w-3.5 h-3.5 mr-1" />
                            Cancel
                          </Button>
                        )}
                        {item.url && (
                          <a
                            href={item.url}
                            target="_blank"
                            rel="noreferrer"
                            className="text-xs text-fillip-purple-600 underline self-center"
                          >
                            Open
                          </a>
                        )}
                      </div>
                    </Td>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <ConfirmDialog
        isOpen={Boolean(cancelTarget)}
        title="Cancel this scheduled item?"
        message={
          cancelTarget?.kind === "blog"
            ? `The blog "${cancelTarget?.title || ""}" will not be published automatically.`
            : `The social post "${truncate(cancelTarget?.title || "", 80)}" will not be published.`
        }
        confirmLabel={cancelling ? "Cancelling..." : "Cancel item"}
        danger
        loading={cancelling}
        onConfirm={handleCancel}
        onClose={() => setCancelTarget(null)}
      />

      <ConfirmDialog
        isOpen={Boolean(retryTarget)}
        title="Retry this failed item?"
        message={
          retryTarget?.kind === "blog"
            ? "The blog will be published immediately using the existing publisher."
            : "The social post will be retried immediately using the existing social publisher."
        }
        confirmLabel={retrying ? "Retrying..." : "Retry now"}
        danger={false}
        loading={retrying}
        onConfirm={handleRetry}
        onClose={() => setRetryTarget(null)}
      />

      <ConfirmDialog
        isOpen={processOpen}
        title="Process due items now?"
        message="This runs the existing scheduler once: due blog schedules, social posts and automations are processed. In live mode, due items are published to their real destinations."
        confirmLabel={processing ? "Processing..." : "Process due"}
        danger={false}
        loading={processing}
        onConfirm={handleProcessDue}
        onClose={() => setProcessOpen(false)}
      />

      <Modal
        isOpen={Boolean(rescheduleTarget)}
        onClose={() => setRescheduleTarget(null)}
        title="Reschedule item"
        size="sm"
      >
        {rescheduleTarget && (
          <div className="space-y-4">
            <p className="text-sm text-fillip-purple-700">
              {rescheduleTarget.kind === "blog" ? "Blog" : platformLabel(rescheduleTarget.platform)}:{" "}
              {truncate(rescheduleTarget.title || "Untitled", 90)}
            </p>
            {rescheduleError && <Alert variant="error">{rescheduleError}</Alert>}
            <Input
              label={`New date & time (${rescheduleTz})`}
              type="datetime-local"
              value={rescheduleAt}
              onChange={(event) => setRescheduleAt(event.target.value)}
            />
            <Select
              label="Timezone"
              options={timezoneOptions}
              value={rescheduleTz}
              onChange={(event) => {
                const nextTz = event.target.value
                setRescheduleTz(nextTz)
                setRescheduleAt(nowPlusInZone(60, nextTz))
              }}
            />
            {rescheduleAt && (
              <p className="text-xs text-fillip-purple-500">
                New time: {formatInTimezone(zonedInputToUtcIso(rescheduleAt, rescheduleTz), rescheduleTz)} ({rescheduleTz})
              </p>
            )}
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setRescheduleTarget(null)} disabled={rescheduling}>
                Cancel
              </Button>
              <Button onClick={handleReschedule} loading={rescheduling} disabled={rescheduling}>
                Save new time
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  )
}

function ScheduleSummary({ item, tz }: { item: any; tz: string }) {
  return (
    <li className="py-2">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-sm text-fillip-purple-900 truncate">{item.title || "Untitled"}</p>
          <p className="text-xs text-fillip-purple-500">
            {formatInTimezone(item.scheduled_at, tz)} · {platformLabel(item.platform)}
          </p>
        </div>
        <Badge variant={getStatusColor(item.status)}>{item.status}</Badge>
      </div>
    </li>
  )
}
