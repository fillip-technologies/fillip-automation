import React, { useCallback, useEffect, useMemo, useState } from "react"
import { Link } from "react-router-dom"
import { Clock, Play, RefreshCw, RotateCcw, XCircle } from "lucide-react"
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
  generateIdempotencyKey,
  getStatusColor,
  nowPlusInZone,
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

const STATUS_OPTIONS = [
  { value: "", label: "All statuses" },
  { value: "scheduled", label: "Scheduled" },
  { value: "failed", label: "Failed" },
  { value: "published", label: "Published" },
  { value: "cancelled", label: "Cancelled" },
  { value: "publishing", label: "Publishing" },
]

export default function BlogSchedulePage() {
  const [schedules, setSchedules] = useState<any[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [settings, setSettings] = useState<any>(null)
  const [statusFilter, setStatusFilter] = useState("")

  const [blogs, setBlogs] = useState<any[]>([])

  const [createOpen, setCreateOpen] = useState(false)
  const [createBlogId, setCreateBlogId] = useState("")
  const [createAt, setCreateAt] = useState("")
  const [createTz, setCreateTz] = useState("UTC")
  const [createError, setCreateError] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)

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
    const merged = Array.from(new Set([defaultTz, ...opts].filter(Boolean)))
    return merged.map((tz: string) => ({ value: tz, label: tz }))
  }, [settings, defaultTz])

  const fetchSchedules = useCallback(async () => {
    try {
      setLoading(true)
      setError(null)
      const data = await api.blogSchedule.list({
        status: statusFilter || undefined,
        limit: 200,
      })
      setSchedules(data.items || [])
      setTotal(data.total || 0)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [statusFilter])

  const fetchDraftBlogs = useCallback(async () => {
    try {
      const data = await api.blogs.list({ status: "draft", limit: 200 })
      setBlogs(data.items || [])
    } catch {
      // Draft list is only needed for the create modal; the page stays usable.
    }
  }, [])

  useEffect(() => {
    fetchSchedules()
  }, [fetchSchedules])

  useEffect(() => {
    api.settings
      .overview()
      .then((data) => {
        setSettings(data)
        const tz = data.scheduler_timezone || data.timezone?.default || "UTC"
        setCreateTz(tz)
        setRescheduleTz(tz)
      })
      .catch(() => {})
    fetchDraftBlogs()
  }, [fetchDraftBlogs])

  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(null), 7000)
    return () => clearTimeout(timer)
  }, [notice])

  function openCreate() {
    setCreateBlogId("")
    setCreateTz(defaultTz)
    setCreateAt(nowPlusInZone(60, defaultTz))
    setCreateError(null)
    setCreateOpen(true)
    fetchDraftBlogs()
  }

  async function handleCreate() {
    if (creating) return
    if (!createBlogId) {
      setCreateError("Choose a draft blog to schedule.")
      return
    }
    if (!createAt) {
      setCreateError("Choose a date and time.")
      return
    }
    try {
      setCreating(true)
      setCreateError(null)
      const scheduled = await api.blogSchedule.create({
        blog_id: createBlogId,
        scheduled_at: zonedInputToUtcIso(createAt, createTz),
        timezone: createTz,
        idempotency_key: generateIdempotencyKey("sched"),
      })
      setNotice(
        `Scheduled for ${formatInTimezone(scheduled.scheduled_at, scheduled.timezone)} (${scheduled.timezone}).`
      )
      setCreateOpen(false)
      await fetchSchedules()
    } catch (err) {
      setCreateError(errorMessage(err))
    } finally {
      setCreating(false)
    }
  }

  function openReschedule(schedule: any) {
    setRescheduleTarget(schedule)
    setRescheduleTz(defaultTz)
    setRescheduleAt(nowPlusInZone(60, defaultTz))
    setRescheduleError(null)
  }

  async function handleReschedule() {
    if (!rescheduleTarget || rescheduling) return
    if (!rescheduleAt) {
      setRescheduleError("Choose a new date and time.")
      return
    }
    try {
      setRescheduling(true)
      setRescheduleError(null)
      await api.blogSchedule.reschedule(rescheduleTarget.id, {
        scheduled_at: zonedInputToUtcIso(rescheduleAt, rescheduleTz),
        timezone: rescheduleTz,
      })
      setNotice("Blog rescheduled.")
      setRescheduleTarget(null)
      await fetchSchedules()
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
      await api.blogSchedule.cancel(cancelTarget.id)
      setNotice("Scheduled blog cancelled.")
      setCancelTarget(null)
      await fetchSchedules()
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
      const result = await api.blogSchedule.retry(retryTarget.id, true)
      setNotice(`Retry finished: blog is now ${result.status}.`)
      setRetryTarget(null)
      await fetchSchedules()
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
      const result = await api.blogSchedule.processDue(25)
      setProcessResult(result)
      setProcessOpen(false)
      await fetchSchedules()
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
        title="Blog Schedules"
        description="Schedule draft blogs for automatic publication, reschedule or cancel them, and retry failed publications. Times are stored in UTC and shown in your timezone."
        actions={
          <>
            <Button variant="outline" size="sm" onClick={fetchSchedules} loading={loading}>
              <RefreshCw className="w-4 h-4 mr-1" />
              Refresh
            </Button>
            <Button size="sm" variant="outline" onClick={() => setProcessOpen(true)}>
              <Play className="w-4 h-4 mr-1" />
              Process due now
            </Button>
            <Button size="sm" onClick={openCreate}>
              <Clock className="w-4 h-4 mr-1" />
              Schedule blog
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
          Published: {processResult.published ?? 0} · Failed: {processResult.failed ?? 0} · Retried:{" "}
          {processResult.retried ?? 0}
          {(processResult.messages || []).length > 0 && (
            <ul className="list-disc pl-4 mt-1 space-y-0.5">
              {processResult.messages.map((message: string, index: number) => (
                <li key={index}>{message}</li>
              ))}
            </ul>
          )}
        </Alert>
      )}

      <Alert variant="info">
        Looking for one unified calendar for blogs and social posts?{" "}
        <Link to="/scheduled-posts" className="underline">
          Open the Scheduler
        </Link>
        .
      </Alert>

      <Card>
        <CardContent className="grid grid-cols-1 sm:grid-cols-4 gap-3 items-end">
          <Select
            label="Status"
            options={STATUS_OPTIONS}
            value={statusFilter}
            onChange={(event) => setStatusFilter(event.target.value)}
          />
          <div className="sm:col-span-3 text-sm text-fillip-purple-600 sm:text-right">
            <span className="inline-flex items-center gap-1">
              <Clock className="w-4 h-4" />
              Times shown in {defaultTz} · {total} schedule{total === 1 ? "" : "s"}
            </span>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Blog publication schedules</CardTitle>
        </CardHeader>
        <CardContent className="p-0">
          {loading && schedules.length === 0 ? (
            <LoadingState label="Loading blog schedules..." />
          ) : error && schedules.length === 0 ? (
            <div className="p-4">
              <ErrorState message={error} onRetry={fetchSchedules} />
            </div>
          ) : schedules.length === 0 ? (
            <EmptyState
              title="No blog schedules"
              description="Schedule a draft blog here, from the blog editor, or from the Blog Creator."
              action={
                <Button size="sm" onClick={openCreate}>
                  <Clock className="w-4 h-4 mr-1" />
                  Schedule blog
                </Button>
              }
            />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <Th>Blog</Th>
                  <Th>Scheduled time</Th>
                  <Th>Status</Th>
                  <Th>Attempts</Th>
                  <Th>Last error</Th>
                  <Th className="text-right">Actions</Th>
                </TableRow>
              </TableHeader>
              <TableBody>
                {schedules.map((schedule: any) => (
                  <TableRow key={schedule.id}>
                    <Td>
                      <div className="max-w-xs">
                        <p className="font-medium text-fillip-purple-900 truncate" title={schedule.blog_title}>
                          {schedule.blog_title || schedule.blog_id}
                        </p>
                        {schedule.blog_slug && (
                          <p className="text-xs text-fillip-purple-500 truncate">/{schedule.blog_slug}</p>
                        )}
                      </div>
                    </Td>
                    <Td>
                      <div className="text-xs">
                        <p>{formatInTimezone(schedule.scheduled_at, schedule.timezone || defaultTz)}</p>
                        <p className="text-fillip-purple-500">
                          {formatRelativeTime(schedule.scheduled_at)} · {schedule.timezone || defaultTz}
                        </p>
                      </div>
                    </Td>
                    <Td>
                      <div className="flex flex-wrap items-center gap-1">
                        <Badge variant={getStatusColor(schedule.status)}>{schedule.status}</Badge>
                        {schedule.simulated && <Badge variant="info">simulated</Badge>}
                      </div>
                    </Td>
                    <Td>{schedule.attempts ?? 0}</Td>
                    <Td>
                      <p className="text-xs text-red-700 max-w-xs break-words">
                        {schedule.last_error ? truncate(schedule.last_error, 140) : "—"}
                      </p>
                    </Td>
                    <Td>
                      <div className="flex flex-wrap justify-end gap-1.5">
                        {(schedule.status === "scheduled" || schedule.status === "failed") && (
                          <Button size="sm" variant="outline" onClick={() => openReschedule(schedule)}>
                            <Clock className="w-3.5 h-3.5 mr-1" />
                            Reschedule
                          </Button>
                        )}
                        {schedule.status === "failed" && (
                          <Button size="sm" onClick={() => setRetryTarget(schedule)}>
                            <RotateCcw className="w-3.5 h-3.5 mr-1" />
                            Retry
                          </Button>
                        )}
                        {(schedule.status === "scheduled" || schedule.status === "publishing") && (
                          <Button size="sm" variant="danger" onClick={() => setCancelTarget(schedule)}>
                            <XCircle className="w-3.5 h-3.5 mr-1" />
                            Cancel
                          </Button>
                        )}
                        {schedule.url && (
                          <a
                            href={schedule.url}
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

      <Modal isOpen={createOpen} onClose={() => !creating && setCreateOpen(false)} title="Schedule a blog">
        <div className="space-y-4">
          {createError && <Alert variant="error">{createError}</Alert>}
          <Select
            label="Draft blog"
            placeholder="Choose a draft blog"
            options={
              blogs.length > 0
                ? blogs.map((blog: any) => ({ value: blog.id, label: `${blog.title || "Untitled"} (${blog.id})` }))
                : [{ value: "", label: "No draft blogs available" }]
            }
            value={createBlogId}
            onChange={(event) => setCreateBlogId(event.target.value)}
            disabled={creating || blogs.length === 0}
          />
          <Input
            label={`Date & time (${createTz})`}
            type="datetime-local"
            value={createAt}
            onChange={(event) => setCreateAt(event.target.value)}
            disabled={creating}
          />
          <Select
            label="Timezone"
            options={timezoneOptions}
            value={createTz}
            onChange={(event) => {
              const nextTz = event.target.value
              setCreateTz(nextTz)
              setCreateAt(nowPlusInZone(60, nextTz))
            }}
            disabled={creating}
          />
          {createAt && (
            <p className="text-xs text-fillip-purple-500">
              Will publish at {formatInTimezone(zonedInputToUtcIso(createAt, createTz), createTz)} ({createTz}).
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setCreateOpen(false)} disabled={creating}>
              Cancel
            </Button>
            <Button onClick={handleCreate} loading={creating} disabled={creating || !createBlogId || !createAt}>
              Schedule blog
            </Button>
          </div>
        </div>
      </Modal>

      <Modal
        isOpen={Boolean(rescheduleTarget)}
        onClose={() => !rescheduling && setRescheduleTarget(null)}
        title="Reschedule blog publication"
        size="sm"
      >
        {rescheduleTarget && (
          <div className="space-y-4">
            <p className="text-sm text-fillip-purple-700">
              {truncate(rescheduleTarget.blog_title || rescheduleTarget.blog_id, 90)}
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

      <ConfirmDialog
        isOpen={Boolean(cancelTarget)}
        title="Cancel this scheduled blog?"
        message={`"${cancelTarget?.blog_title || "This blog"}" will not be published automatically.`}
        confirmLabel={cancelling ? "Cancelling..." : "Cancel schedule"}
        danger
        loading={cancelling}
        onConfirm={handleCancel}
        onClose={() => setCancelTarget(null)}
      />

      <ConfirmDialog
        isOpen={Boolean(retryTarget)}
        title="Retry this failed blog schedule?"
        message="The blog will be published immediately using the existing publisher."
        confirmLabel={retrying ? "Retrying..." : "Retry now"}
        danger={false}
        loading={retrying}
        onConfirm={handleRetry}
        onClose={() => setRetryTarget(null)}
      />

      <ConfirmDialog
        isOpen={processOpen}
        title="Process due blog schedules now?"
        message="This runs the blog scheduler once: due blog publications are processed. In live mode, due drafts are published to the real CMS."
        confirmLabel={processing ? "Processing..." : "Process due"}
        danger={false}
        loading={processing}
        onConfirm={handleProcessDue}
        onClose={() => setProcessOpen(false)}
      />
    </div>
  )
}
