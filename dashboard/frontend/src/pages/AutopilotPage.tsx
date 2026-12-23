import React, { useCallback, useEffect, useMemo, useState } from "react"
import {
  CalendarDays,
  CheckCircle2,
  Circle,
  Eye,
  FileText,
  Loader2,
  Pause,
  Play,
  RefreshCw,
  Rocket,
  Sparkles,
  XCircle,
} from "lucide-react"
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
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
  StatCard,
} from "../components/Feedback"
import { api, errorMessage } from "../lib/api"
import {
  formatInTimezone,
  generateIdempotencyKey,
  getStatusColor,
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

const FREQUENCY_OPTIONS = [
  { value: "daily", label: "Daily" },
  { value: "alternate_days", label: "Alternate days" },
  { value: "weekly", label: "Weekly" },
  { value: "custom", label: "Custom interval" },
]

function todayIso(): string {
  return new Date().toISOString().slice(0, 10)
}

function campaignStatusVariant(
  status: string
): "default" | "success" | "warning" | "danger" | "info" {
  switch (status) {
    case "active":
      return "success"
    case "completed":
      return "success"
    case "paused":
      return "warning"
    case "cancelled":
      return "default"
    default:
      return "info"
  }
}

function postStatusVariant(
  status: string
): "default" | "success" | "warning" | "danger" | "info" {
  switch (status) {
    case "published":
      return "success"
    case "scheduled":
      return "info"
    case "pending":
    case "generating":
    case "draft":
    case "paused":
      return "warning"
    case "failed":
      return "danger"
    default:
      return "default"
  }
}

function frequencyLabel(value: string): string {
  return FREQUENCY_OPTIONS.find((item) => item.value === value)?.label || value
}

function dayLabelInTimezone(iso: string | null | undefined, timeZone: string): string {
  if (!iso) return "Not scheduled"
  try {
    return new Intl.DateTimeFormat(undefined, {
      timeZone: timeZone || "UTC",
      weekday: "short",
      year: "numeric",
      month: "short",
      day: "numeric",
    }).format(new Date(iso))
  } catch {
    return iso.slice(0, 10)
  }
}

function timeLabelInTimezone(iso: string | null | undefined, timeZone: string): string {
  if (!iso) return ""
  try {
    return new Intl.DateTimeFormat(undefined, {
      timeZone: timeZone || "UTC",
      hour: "2-digit",
      minute: "2-digit",
    }).format(new Date(iso))
  } catch {
    return ""
  }
}

function buildCalendarGroups(posts: any[], timeZone: string) {
  const groups: { label: string; posts: any[] }[] = []
  const sorted = [...posts].sort((a, b) => {
    const left = a.scheduled_at ? new Date(a.scheduled_at).getTime() : 0
    const right = b.scheduled_at ? new Date(b.scheduled_at).getTime() : 0
    if (left !== right) return left - right
    return (a.order || 0) - (b.order || 0)
  })
  for (const post of sorted) {
    const label = dayLabelInTimezone(post.scheduled_at, timeZone)
    const existing = groups.find((group) => group.label === label)
    if (existing) existing.posts.push(post)
    else groups.push({ label, posts: [post] })
  }
  return groups
}

function StepIcon({ status }: { status: string }) {
  if (status === "completed") {
    return <CheckCircle2 className="w-4 h-4 text-green-600 flex-shrink-0 mt-0.5" />
  }
  if (status === "failed") {
    return <XCircle className="w-4 h-4 text-red-600 flex-shrink-0 mt-0.5" />
  }
  if (status === "running") {
    return <Loader2 className="w-4 h-4 text-fillip-purple-600 animate-spin flex-shrink-0 mt-0.5" />
  }
  return <Circle className="w-4 h-4 text-fillip-purple-300 flex-shrink-0 mt-0.5" />
}

function RunProgress({
  run,
  onRetry,
  retrying,
}: {
  run: any
  onRetry: () => void
  retrying: boolean
}) {
  const steps: any[] = run.steps || []
  const failedStep = steps.find((step) => step.status === "failed")
  const title =
    run.status === "completed"
      ? "Published result"
      : run.status === "failed"
      ? "Run stopped"
      : "Autopilot is working..."

  return (
    <div className="rounded-md border border-border bg-fillip-purple-50/60 p-4 space-y-3">
      <div className="flex items-center justify-between gap-2">
        <p className="text-sm font-semibold text-fillip-purple-800">{title}</p>
        <Badge
          variant={
            run.status === "completed"
              ? "success"
              : run.status === "failed"
              ? "danger"
              : "warning"
          }
        >
          {run.status === "running" ? "In progress" : run.status}
        </Badge>
      </div>

      {run.topic && (
        <p className="text-sm text-fillip-purple-800">
          <span className="font-medium">Selected topic:</span> {run.topic}
        </p>
      )}

      <ol className="space-y-1.5">
        {steps.map((step) => (
          <li key={step.key} className="flex items-start gap-2 text-sm">
            <StepIcon status={step.status} />
            <div className="min-w-0">
              <span
                className={
                  step.status === "pending"
                    ? "text-fillip-purple-400"
                    : step.status === "failed"
                    ? "text-red-700 font-medium"
                    : "text-fillip-purple-800"
                }
              >
                {step.label}
              </span>
              {step.status === "failed" && step.message && (
                <p className="text-xs text-red-600 mt-0.5 break-words">{step.message}</p>
              )}
              {step.status === "skipped" && step.message && (
                <p className="text-xs text-fillip-purple-500 mt-0.5">{step.message}</p>
              )}
            </div>
          </li>
        ))}
      </ol>

      {run.status === "completed" && (
        <div className="border-t border-border pt-3 space-y-1">
          {run.title && <p className="text-sm font-medium text-fillip-purple-900">{run.title}</p>}
          {run.excerpt && (
            <p className="text-sm text-fillip-purple-600">{run.excerpt}</p>
          )}
          {run.published_url && (
            <a
              href={run.published_url}
              target="_blank"
              rel="noreferrer"
              className="block text-sm text-fillip-purple-600 underline break-all"
            >
              {run.published_url}
            </a>
          )}
          <p className="text-xs text-fillip-purple-500">
            {run.simulated
              ? "Published to the preview website (simulated publishing)."
              : "Published and confirmed by your connected website."}
          </p>
        </div>
      )}

      {run.status === "failed" && (
        <div className="space-y-2">
          <Alert variant="error" title={`Stopped at ${failedStep?.label || run.stage || "a stage"}`}>
            {run.error || "The run failed before publishing."}
          </Alert>
          {run.blog_id && !run.published_url && (
            <p className="text-xs text-fillip-purple-600">
              The generated article was saved as a draft and will be reused when you retry.
            </p>
          )}
          <Button variant="outline" size="sm" onClick={onRetry} loading={retrying}>
            <RefreshCw className="w-3 h-3 mr-1" />
            Retry safely
          </Button>
        </div>
      )}

      {run.warnings && run.warnings.length > 0 && (
        <div className="space-y-1 border-t border-border pt-2">
          {run.warnings.map((warning: string, index: number) => (
            <p key={index} className="text-xs text-yellow-800">
              Note: {warning}
            </p>
          ))}
        </div>
      )}
    </div>
  )
}

export default function AutopilotPage() {
  const [status, setStatus] = useState<any>(null)
  const [settings, setSettings] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)

  const [runs, setRuns] = useState<any[]>([])
  const [activeRun, setActiveRun] = useState<any>(null)
  const [oneClickStarting, setOneClickStarting] = useState(false)
  const [retryingRunId, setRetryingRunId] = useState<string | null>(null)

  const [campaigns, setCampaigns] = useState<any[]>([])
  const [selectedCampaignId, setSelectedCampaignId] = useState("")
  const [submittingCampaign, setSubmittingCampaign] = useState(false)
  const [confirmCampaignOpen, setConfirmCampaignOpen] = useState(false)
  const [campaignKey, setCampaignKey] = useState(() =>
    generateIdempotencyKey("campaign")
  )
  const [actionBusy, setActionBusy] = useState<string | null>(null)
  const [processingDue, setProcessingDue] = useState(false)
  const [cancelTarget, setCancelTarget] = useState<any>(null)
  const [cancelBusy, setCancelBusy] = useState(false)

  const [previewOpen, setPreviewOpen] = useState(false)
  const [previewLoading, setPreviewLoading] = useState(false)
  const [previewError, setPreviewError] = useState<string | null>(null)
  const [previewBlog, setPreviewBlog] = useState<any>(null)

  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const [form, setForm] = useState({
    name: `AI Content Campaign ${todayIso()}`,
    posts_count: 5,
    start_date: todayIso(),
    frequency: "daily",
    custom_interval_days: 2,
    preferred_time: "09:00",
    timezone: "UTC",
    destination: "website",
    mode: "review_first",
  })

  const refreshRuns = useCallback(async () => {
    try {
      const data = await api.autopilot.listRuns(10)
      setRuns(data.items || [])
    } catch {
      // Polling/background refresh should not interrupt the page.
    }
  }, [])

  const refreshCampaigns = useCallback(async () => {
    try {
      const data = await api.autopilot.listCampaigns(100)
      setCampaigns(data.items || [])
    } catch {
      // Keep the current campaign list if a refresh fails.
    }
  }, [])

  const loadInitial = useCallback(async () => {
    try {
      setLoading(true)
      setLoadError(null)
      const [statusData, settingsData, runsData, campaignsData] = await Promise.all([
        api.autopilot.status(),
        api.settings.overview().catch(() => null),
        api.autopilot.listRuns(10),
        api.autopilot.listCampaigns(100),
      ])
      setStatus(statusData)
      setSettings(settingsData)
      const runItems = runsData.items || []
      setRuns(runItems)
      setActiveRun(runItems[0] || null)
      setCampaigns(campaignsData.items || [])
      const tz =
        statusData.timezone || settingsData?.scheduler_timezone || "UTC"
      setForm((current) => ({ ...current, timezone: current.timezone || tz }))
    } catch (err) {
      setLoadError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadInitial()
  }, [loadInitial])

  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(null), 9000)
    return () => clearTimeout(timer)
  }, [notice])

  // Poll the active one-click run until it finishes.
  useEffect(() => {
    if (!activeRun || activeRun.status !== "running") return
    let stopped = false
    const timer = setInterval(async () => {
      try {
        const updated = await api.autopilot.getRun(activeRun.id)
        if (stopped) return
        setActiveRun(updated)
        if (updated.status !== "running") await refreshRuns()
      } catch {
        // Keep polling; a transient refresh error should not lose progress.
      }
    }, 1200)
    return () => {
      stopped = true
      clearInterval(timer)
    }
  }, [activeRun?.id, activeRun?.status, refreshRuns])

  const hasActiveCampaign = useMemo(
    () => campaigns.some((item) => item.campaign?.status === "active"),
    [campaigns]
  )

  useEffect(() => {
    if (!hasActiveCampaign) return
    const timer = setInterval(() => {
      refreshCampaigns()
    }, 5000)
    return () => clearInterval(timer)
  }, [hasActiveCampaign, refreshCampaigns])

  const timezoneOptions = useMemo(() => {
    const list: string[] = settings?.timezone?.options || DEFAULT_TIMEZONES
    const merged = Array.from(new Set([form.timezone, ...list].filter(Boolean)))
    return merged.map((tz) => ({ value: tz, label: tz }))
  }, [settings, form.timezone])

  const selectedCampaign = useMemo(
    () => campaigns.find((item) => item.campaign?.id === selectedCampaignId) || null,
    [campaigns, selectedCampaignId]
  )

  async function handleOneClick() {
    if (oneClickStarting) return
    try {
      setOneClickStarting(true)
      setError(null)
      setNotice(null)
      const run = await api.autopilot.startRun(generateIdempotencyKey("oneclick"))
      setActiveRun(run)
      await refreshRuns()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setOneClickStarting(false)
    }
  }

  async function handleRetryRun(runId: string) {
    if (retryingRunId) return
    try {
      setRetryingRunId(runId)
      setError(null)
      const updated = await api.autopilot.retryRun(runId)
      setActiveRun(updated)
      await refreshRuns()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setRetryingRunId(null)
    }
  }

  function validateCampaignForm(): string | null {
    const count = Number(form.posts_count)
    if (!Number.isInteger(count) || count < 1 || count > 50) {
      return "Enter a number of posts between 1 and 50."
    }
    if (!form.start_date) return "Choose a start date."
    if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(form.preferred_time)) {
      return "Choose a preferred publishing time (HH:MM)."
    }
    if (form.frequency === "custom") {
      const interval = Number(form.custom_interval_days)
      if (!Number.isInteger(interval) || interval < 1 || interval > 90) {
        return "Custom interval must be between 1 and 90 days."
      }
    }
    return null
  }

  function handleCampaignSubmit(event: React.FormEvent) {
    event.preventDefault()
    const validationError = validateCampaignForm()
    if (validationError) {
      setError(validationError)
      return
    }
    setError(null)
    setConfirmCampaignOpen(true)
  }

  async function handleCreateCampaign() {
    if (submittingCampaign) return
    try {
      setSubmittingCampaign(true)
      setError(null)
      setNotice(null)
      const payload = {
        name: form.name.trim() || `AI Content Campaign ${form.start_date}`,
        posts_count: Number(form.posts_count),
        start_date: form.start_date,
        frequency: form.frequency,
        custom_interval_days:
          form.frequency === "custom" ? Number(form.custom_interval_days) : 0,
        preferred_time: form.preferred_time,
        timezone: form.timezone,
        destination: form.destination,
        mode: form.mode,
        idempotency_key: campaignKey,
      }
      const created = await api.autopilot.createCampaign(payload)
      setConfirmCampaignOpen(false)
      setCampaignKey(generateIdempotencyKey("campaign"))
      await refreshCampaigns()
      setSelectedCampaignId(created.campaign.id)
      setNotice(
        `Campaign "${created.campaign.name}" was created with ${created.campaign.posts_count} ${
          created.campaign.posts_count === 1 ? "post" : "posts"
        }. AI is building the content now.`
      )
    } catch (err) {
      setConfirmCampaignOpen(false)
      setError(errorMessage(err))
    } finally {
      setSubmittingCampaign(false)
    }
  }

  async function handlePause(campaignId: string) {
    if (actionBusy) return
    try {
      setActionBusy(`pause:${campaignId}`)
      setError(null)
      await api.autopilot.pauseCampaign(campaignId)
      await refreshCampaigns()
      setNotice("Campaign paused. Nothing will publish until you resume it.")
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setActionBusy(null)
    }
  }

  async function handleResume(campaignId: string) {
    if (actionBusy) return
    try {
      setActionBusy(`resume:${campaignId}`)
      setError(null)
      await api.autopilot.resumeCampaign(campaignId)
      await refreshCampaigns()
      setNotice("Campaign resumed. Scheduled posts will continue as planned.")
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setActionBusy(null)
    }
  }

  async function handleCancelCampaign() {
    if (!cancelTarget || cancelBusy) return
    const campaignId = cancelTarget.campaign.id
    try {
      setCancelBusy(true)
      setError(null)
      await api.autopilot.cancelCampaign(campaignId)
      setCancelTarget(null)
      await refreshCampaigns()
      setNotice(
        "Campaign cancelled. Existing drafts and already published articles were kept."
      )
    } catch (err) {
      setCancelTarget(null)
      setError(errorMessage(err))
    } finally {
      setCancelBusy(false)
    }
  }

  async function handleRetryFailed(campaignId: string) {
    if (actionBusy) return
    try {
      setActionBusy(`retry:${campaignId}`)
      setError(null)
      await api.autopilot.retryFailed(campaignId)
      await refreshCampaigns()
      setNotice("Failed posts were queued to retry safely.")
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setActionBusy(null)
    }
  }

  async function handleRetryPost(campaignId: string, postId: string) {
    if (actionBusy) return
    try {
      setActionBusy(`retrypost:${postId}`)
      setError(null)
      await api.autopilot.retryFailedPost(campaignId, postId)
      await refreshCampaigns()
      setNotice("The failed post was queued to retry safely.")
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setActionBusy(null)
    }
  }

  async function handleApprovePost(campaignId: string, postId: string) {
    if (actionBusy) return
    try {
      setActionBusy(`approve:${postId}`)
      setError(null)
      await api.autopilot.approvePost(campaignId, postId)
      await refreshCampaigns()
      setNotice(
        "Draft approved. It will publish at its planned time, or right away if that time has already passed."
      )
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setActionBusy(null)
    }
  }

  async function openContentPreview(blogId: string) {
    try {
      setPreviewOpen(true)
      setPreviewLoading(true)
      setPreviewError(null)
      setPreviewBlog(null)
      const full = await api.blogs.get(blogId)
      setPreviewBlog(full)
    } catch (err) {
      setPreviewError(errorMessage(err))
    } finally {
      setPreviewLoading(false)
    }
  }

  async function handleProcessDue() {
    if (processingDue) return
    try {
      setProcessingDue(true)
      setError(null)
      setNotice(null)
      const result = await api.autopilot.processDue(25)
      await Promise.all([refreshCampaigns(), refreshRuns()])
      const parts: string[] = []
      if (result.autopilot_generated) parts.push(`${result.autopilot_generated} written`)
      if (result.autopilot_scheduled) parts.push(`${result.autopilot_scheduled} scheduled`)
      if (result.blogs_published) parts.push(`${result.blogs_published} published`)
      const failed = (result.autopilot_failed || 0) + (result.blogs_failed || 0)
      if (failed) parts.push(`${failed} failed`)
      setNotice(
        parts.length > 0
          ? `Publishing check finished: ${parts.join(", ")}.`
          : "Everything is up to date. Nothing was due to publish right now."
      )
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setProcessingDue(false)
    }
  }

  if (loading) {
    return (
      <div>
        <PageHeader
          title="AI Autopilot"
          description="Let AI research, write and publish blogs for you."
        />
        <LoadingState label="Loading AI Autopilot..." />
      </div>
    )
  }

  if (loadError) {
    return (
      <div>
        <PageHeader
          title="AI Autopilot"
          description="Let AI research, write and publish blogs for you."
        />
        <ErrorState message={loadError} onRetry={loadInitial} />
      </div>
    )
  }

  const selected = selectedCampaign
  const activeCampaign = selected?.campaign
  const calendarGroups = activeCampaign
    ? buildCalendarGroups(activeCampaign.posts || [], activeCampaign.timezone)
    : []

  return (
    <div className="space-y-6">
      <PageHeader
        title="AI Autopilot"
        description="Delegate your blog workflow to AI. Autopilot finds fresh topics, researches them, writes complete articles with SEO details and a featured image, then publishes or schedules them for you."
      />

      {error && (
        <Alert variant="error" title="Something went wrong" onDismiss={() => setError(null)}>
          {error}
        </Alert>
      )}
      {notice && (
        <Alert variant="success" onDismiss={() => setNotice(null)}>
          {notice}
        </Alert>
      )}

      {status?.simulated_publishing && (
        <Alert variant="warning" title="Publishing is currently simulated">
          Preview mode is active. Articles and links are saved to a preview website for
          testing, and nothing is sent to a live website yet.
        </Alert>
      )}
      {status && !status.image_generation_configured && (
        <Alert variant="info">
          No image service is configured. Autopilot will still create and publish articles,
          but it will skip generating a new featured image.
        </Alert>
      )}

      <div className="grid gap-6 xl:grid-cols-2">
        <Card>
          <CardHeader>
            <div className="flex items-start justify-between gap-3">
              <div>
                <CardTitle>Publish an AI Blog Now</CardTitle>
                <CardDescription>
                  One click: AI researches a relevant topic, picks the best one, writes the
                  article, creates SEO details and a featured image, then publishes it.
                </CardDescription>
              </div>
              <Badge variant="info">One click</Badge>
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            <Button
              size="lg"
              className="w-full"
              onClick={handleOneClick}
              loading={oneClickStarting}
              disabled={activeRun?.status === "running"}
            >
              <Rocket className="w-4 h-4 mr-2" />
              {activeRun?.status === "running"
                ? "Autopilot is working..."
                : "Publish an AI Blog Now"}
            </Button>
            <p className="text-xs text-fillip-purple-500">
              You do not need to enter a topic, title or keywords. Autopilot uses your
              configured company profile and avoids topics you have already published.
            </p>

            {activeRun && (
              <RunProgress
                run={activeRun}
                onRetry={() => handleRetryRun(activeRun.id)}
                retrying={retryingRunId === activeRun.id}
              />
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Create AI Content Campaign</CardTitle>
            <CardDescription>
              Plan a series of posts. AI independently researches topics, writes each
              article and prepares it for your publishing schedule.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleCampaignSubmit} className="space-y-4">
              <div className="grid gap-4 sm:grid-cols-2">
                <Input
                  label="Campaign name"
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  placeholder="Weekly insights"
                />
                <Input
                  label="Number of posts"
                  type="number"
                  min={1}
                  max={50}
                  value={form.posts_count}
                  onChange={(e) =>
                    setForm({ ...form, posts_count: parseInt(e.target.value, 10) || 1 })
                  }
                  helperText="Choose between 1 and 50 posts."
                />
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <Input
                  label="Start date"
                  type="date"
                  value={form.start_date}
                  onChange={(e) => setForm({ ...form, start_date: e.target.value })}
                />
                <Select
                  label="Publishing frequency"
                  options={FREQUENCY_OPTIONS}
                  value={form.frequency}
                  onChange={(e) => setForm({ ...form, frequency: e.target.value })}
                />
              </div>

              {form.frequency === "custom" && (
                <Input
                  label="Days between posts"
                  type="number"
                  min={1}
                  max={90}
                  value={form.custom_interval_days}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      custom_interval_days: parseInt(e.target.value, 10) || 1,
                    })
                  }
                  helperText="For example, 3 publishes every third day."
                />
              )}

              <div className="grid gap-4 sm:grid-cols-2">
                <Input
                  label="Preferred publishing time"
                  type="time"
                  value={form.preferred_time}
                  onChange={(e) => setForm({ ...form, preferred_time: e.target.value })}
                />
                <Select
                  label="Timezone"
                  options={timezoneOptions}
                  value={form.timezone}
                  onChange={(e) => setForm({ ...form, timezone: e.target.value })}
                />
              </div>

              <div>
                <Select
                  label="Publishing destination"
                  options={[
                    {
                      value: "website",
                      label: status?.simulated_publishing
                        ? "Website (preview / simulated publishing)"
                        : "Website (configured publishing)",
                    },
                  ]}
                  value={form.destination}
                  onChange={(e) => setForm({ ...form, destination: e.target.value })}
                />
                <p className="mt-1 text-xs text-fillip-purple-500">
                  Articles are published to your connected website. To share them on social
                  media, use Automations.
                </p>
              </div>

              <div>
                <span className="block text-sm font-medium text-fillip-purple-700 mb-1">
                  Campaign mode
                </span>
                <div className="grid gap-2">
                  <label
                    className={`flex items-start gap-2 rounded-md border p-3 cursor-pointer transition-colors ${
                      form.mode === "auto_publish"
                        ? "border-fillip-purple-400 bg-fillip-purple-50"
                        : "border-border hover:bg-fillip-purple-50/50"
                    }`}
                  >
                    <input
                      type="radio"
                      name="campaign-mode"
                      value="auto_publish"
                      checked={form.mode === "auto_publish"}
                      onChange={() => setForm({ ...form, mode: "auto_publish" })}
                      className="mt-1"
                    />
                    <span>
                      <span className="block text-sm font-medium text-fillip-purple-900">
                        Auto Publish
                      </span>
                      <span className="block text-xs text-fillip-purple-600">
                        AI generates every post, schedules it, and publishes automatically
                        at the selected times. No individual approval is required.
                      </span>
                    </span>
                  </label>
                  <label
                    className={`flex items-start gap-2 rounded-md border p-3 cursor-pointer transition-colors ${
                      form.mode === "review_first"
                        ? "border-fillip-purple-400 bg-fillip-purple-50"
                        : "border-border hover:bg-fillip-purple-50/50"
                    }`}
                  >
                    <input
                      type="radio"
                      name="campaign-mode"
                      value="review_first"
                      checked={form.mode === "review_first"}
                      onChange={() => setForm({ ...form, mode: "review_first" })}
                      className="mt-1"
                    />
                    <span>
                      <span className="block text-sm font-medium text-fillip-purple-900">
                        Review First
                      </span>
                      <span className="block text-xs text-fillip-purple-600">
                        AI generates every post and saves it as a draft. Nothing is
                        published until you explicitly approve each draft.
                      </span>
                    </span>
                  </label>
                </div>
              </div>

              <Button
                type="submit"
                size="lg"
                className="w-full"
                loading={submittingCampaign}
              >
                <Sparkles className="w-4 h-4 mr-2" />
                Generate &amp; Schedule Campaign
              </Button>
              <p className="text-xs text-fillip-purple-500">
                AI will research fresh topics, avoid topics you have already covered, and
                prepare SEO title, description, keywords and slug for each post
                {status?.image_generation_configured ? " plus a featured image" : ""}.
              </p>
            </form>
          </CardContent>
        </Card>
      </div>

      {runs.length > 0 && (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle>Recent One-Click Runs</CardTitle>
                <CardDescription>
                  Results, failures and publishing links from your recent one-click runs.
                </CardDescription>
              </div>
              <Button variant="outline" size="sm" onClick={refreshRuns}>
                <RefreshCw className="w-3 h-3 mr-1" />
                Refresh
              </Button>
            </div>
          </CardHeader>
          <CardContent className="p-0">
            <Table>
              <TableHeader>
                <Th>Started</Th>
                <Th>Status</Th>
                <Th>Topic / Article</Th>
                <Th>Result</Th>
                <Th>Action</Th>
              </TableHeader>
              <TableBody>
                {runs.map((run) => (
                  <TableRow key={run.id}>
                    <Td className="whitespace-nowrap">{formatInTimezone(run.started_at || run.created_at, status?.timezone)}</Td>
                    <Td>
                      <Badge
                        variant={
                          run.status === "completed"
                            ? "success"
                            : run.status === "failed"
                            ? "danger"
                            : "warning"
                        }
                      >
                        {run.status === "running" ? "In progress" : run.status}
                      </Badge>
                    </Td>
                    <Td className="max-w-xs">
                      <p className="truncate font-medium" title={run.title || run.topic}>
                        {run.title || run.topic || "Researching a fresh topic..."}
                      </p>
                      {run.topic && run.title && run.topic !== run.title && (
                        <p className="text-xs text-fillip-purple-500 truncate" title={run.topic}>
                          {run.topic}
                        </p>
                      )}
                    </Td>
                    <Td className="max-w-xs">
                      {run.published_url ? (
                        <a
                          href={run.published_url}
                          target="_blank"
                          rel="noreferrer"
                          className="text-fillip-purple-600 underline break-all"
                        >
                          {run.published_url}
                        </a>
                      ) : run.error ? (
                        <span className="text-red-600 text-xs break-words">{run.error}</span>
                      ) : (
                        <span className="text-fillip-purple-500">—</span>
                      )}
                    </Td>
                    <Td>
                      {run.status === "failed" ? (
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => handleRetryRun(run.id)}
                          loading={retryingRunId === run.id}
                        >
                          Retry
                        </Button>
                      ) : (
                        <span className="text-xs text-fillip-purple-500">
                          {run.simulated && run.status === "completed" ? "Simulated" : "—"}
                        </span>
                      )}
                    </Td>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>Campaign Management</CardTitle>
              <CardDescription>
                Track generated, scheduled and published posts. Pause, resume, cancel or
                review content at any time.
              </CardDescription>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                onClick={handleProcessDue}
                loading={processingDue}
                disabled={processingDue}
              >
                <CalendarDays className="w-3 h-3 mr-1" />
                Publish due content now
              </Button>
              <Button variant="outline" size="sm" onClick={refreshCampaigns}>
                <RefreshCw className="w-3 h-3 mr-1" />
                Refresh
              </Button>
            </div>
          </div>
          <p className="mt-2 text-xs text-fillip-purple-500">
            Scheduled posts publish automatically when the background publisher is running.
            Use “Publish due content now” to check and publish anything that is already due.
          </p>
        </CardHeader>
        <CardContent className="p-0">
          {campaigns.length === 0 ? (
            <EmptyState
              title="No AI campaigns yet"
              description="Create a campaign above and AI will build your complete content calendar."
            />
          ) : (
            <Table>
              <TableHeader>
                <Th>Campaign</Th>
                <Th>Total</Th>
                <Th>Generated</Th>
                <Th>Scheduled</Th>
                <Th>Published</Th>
                <Th>Failed</Th>
                <Th>Next publishing</Th>
                <Th>Status</Th>
                <Th className="w-72">Actions</Th>
              </TableHeader>
              <TableBody>
                {campaigns.map((item) => {
                  const campaign = item.campaign
                  const totals = item.totals
                  const isPaused = campaign.status === "paused"
                  const isActive = campaign.status === "active"
                  return (
                    <TableRow key={campaign.id}>
                      <Td>
                        <p className="font-medium text-fillip-purple-900">{campaign.name}</p>
                        <p className="text-xs text-fillip-purple-500">
                          {campaign.mode === "auto_publish" ? "Auto Publish" : "Review First"} ·{" "}
                          {frequencyLabel(campaign.frequency)} · {campaign.preferred_time}{" "}
                          {campaign.timezone}
                        </p>
                      </Td>
                      <Td>{totals.total}</Td>
                      <Td>{totals.generated}</Td>
                      <Td>{totals.scheduled}</Td>
                      <Td>{totals.published}</Td>
                      <Td className={totals.failed > 0 ? "text-red-600 font-medium" : ""}>
                        {totals.failed}
                      </Td>
                      <Td className="whitespace-nowrap">
                        {item.next_publish_at
                          ? formatInTimezone(item.next_publish_at, campaign.timezone)
                          : "—"}
                      </Td>
                      <Td>
                        <Badge variant={campaignStatusVariant(campaign.status)}>
                          {campaign.status}
                        </Badge>
                      </Td>
                      <Td>
                        <div className="flex flex-wrap items-center gap-1">
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => setSelectedCampaignId(campaign.id)}
                          >
                            <Eye className="w-3 h-3 mr-1" />
                            View
                          </Button>
                          {isActive && (
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={() => handlePause(campaign.id)}
                              loading={actionBusy === `pause:${campaign.id}`}
                              disabled={Boolean(actionBusy)}
                            >
                              <Pause className="w-3 h-3 mr-1" />
                              Pause
                            </Button>
                          )}
                          {isPaused && (
                            <Button
                              size="sm"
                              variant="primary"
                              onClick={() => handleResume(campaign.id)}
                              loading={actionBusy === `resume:${campaign.id}`}
                              disabled={Boolean(actionBusy)}
                            >
                              <Play className="w-3 h-3 mr-1" />
                              Resume
                            </Button>
                          )}
                          {isActive && totals.failed > 0 && (
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() => handleRetryFailed(campaign.id)}
                              loading={actionBusy === `retry:${campaign.id}`}
                              disabled={Boolean(actionBusy)}
                            >
                              <RefreshCw className="w-3 h-3 mr-1" />
                              Retry failed
                            </Button>
                          )}
                          {(isActive || isPaused) && (
                            <Button
                              size="sm"
                              variant="danger"
                              onClick={() => setCancelTarget(item)}
                              disabled={Boolean(actionBusy)}
                            >
                              Cancel
                            </Button>
                          )}
                        </div>
                      </Td>
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Modal
        isOpen={Boolean(selectedCampaignId && selected)}
        onClose={() => setSelectedCampaignId("")}
        title={activeCampaign ? activeCampaign.name : "Campaign"}
        size="xl"
      >
        {selected && activeCampaign && (
          <div className="space-y-4 max-h-[75vh] overflow-y-auto">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant={campaignStatusVariant(activeCampaign.status)}>
                {activeCampaign.status}
              </Badge>
              <Badge variant={activeCampaign.mode === "auto_publish" ? "info" : "default"}>
                {activeCampaign.mode === "auto_publish" ? "Auto Publish" : "Review First"}
              </Badge>
              <span className="text-xs text-fillip-purple-600">
                {frequencyLabel(activeCampaign.frequency)} at {activeCampaign.preferred_time}{" "}
                ({activeCampaign.timezone}) · starts {activeCampaign.start_date}
              </span>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
              <StatCard label="Total" value={selected.totals.total} />
              <StatCard label="Generated" value={selected.totals.generated} />
              <StatCard label="Scheduled" value={selected.totals.scheduled} />
              <StatCard label="Published" value={selected.totals.published} accent="success" />
              <StatCard
                label="Failed"
                value={selected.totals.failed}
                accent={selected.totals.failed > 0 ? "danger" : "default"}
              />
            </div>

            <div className="flex flex-wrap items-center gap-2 text-sm text-fillip-purple-700">
              <CalendarDays className="w-4 h-4" />
              <span>
                Next publishing:{" "}
                <strong>
                  {selected.next_publish_at
                    ? formatInTimezone(selected.next_publish_at, activeCampaign.timezone)
                    : activeCampaign.mode === "review_first" &&
                      selected.totals.draft > 0
                    ? "Waiting for draft approval"
                    : "—"}
                </strong>
              </span>
            </div>

            {activeCampaign.mode === "auto_publish" ? (
              <Alert variant="info">
                Auto Publish: every post is generated, scheduled and published automatically
                at its planned time.
              </Alert>
            ) : (
              <Alert variant="info">
                Review First: generated posts stay as drafts. Approve each draft to schedule
                and publish it. Nothing publishes without approval.
              </Alert>
            )}

            <div className="rounded-md border border-border bg-fillip-purple-50/60 p-3">
              <p className="text-xs font-semibold uppercase tracking-wide text-fillip-purple-600 mb-2">
                Content calendar
              </p>
              {calendarGroups.length === 0 ? (
                <p className="text-xs text-fillip-purple-500">
                  No posts in this campaign yet.
                </p>
              ) : (
                <div className="space-y-2">
                  {calendarGroups.map((group) => (
                    <div
                      key={group.label}
                      className="flex flex-wrap items-start gap-2 sm:flex-nowrap"
                    >
                      <span className="text-xs font-medium text-fillip-purple-800 min-w-32 pt-1">
                        {group.label}
                      </span>
                      <div className="flex flex-wrap gap-1.5">
                        {group.posts.map((post: any) => (
                          <span
                            key={post.id}
                            className="inline-flex items-center gap-1.5 rounded-full border border-border bg-white px-2 py-0.5 text-xs text-fillip-purple-800"
                            title={post.title || post.topic}
                          >
                            <span className="text-fillip-purple-500">
                              {timeLabelInTimezone(post.scheduled_at, activeCampaign.timezone)}
                            </span>
                            <span className="max-w-44 truncate">{post.title || post.topic}</span>
                            <Badge variant={postStatusVariant(post.status)}>
                              {post.status}
                            </Badge>
                          </span>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="flex flex-wrap gap-2">
              {activeCampaign.status === "active" && (
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => handlePause(activeCampaign.id)}
                  loading={actionBusy === `pause:${activeCampaign.id}`}
                  disabled={Boolean(actionBusy)}
                >
                  <Pause className="w-3 h-3 mr-1" />
                  Pause campaign
                </Button>
              )}
              {activeCampaign.status === "paused" && (
                <Button
                  size="sm"
                  onClick={() => handleResume(activeCampaign.id)}
                  loading={actionBusy === `resume:${activeCampaign.id}`}
                  disabled={Boolean(actionBusy)}
                >
                  <Play className="w-3 h-3 mr-1" />
                  Resume campaign
                </Button>
              )}
              {activeCampaign.status === "active" && selected.totals.failed > 0 && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => handleRetryFailed(activeCampaign.id)}
                  loading={actionBusy === `retry:${activeCampaign.id}`}
                  disabled={Boolean(actionBusy)}
                >
                  <RefreshCw className="w-3 h-3 mr-1" />
                  Retry all failed
                </Button>
              )}
              {(activeCampaign.status === "active" ||
                activeCampaign.status === "paused") && (
                <Button
                  size="sm"
                  variant="danger"
                  onClick={() => setCancelTarget(selected)}
                  disabled={Boolean(actionBusy)}
                >
                  Cancel campaign
                </Button>
              )}
            </div>

            <div className="border border-border rounded-md overflow-hidden">
              <Table>
                <TableHeader>
                  <Th>#</Th>
                  <Th>Publish time</Th>
                  <Th>Topic / Article</Th>
                  <Th>Status</Th>
                  <Th>Links</Th>
                  <Th className="w-40">Actions</Th>
                </TableHeader>
                <TableBody>
                  {[...activeCampaign.posts]
                    .sort((a, b) => a.order - b.order)
                    .map((post: any) => (
                      <TableRow key={post.id}>
                        <Td>{post.order}</Td>
                        <Td className="whitespace-nowrap text-xs">
                          {formatInTimezone(post.scheduled_at, activeCampaign.timezone)}
                        </Td>
                        <Td className="max-w-sm">
                          <p className="font-medium text-fillip-purple-900">
                            {post.title || post.topic}
                          </p>
                          {post.title && post.title !== post.topic && (
                            <p className="text-xs text-fillip-purple-500">{post.topic}</p>
                          )}
                          {post.excerpt && (
                            <p className="text-xs text-fillip-purple-600 mt-0.5 line-clamp-2">
                              {post.excerpt}
                            </p>
                          )}
                          {post.error && (
                            <p className="text-xs text-red-600 mt-1 break-words">
                              {post.error}
                            </p>
                          )}
                          {post.warnings && post.warnings.length > 0 && (
                            <p className="text-xs text-yellow-800 mt-1">
                              {post.warnings.join(" ")}
                            </p>
                          )}
                        </Td>
                        <Td>
                          <Badge variant={postStatusVariant(post.status)}>
                            {post.status === "generating" ? "generating" : post.status}
                          </Badge>
                        </Td>
                        <Td className="max-w-xs">
                          <div className="flex flex-col gap-1 items-start">
                            {post.published_url && (
                              <a
                                href={post.published_url}
                                target="_blank"
                                rel="noreferrer"
                                className="text-xs text-fillip-purple-600 underline break-all"
                              >
                                Published URL
                              </a>
                            )}
                            {post.blog_id ? (
                              <Button
                                size="sm"
                                variant="outline"
                                onClick={() => openContentPreview(post.blog_id)}
                              >
                                <FileText className="w-3 h-3 mr-1" />
                                View content
                              </Button>
                            ) : post.blog_url ? (
                              <a
                                href={post.blog_url}
                                target="_blank"
                                rel="noreferrer"
                                className="text-xs text-fillip-purple-600 underline break-all"
                              >
                                View draft
                              </a>
                            ) : (
                              !post.published_url && (
                                <span className="text-xs text-fillip-purple-500">—</span>
                              )
                            )}
                            {post.status === "published" && post.simulated && (
                              <p className="text-xs text-fillip-purple-500">
                                Simulated
                              </p>
                            )}
                          </div>
                        </Td>
                        <Td>
                          <div className="flex flex-col gap-1 items-start">
                            {post.status === "draft" &&
                              activeCampaign.mode === "review_first" &&
                              activeCampaign.status === "active" && (
                                <Button
                                  size="sm"
                                  variant="primary"
                                  onClick={() =>
                                    handleApprovePost(activeCampaign.id, post.id)
                                  }
                                  loading={actionBusy === `approve:${post.id}`}
                                  disabled={Boolean(actionBusy)}
                                >
                                  Approve
                                </Button>
                              )}
                            {post.status === "failed" &&
                              activeCampaign.status === "active" && (
                                <Button
                                  size="sm"
                                  variant="outline"
                                  onClick={() =>
                                    handleRetryPost(activeCampaign.id, post.id)
                                  }
                                  loading={actionBusy === `retrypost:${post.id}`}
                                  disabled={Boolean(actionBusy)}
                                >
                                  Retry
                                </Button>
                              )}
                          </div>
                        </Td>
                      </TableRow>
                    ))}
                </TableBody>
              </Table>
            </div>
          </div>
        )}
      </Modal>

      <Modal
        isOpen={previewOpen}
        onClose={() => setPreviewOpen(false)}
        title={previewBlog?.title || "Generated content"}
        size="xl"
      >
        {previewLoading ? (
          <LoadingState label="Loading content..." />
        ) : previewError ? (
          <Alert variant="error">{previewError}</Alert>
        ) : previewBlog ? (
          <div className="space-y-4 max-h-[70vh] overflow-y-auto pr-1">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant={getStatusColor(previewBlog.status)}>
                {previewBlog.status}
              </Badge>
              {previewBlog.simulated && <Badge variant="info">simulated</Badge>}
              {previewBlog.category && (
                <Badge variant="default">{previewBlog.category}</Badge>
              )}
              {previewBlog.url && (
                <a
                  href={previewBlog.url}
                  target="_blank"
                  rel="noreferrer"
                  className="text-xs text-fillip-purple-600 underline break-all"
                >
                  {previewBlog.url}
                </a>
              )}
            </div>
            <p className="text-xs text-fillip-purple-500">/{previewBlog.slug}</p>
            {previewBlog.excerpt && (
              <p className="text-sm text-fillip-purple-700 italic">
                {previewBlog.excerpt}
              </p>
            )}
            {previewBlog.featured_image && (
              <img
                src={previewBlog.featured_image}
                alt={previewBlog.alt_text || previewBlog.title}
                className="max-h-64 rounded-md border border-border object-cover"
              />
            )}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-sm border border-border rounded-md p-3 bg-fillip-purple-50">
              <div>
                <p className="text-xs uppercase text-fillip-purple-500">Meta title</p>
                <p className="break-words">{previewBlog.meta_title || "—"}</p>
              </div>
              <div>
                <p className="text-xs uppercase text-fillip-purple-500">
                  Focus keyword
                </p>
                <p>{previewBlog.focus_keyword || "—"}</p>
              </div>
              <div className="md:col-span-2">
                <p className="text-xs uppercase text-fillip-purple-500">
                  Meta description
                </p>
                <p className="break-words">{previewBlog.meta_description || "—"}</p>
              </div>
              {(previewBlog.tags || []).length > 0 && (
                <div className="md:col-span-2 flex flex-wrap gap-1">
                  {previewBlog.tags.map((tag: string) => (
                    <Badge key={tag} variant="default">
                      {tag}
                    </Badge>
                  ))}
                </div>
              )}
            </div>
            <div className="border border-border rounded-md p-4">
              <pre className="whitespace-pre-wrap break-words font-sans text-sm leading-6 text-fillip-purple-900">
                {previewBlog.body_markdown || "No content yet."}
              </pre>
            </div>
          </div>
        ) : null}
      </Modal>

      <ConfirmDialog
        isOpen={confirmCampaignOpen}
        title="Start this AI content campaign?"
        danger={false}
        confirmLabel={
          submittingCampaign ? "Starting..." : "Generate & Schedule Campaign"
        }
        loading={submittingCampaign}
        onConfirm={handleCreateCampaign}
        onClose={() => {
          if (!submittingCampaign) setConfirmCampaignOpen(false)
        }}
      >
        <div className="space-y-2 text-sm text-fillip-purple-800">
          <p>
            <strong>{form.name.trim() || `AI Content Campaign ${form.start_date}`}</strong>:
            {" "}
            {Number(form.posts_count) || 0} {Number(form.posts_count) === 1 ? "post" : "posts"},{" "}
            {frequencyLabel(form.frequency).toLowerCase()} at {form.preferred_time} (
            {form.timezone}), starting {form.start_date}.
          </p>
          {form.mode === "auto_publish" ? (
            <p>
              <strong>Auto Publish:</strong> AI will generate every article and publish it
              automatically at the scheduled times. You will not need to approve each post.
            </p>
          ) : (
            <p>
              <strong>Review First:</strong> AI will generate every article as a draft.
              Nothing will be published until you review and approve each draft.
            </p>
          )}
          {status?.simulated_publishing && (
            <p className="text-yellow-800">
              Publishing is currently simulated in preview mode.
            </p>
          )}
        </div>
      </ConfirmDialog>

      <ConfirmDialog
        isOpen={Boolean(cancelTarget)}
        title="Cancel this campaign?"
        message={`"${cancelTarget?.campaign?.name || "Campaign"}" will stop publishing future posts. Existing drafts and already published articles will not be deleted.`}
        confirmLabel={cancelBusy ? "Cancelling..." : "Cancel campaign"}
        cancelLabel="Keep campaign"
        loading={cancelBusy}
        onConfirm={handleCancelCampaign}
        onClose={() => {
          if (!cancelBusy) setCancelTarget(null)
        }}
      />
    </div>
  )
}
