import React, { useCallback, useEffect, useMemo, useState } from "react"
import {
  CheckCircle2,
  Clock,
  ExternalLink,
  Link2,
  Plus,
  RefreshCw,
  Send,
  Sparkles,
  Unlink,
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
  Textarea,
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
  generateIdempotencyKey,
  getStatusColor,
  nowPlusInZone,
  platformLabel,
  truncate,
  zonedInputToUtcIso,
} from "../lib/utils"

const PLATFORMS = ["linkedin", "facebook", "instagram", "x", "youtube"]

const TONES = [
  { value: "professional", label: "Professional" },
  { value: "friendly", label: "Friendly" },
  { value: "casual", label: "Casual" },
  { value: "educational", label: "Educational" },
  { value: "promotional", label: "Promotional" },
]

const VISIBILITY = [
  { value: "public", label: "Public" },
  { value: "connections", label: "Connections" },
  { value: "private", label: "Private" },
]

const HISTORY_STATUS = [
  { value: "", label: "All statuses" },
  { value: "published", label: "Published" },
  { value: "scheduled", label: "Scheduled" },
  { value: "failed", label: "Failed" },
  { value: "cancelled", label: "Cancelled" },
  { value: "draft", label: "Draft" },
]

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

interface DraftForm {
  platform: string
  caption: string
  title: string
  description: string
  hashtags: string
  link: string
  image_url: string
  video_url: string
  visibility: string
}

function splitHashtags(value: string): string[] {
  return value
    .split(/[,\s]+/)
    .map((item) => item.trim().replace(/^#/, ""))
    .filter(Boolean)
}

export default function SocialPage() {
  const [tab, setTab] = useState<"accounts" | "compose" | "history">("accounts")
  const [statusData, setStatusData] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [settings, setSettings] = useState<any>(null)
  const [blogs, setBlogs] = useState<any[]>([])

  const [connectPlatform, setConnectPlatform] = useState("linkedin")
  const [connectType, setConnectType] = useState("person")
  const [connecting, setConnecting] = useState(false)
  const [connectionData, setConnectionData] = useState<any>(null)
  const [completeCode, setCompleteCode] = useState("")
  const [completeExternalId, setCompleteExternalId] = useState("")
  const [completing, setCompleting] = useState(false)
  const [connectError, setConnectError] = useState<string | null>(null)
  const [disconnectTarget, setDisconnectTarget] = useState<any>(null)
  const [disconnecting, setDisconnecting] = useState(false)

  // Compose
  const [composePlatform, setComposePlatform] = useState("linkedin")
  const [composeAccountId, setComposeAccountId] = useState("")
  const [sourceMode, setSourceMode] = useState<"topic" | "blog">("topic")
  const [composeTopic, setComposeTopic] = useState("")
  const [sourceBlogId, setSourceBlogId] = useState("")
  const [tone, setTone] = useState("professional")
  const [language, setLanguage] = useState("")
  const [draft, setDraft] = useState<DraftForm | null>(null)
  const [generating, setGenerating] = useState(false)
  const [generationSteps, setGenerationSteps] = useState<string[]>([])
  const [composeError, setComposeError] = useState<string | null>(null)
  const [preview, setPreview] = useState<any>(null)
  const [previewError, setPreviewError] = useState<string | null>(null)
  const [previewLoading, setPreviewLoading] = useState(false)
  const [idempotencyKey, setIdempotencyKey] = useState(() => generateIdempotencyKey("social"))
  const [publishOpen, setPublishOpen] = useState(false)
  const [publishing, setPublishing] = useState(false)
  const [scheduleOpen, setScheduleOpen] = useState(false)
  const [scheduleAt, setScheduleAt] = useState("")
  const [scheduleTimezone, setScheduleTimezone] = useState("UTC")
  const [scheduling, setScheduling] = useState(false)

  // History
  const [history, setHistory] = useState<any[]>([])
  const [historyLoading, setHistoryLoading] = useState(false)
  const [historyError, setHistoryError] = useState<string | null>(null)
  const [historyPlatform, setHistoryPlatform] = useState("")
  const [historyStatus, setHistoryStatus] = useState("")
  const [retryTarget, setRetryTarget] = useState<any>(null)
  const [retrying, setRetrying] = useState(false)
  const [cancelTarget, setCancelTarget] = useState<any>(null)
  const [cancelling, setCancelling] = useState(false)
  const [reschedulePost, setReschedulePost] = useState<any>(null)
  const [rescheduleAt, setRescheduleAt] = useState("")
  const [rescheduleTimezone, setRescheduleTimezone] = useState("UTC")
  const [rescheduling, setRescheduling] = useState(false)
  const [rescheduleError, setRescheduleError] = useState<string | null>(null)

  const accounts = statusData?.accounts?.items || []
  const capabilities = statusData?.capabilities?.items || []
  const mode = statusData?.mode || statusData?.accounts?.mode || "mock"
  const warnings = statusData?.accounts?.warnings || statusData?.warnings || []

  const timezoneOptions = useMemo(() => {
    const opts: string[] = settings?.timezone?.options || DEFAULT_TIMEZONES
    return opts.map((tz: string) => ({ value: tz, label: tz }))
  }, [settings])

  const capabilityFor = useCallback(
    (platform: string) =>
      capabilities.find((cap: any) => cap.platform === platform) || null,
    [capabilities]
  )

  const loadStatus = useCallback(async () => {
    try {
      setLoading(true)
      setError(null)
      const data = await api.social.status()
      setStatusData(data)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadStatus()
  }, [loadStatus])

  useEffect(() => {
    api.settings
      .overview()
      .then((data) => {
        setSettings(data)
        const tz = data.scheduler_timezone || data.timezone?.default || "UTC"
        setScheduleTimezone(tz)
        setRescheduleTimezone(tz)
        setLanguage(data.default_language || "")
      })
      .catch(() => {})
    api.blogs
      .list({ limit: 100 })
      .then((data) => setBlogs(data.items || []))
      .catch(() => {})
  }, [])

  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(null), 6000)
    return () => clearTimeout(timer)
  }, [notice])

  // Keep compose account aligned with the selected platform.
  useEffect(() => {
    const platformAccounts = accounts.filter((account: any) => account.platform === composePlatform)
    if (!platformAccounts.some((account: any) => account.id === composeAccountId)) {
      setComposeAccountId(platformAccounts[0]?.id || "")
    }
  }, [accounts, composePlatform, composeAccountId])

  function buildDraftPayload(includeSchedule?: string | null) {
    if (!draft) return null
    return {
      platform: draft.platform,
      account_id: composeAccountId,
      caption: draft.caption,
      title: draft.title,
      description: draft.description,
      hashtags: splitHashtags(draft.hashtags),
      link: draft.link,
      image_url: draft.image_url,
      video_url: draft.video_url,
      visibility: draft.visibility,
      scheduled_at: includeSchedule || null,
    }
  }

  // Debounced live preview whenever the draft changes.
  useEffect(() => {
    if (!draft) {
      setPreview(null)
      return
    }
    const payload = buildDraftPayload(null)
    if (!payload) return
    let cancelled = false
    const timer = setTimeout(async () => {
      try {
        setPreviewLoading(true)
        setPreviewError(null)
        const data = await api.social.preview(payload)
        if (!cancelled) setPreview(data)
      } catch (err) {
        if (!cancelled) setPreviewError(errorMessage(err))
      } finally {
        if (!cancelled) setPreviewLoading(false)
      }
    }, 500)
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draft, composeAccountId])

  // ---------------------------------------------------------------- accounts

  async function handleConnect() {
    if (connecting) return
    try {
      setConnecting(true)
      setConnectError(null)
      const data = await api.social.startConnection(connectPlatform, connectType)
      setConnectionData(data)
      setCompleteCode("")
      setCompleteExternalId("")
    } catch (err) {
      setConnectError(errorMessage(err))
    } finally {
      setConnecting(false)
    }
  }

  async function handleCompleteConnection() {
    if (!connectionData || completing) return
    if (!completeCode.trim()) {
      setConnectError("Paste the authorization code to continue.")
      return
    }
    try {
      setCompleting(true)
      setConnectError(null)
      await api.social.completeConnection(connectionData.platform, {
        code: completeCode.trim(),
        state: connectionData.state,
        external_id: completeExternalId.trim(),
      })
      setConnectionData(null)
      setCompleteCode("")
      setCompleteExternalId("")
      setNotice(`${platformLabel(connectionData.platform)} account connected.`)
      await loadStatus()
      setTab("accounts")
    } catch (err) {
      setConnectError(errorMessage(err))
    } finally {
      setCompleting(false)
    }
  }

  async function handleDisconnect() {
    if (!disconnectTarget || disconnecting) return
    try {
      setDisconnecting(true)
      await api.social.disconnect(disconnectTarget.id)
      setNotice(`${disconnectTarget.display_name} disconnected.`)
      setDisconnectTarget(null)
      await loadStatus()
    } catch (err) {
      setError(errorMessage(err))
      setDisconnectTarget(null)
    } finally {
      setDisconnecting(false)
    }
  }

  // ----------------------------------------------------------------- compose

  async function handleGenerate() {
    if (generating) return
    if (sourceMode === "topic" && !composeTopic.trim()) {
      setComposeError("Enter a topic or choose a source blog.")
      return
    }
    if (sourceMode === "blog" && !sourceBlogId) {
      setComposeError("Choose a source blog.")
      return
    }
    try {
      setGenerating(true)
      setComposeError(null)
      setGenerationSteps([
        `Preparing ${platformLabel(composePlatform)} copy...`,
        "Checking platform character and hashtag limits...",
      ])
      const generated = await api.social.generate({
        platform: composePlatform,
        topic: sourceMode === "topic" ? composeTopic.trim() : "",
        account_id: composeAccountId,
        source_blog_id: sourceMode === "blog" ? sourceBlogId : "",
        tone,
        language: language || undefined,
      })
      setDraft({
        platform: generated.platform,
        caption: generated.caption || "",
        title: generated.title || "",
        description: generated.description || "",
        hashtags: (generated.hashtags || []).join(", "),
        link: generated.link || "",
        image_url: generated.image_url || "",
        video_url: generated.video_url || "",
        visibility: generated.visibility || "public",
      })
      setPreview(null)
      setIdempotencyKey(generateIdempotencyKey("social"))
      setGenerationSteps([])
      setNotice("Draft generated. Review and edit it, then publish or schedule.")
    } catch (err) {
      setGenerationSteps([])
      setComposeError(errorMessage(err))
    } finally {
      setGenerating(false)
    }
  }

  const activeAccount = accounts.find((account: any) => account.id === composeAccountId)

  async function handlePublishNow() {
    if (!draft || !composeAccountId || publishing) return
    const payload = buildDraftPayload(null)
    if (!payload) return
    try {
      setPublishing(true)
      setComposeError(null)
      const result = await api.social.publish(composeAccountId, payload, idempotencyKey)
      setNotice(result.message || (result.duplicate ? "Duplicate publish prevented." : "Post published."))
      setIdempotencyKey(generateIdempotencyKey("social"))
      setPublishOpen(false)
      await loadStatus()
      if (tab === "history") await fetchHistory()
    } catch (err) {
      setComposeError(errorMessage(err))
      setPublishOpen(false)
    } finally {
      setPublishing(false)
    }
  }

  function openSchedule() {
    setScheduleAt(nowPlusInZone(60, scheduleTimezone))
    setComposeError(null)
    setScheduleOpen(true)
  }

  async function handleSchedulePost() {
    if (!draft || !composeAccountId || scheduling) return
    if (!scheduleAt) {
      setComposeError("Choose a date and time to schedule.")
      return
    }
    const payload = buildDraftPayload(zonedInputToUtcIso(scheduleAt, scheduleTimezone))
    if (!payload) return
    try {
      setScheduling(true)
      setComposeError(null)
      const result = await api.social.publish(composeAccountId, payload, idempotencyKey)
      setNotice(result.message || "Post scheduled.")
      setIdempotencyKey(generateIdempotencyKey("social"))
      setScheduleOpen(false)
      await loadStatus()
    } catch (err) {
      setComposeError(errorMessage(err))
      setScheduleOpen(false)
    } finally {
      setScheduling(false)
    }
  }

  // ----------------------------------------------------------------- history

  const fetchHistory = useCallback(async () => {
    try {
      setHistoryLoading(true)
      setHistoryError(null)
      const data = await api.social.listPosts({
        platform: historyPlatform || undefined,
        status: historyStatus || undefined,
        limit: 100,
      })
      setHistory(data.items || [])
    } catch (err) {
      setHistoryError(errorMessage(err))
    } finally {
      setHistoryLoading(false)
    }
  }, [historyPlatform, historyStatus])

  useEffect(() => {
    if (tab === "history") fetchHistory()
  }, [tab, fetchHistory])

  async function handleRetry() {
    if (!retryTarget || retrying) return
    try {
      setRetrying(true)
      const post = await api.scheduledPosts.retry(retryTarget.id)
      setNotice(`Retry finished: post is now ${post.status}.`)
      setRetryTarget(null)
      await fetchHistory()
      await loadStatus()
    } catch (err) {
      setHistoryError(errorMessage(err))
      setRetryTarget(null)
    } finally {
      setRetrying(false)
    }
  }

  async function handleCancelPost() {
    if (!cancelTarget || cancelling) return
    try {
      setCancelling(true)
      await api.scheduledPosts.cancel(cancelTarget.id)
      setNotice("Scheduled post cancelled.")
      setCancelTarget(null)
      await fetchHistory()
      await loadStatus()
    } catch (err) {
      setHistoryError(errorMessage(err))
      setCancelTarget(null)
    } finally {
      setCancelling(false)
    }
  }

  function openReschedule(post: any) {
    setRescheduleError(null)
    setReschedulePost(post)
    setRescheduleAt(nowPlusInZone(60, rescheduleTimezone))
  }

  async function handleReschedule() {
    if (!reschedulePost || rescheduling) return
    if (!rescheduleAt) {
      setRescheduleError("Choose a new date and time.")
      return
    }
    try {
      setRescheduling(true)
      setRescheduleError(null)
      await api.scheduledPosts.reschedule(reschedulePost.id, {
        scheduled_at: zonedInputToUtcIso(rescheduleAt, rescheduleTimezone),
        timezone: rescheduleTimezone,
      })
      setNotice("Post rescheduled.")
      setReschedulePost(null)
      await fetchHistory()
    } catch (err) {
      setRescheduleError(errorMessage(err))
    } finally {
      setRescheduling(false)
    }
  }

  // ------------------------------------------------------------------ render

  if (loading && !statusData) {
    return (
      <div>
        <PageHeader title="Social Media" description="Connect accounts, generate platform-specific posts and publish or schedule them." />
        <LoadingState label="Loading social accounts..." />
      </div>
    )
  }

  if (error && !statusData) {
    return (
      <div>
        <PageHeader title="Social Media" />
        <ErrorState message={error} onRetry={loadStatus} />
      </div>
    )
  }

  const composeCap = capabilityFor(composePlatform)
  const composeAccounts = accounts.filter((account: any) => account.platform === composePlatform)

  return (
    <div className="space-y-5">
      <PageHeader
        title="Social Media"
        description="Connect LinkedIn, Facebook, Instagram, X and YouTube accounts, generate AI copy and publish or schedule posts."
        actions={
          <Button variant="outline" size="sm" onClick={loadStatus} loading={loading}>
            <RefreshCw className="w-4 h-4 mr-1" />
            Refresh
          </Button>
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
      {mode === "mock" ? (
        <Alert variant="info" title="Social mock mode">
          Publishing and OAuth are simulated in mock mode. No real platform calls are made.
        </Alert>
      ) : (
        <Alert variant="warning" title="Live social mode">
          Publishing sends content to real platform accounts. Review every post before publishing.
        </Alert>
      )}
      {warnings.length > 0 && (
        <Alert variant="warning" title="Account warnings">
          <ul className="list-disc pl-4 space-y-0.5">
            {warnings.map((warning: string, index: number) => (
              <li key={index}>{warning}</li>
            ))}
          </ul>
        </Alert>
      )}

      <div className="flex flex-wrap gap-1 bg-white border border-border rounded-lg p-1 w-fit">
        {[
          { id: "accounts", label: "Accounts" },
          { id: "compose", label: "Compose & Publish" },
          { id: "history", label: "History & Failures" },
        ].map((item) => (
          <Button
            key={item.id}
            size="sm"
            variant={tab === item.id ? "primary" : "ghost"}
            onClick={() => setTab(item.id as typeof tab)}
          >
            {item.label}
          </Button>
        ))}
      </div>

      {tab === "accounts" && (
        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle>Connect a platform</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="grid grid-cols-1 sm:grid-cols-4 gap-3 items-end">
                <Select
                  label="Platform"
                  options={PLATFORMS.map((platform) => ({ value: platform, label: platformLabel(platform) }))}
                  value={connectPlatform}
                  onChange={(event) => {
                    setConnectPlatform(event.target.value)
                    setConnectType(event.target.value === "youtube" ? "channel" : "person")
                  }}
                />
                <Select
                  label="Account type"
                  options={[
                    { value: "person", label: "Person / Profile" },
                    { value: "page", label: "Page / Business" },
                    { value: "channel", label: "Channel" },
                  ]}
                  value={connectType}
                  onChange={(event) => setConnectType(event.target.value)}
                />
                <div className="sm:col-span-2">
                  <Button onClick={handleConnect} loading={connecting} disabled={connecting}>
                    <Link2 className="w-4 h-4 mr-1" />
                    Connect {platformLabel(connectPlatform)}
                  </Button>
                </div>
              </div>
              {connectError && <Alert variant="error" onDismiss={() => setConnectError(null)}>{connectError}</Alert>}
              <p className="text-xs text-fillip-purple-500">
                You will be asked to open the authorization page and paste back the code to finish connecting.
              </p>
            </CardContent>
          </Card>

          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            {PLATFORMS.map((platform) => {
              const cap = capabilityFor(platform)
              const platformAccounts = accounts.filter((account: any) => account.platform === platform)
              return (
                <Card key={platform}>
                  <CardHeader className="flex items-center justify-between">
                    <div>
                      <CardTitle>{platformLabel(platform)}</CardTitle>
                      <p className="text-xs text-fillip-purple-500 mt-1">
                        {platformAccounts.length} connected
                      </p>
                    </div>
                    <Badge variant={platformAccounts.length > 0 ? "success" : "default"}>
                      {platformAccounts.length > 0 ? "Connected" : "Not connected"}
                    </Badge>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    {cap && (
                      <p className="text-xs text-fillip-purple-500">
                        Caption limit {cap.caption_limit} chars · {cap.hashtag_limit} hashtags
                        {cap.requires_media ? " · media required" : ""}
                      </p>
                    )}
                    {platformAccounts.length === 0 ? (
                      <p className="text-sm text-fillip-purple-500">No accounts connected.</p>
                    ) : (
                      <ul className="space-y-2">
                        {platformAccounts.map((account: any) => (
                          <li
                            key={account.id}
                            className="flex items-center justify-between gap-2 border border-border rounded-md px-3 py-2"
                          >
                            <div className="min-w-0">
                              <p className="text-sm font-medium truncate">{account.display_name}</p>
                              <p className="text-xs text-fillip-purple-500">
                                {account.account_type}
                                {account.username ? ` · @${account.username}` : ""}
                              </p>
                            </div>
                            <Button variant="outline" size="sm" onClick={() => setDisconnectTarget(account)}>
                              <Unlink className="w-3.5 h-3.5 mr-1" />
                              Disconnect
                            </Button>
                          </li>
                        ))}
                      </ul>
                    )}
                  </CardContent>
                </Card>
              )
            })}
          </div>
        </div>
      )}

      {tab === "compose" && (
        <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
          <Card className="xl:col-span-2">
            <CardHeader>
              <CardTitle>Generate social copy</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <Select
                  label="Platform"
                  options={PLATFORMS.map((platform) => ({ value: platform, label: platformLabel(platform) }))}
                  value={composePlatform}
                  onChange={(event) => {
                    const nextPlatform = event.target.value
                    setComposePlatform(nextPlatform)
                    if (draft) setDraft({ ...draft, platform: nextPlatform })
                  }}
                />
                <Select
                  label="Account"
                  options={
                    composeAccounts.length > 0
                      ? composeAccounts.map((account: any) => ({
                          value: account.id,
                          label: account.display_name,
                        }))
                      : [{ value: "", label: "No connected account" }]
                  }
                  value={composeAccountId}
                  onChange={(event) => setComposeAccountId(event.target.value)}
                  disabled={composeAccounts.length === 0}
                />
                <Select
                  label="Tone"
                  options={TONES}
                  value={tone}
                  onChange={(event) => setTone(event.target.value)}
                />
              </div>
              {composeAccounts.length === 0 && (
                <Alert variant="warning">
                  No {platformLabel(composePlatform)} account is connected. Connect one in the Accounts tab before publishing.{" "}
                  <button type="button" className="underline" onClick={() => setTab("accounts")}>
                    Go to Accounts
                  </button>
                </Alert>
              )}
              <div className="flex flex-wrap gap-1 bg-fillip-purple-100 rounded-md p-1 w-fit">
                <Button
                  size="sm"
                  variant={sourceMode === "topic" ? "primary" : "ghost"}
                  onClick={() => setSourceMode("topic")}
                >
                  From a topic
                </Button>
                <Button
                  size="sm"
                  variant={sourceMode === "blog" ? "primary" : "ghost"}
                  onClick={() => setSourceMode("blog")}
                >
                  From one of my blogs
                </Button>
              </div>
              {sourceMode === "topic" ? (
                <Textarea
                  label="Topic"
                  placeholder="What should the post be about?"
                  value={composeTopic}
                  onChange={(event) => setComposeTopic(event.target.value)}
                  rows={2}
                />
              ) : (
                <Select
                  label="Source blog"
                  placeholder="Choose a blog"
                  options={blogs.map((blog: any) => ({
                    value: blog.id,
                    label: `${blog.title || "Untitled"} (${blog.status})`,
                  }))}
                  value={sourceBlogId}
                  onChange={(event) => setSourceBlogId(event.target.value)}
                />
              )}
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 items-end">
                <Select
                  label="Language"
                  options={[
                    { value: "", label: "Use default" },
                    { value: "en", label: "English" },
                    { value: "hi", label: "Hindi" },
                    { value: "es", label: "Spanish" },
                    { value: "fr", label: "French" },
                  ]}
                  value={language}
                  onChange={(event) => setLanguage(event.target.value)}
                />
                <div className="sm:col-span-2">
                  <Button onClick={handleGenerate} loading={generating} disabled={generating}>
                    <Sparkles className="w-4 h-4 mr-1" />
                    {generating ? "Generating..." : "Generate with AI"}
                  </Button>
                </div>
              </div>
              {generating && generationSteps.length > 0 && (
                <div className="text-xs text-fillip-purple-600 space-y-1" role="status">
                  {generationSteps.map((step) => (
                    <p key={step}>• {step}</p>
                  ))}
                </div>
              )}
              {composeError && (
                <Alert variant="error" onDismiss={() => setComposeError(null)}>
                  {composeError}
                </Alert>
              )}

              {draft && (
                <div className="border-t border-border pt-4 space-y-3">
                  <div className="flex items-center justify-between">
                    <h4 className="font-medium text-fillip-purple-800">Edit post draft</h4>
                    <Badge variant="info">{platformLabel(draft.platform)}</Badge>
                  </div>
                  {composeCap?.supports_title && (
                    <>
                      <Input
                        label={`Title (max ${composeCap.title_limit || 100} chars)`}
                        value={draft.title}
                        onChange={(event) => setDraft({ ...draft, title: event.target.value })}
                      />
                      <Textarea
                        label={`Description (max ${composeCap.description_limit || 5000} chars)`}
                        value={draft.description}
                        onChange={(event) => setDraft({ ...draft, description: event.target.value })}
                        rows={4}
                      />
                    </>
                  )}
                  <Textarea
                    label={`Caption (max ${composeCap?.caption_limit || 3000} chars)`}
                    value={draft.caption}
                    onChange={(event) => setDraft({ ...draft, caption: event.target.value })}
                    rows={5}
                  />
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    <Input
                      label="Hashtags (comma or space separated)"
                      value={draft.hashtags}
                      onChange={(event) => setDraft({ ...draft, hashtags: event.target.value })}
                      helperText={`Maximum ${composeCap?.hashtag_limit ?? "—"} hashtags`}
                    />
                    <Input
                      label="Link"
                      value={draft.link}
                      onChange={(event) => setDraft({ ...draft, link: event.target.value })}
                    />
                    <Input
                      label="Image URL"
                      value={draft.image_url}
                      onChange={(event) => setDraft({ ...draft, image_url: event.target.value })}
                    />
                    <Input
                      label="Video URL"
                      value={draft.video_url}
                      onChange={(event) => setDraft({ ...draft, video_url: event.target.value })}
                    />
                    <Select
                      label="Visibility"
                      options={VISIBILITY}
                      value={draft.visibility}
                      onChange={(event) => setDraft({ ...draft, visibility: event.target.value })}
                    />
                  </div>
                  <div className="flex flex-wrap gap-2 pt-1">
                    <Button
                      onClick={() => setPublishOpen(true)}
                      disabled={!composeAccountId || !draft.caption.trim()}
                    >
                      <Send className="w-4 h-4 mr-1" />
                      Publish Now
                    </Button>
                    <Button
                      variant="secondary"
                      onClick={openSchedule}
                      disabled={!composeAccountId || !draft.caption.trim()}
                    >
                      <Clock className="w-4 h-4 mr-1" />
                      Schedule
                    </Button>
                    <Button variant="ghost" onClick={() => { setDraft(null); setPreview(null) }}>
                      Clear draft
                    </Button>
                  </div>
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Preview</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {previewLoading && <LoadingState label="Checking platform limits..." />}
              {previewError && <Alert variant="error">{previewError}</Alert>}
              {!draft && (
                <EmptyState
                  title="No draft to preview"
                  description="Generate or write a post to see a platform preview and character limits."
                />
              )}
              {draft && preview && (
                <>
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge variant={preview.valid ? "success" : "danger"}>
                      {preview.valid ? "Ready to publish" : "Fix issues"}
                    </Badge>
                    <Badge variant="info">{platformLabel(preview.platform)}</Badge>
                    {activeAccount && <span className="text-xs text-fillip-purple-500">{activeAccount.display_name}</span>}
                  </div>
                  <div className="border border-border rounded-md p-3 bg-fillip-purple-50">
                    {preview.title && <p className="font-semibold text-sm mb-1">{preview.title}</p>}
                    <p className="text-sm whitespace-pre-wrap break-words text-fillip-purple-900">
                      {preview.caption}
                    </p>
                    {preview.description && (
                      <p className="text-sm whitespace-pre-wrap break-words mt-2 text-fillip-purple-800">
                        {preview.description}
                      </p>
                    )}
                    {preview.link && (
                      <p className="text-xs text-fillip-purple-600 mt-2 break-all flex items-center gap-1">
                        <ExternalLink className="w-3 h-3" />
                        {preview.link}
                      </p>
                    )}
                  </div>
                  <div className="grid grid-cols-2 gap-2 text-sm">
                    <div className="border border-border rounded-md p-2">
                      <p className="text-xs text-fillip-purple-500">Characters</p>
                      <p className={`font-medium ${preview.character_count > preview.caption_limit ? "text-red-700" : ""}`}>
                        {preview.character_count} / {preview.caption_limit}
                      </p>
                    </div>
                    <div className="border border-border rounded-md p-2">
                      <p className="text-xs text-fillip-purple-500">Hashtags</p>
                      <p className={`font-medium ${preview.hashtag_count > preview.hashtag_limit ? "text-red-700" : ""}`}>
                        {preview.hashtag_count} / {preview.hashtag_limit}
                      </p>
                    </div>
                  </div>
                  {preview.warnings?.length > 0 && (
                    <Alert variant="warning" title="Platform checks">
                      <ul className="list-disc pl-4 space-y-0.5">
                        {preview.warnings.map((warning: string, index: number) => (
                          <li key={index}>{warning}</li>
                        ))}
                      </ul>
                    </Alert>
                  )}
                  {composeCap?.notes && (
                    <p className="text-xs text-fillip-purple-500">{composeCap.notes}</p>
                  )}
                </>
              )}
              {draft && !preview && !previewLoading && !previewError && (
                <p className="text-sm text-fillip-purple-500">Preview will appear as you edit the draft.</p>
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {tab === "history" && (
        <div className="space-y-4">
          <Card>
            <CardContent className="flex flex-col sm:flex-row gap-3 sm:items-end">
              <Select
                label="Platform"
                options={[
                  { value: "", label: "All platforms" },
                  ...PLATFORMS.map((platform) => ({ value: platform, label: platformLabel(platform) })),
                ]}
                value={historyPlatform}
                onChange={(event) => setHistoryPlatform(event.target.value)}
              />
              <Select
                label="Status"
                options={HISTORY_STATUS}
                value={historyStatus}
                onChange={(event) => setHistoryStatus(event.target.value)}
              />
              <div className="flex gap-2">
                <Button variant="outline" onClick={fetchHistory} loading={historyLoading}>
                  <RefreshCw className="w-4 h-4 mr-1" />
                  Refresh
                </Button>
                <Button
                  variant={historyStatus === "failed" ? "primary" : "outline"}
                  onClick={() => setHistoryStatus(historyStatus === "failed" ? "" : "failed")}
                >
                  Failed only
                </Button>
              </div>
            </CardContent>
          </Card>

          {historyError && (
            <Alert variant="error" onDismiss={() => setHistoryError(null)}>
              {historyError}
            </Alert>
          )}

          <Card>
            <CardContent className="p-0">
              {historyLoading && history.length === 0 ? (
                <LoadingState label="Loading post history..." />
              ) : history.length === 0 ? (
                <EmptyState
                  title="No posts found"
                  description="Publish or schedule a post and it will be listed here."
                />
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <Th>Post</Th>
                      <Th>Platform</Th>
                      <Th>Status</Th>
                      <Th>When</Th>
                      <Th className="text-right">Actions</Th>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {history.map((post: any) => (
                      <TableRow key={post.id}>
                        <Td>
                          <div className="max-w-sm">
                            <p className="text-sm text-fillip-purple-900 break-words">
                              {truncate(post.title || post.caption || "Social post", 140)}
                            </p>
                            {post.error && (
                              <p className="text-xs text-red-700 mt-1 break-words">{post.error}</p>
                            )}
                            {post.url && (
                              <a
                                href={post.url}
                                target="_blank"
                                rel="noreferrer"
                                className="text-xs text-fillip-purple-600 underline break-all"
                              >
                                {post.url}
                              </a>
                            )}
                            {post.attempts > 0 && (
                              <p className="text-xs text-fillip-purple-500">Attempts: {post.attempts}</p>
                            )}
                          </div>
                        </Td>
                        <Td>
                          <Badge variant="info">{platformLabel(post.platform)}</Badge>
                        </Td>
                        <Td>
                          <div className="flex flex-wrap gap-1">
                            <Badge variant={getStatusColor(post.status)}>{post.status}</Badge>
                            {post.simulated && <Badge variant="warning">simulated</Badge>}
                          </div>
                        </Td>
                        <Td>
                          <div className="text-xs">
                            {post.status === "scheduled" && post.scheduled_at ? (
                              <>
                                <p>Scheduled</p>
                                <p className="text-fillip-purple-500">
                                  {formatInTimezone(post.scheduled_at, settings?.scheduler_timezone)}
                                </p>
                              </>
                            ) : post.published_at ? (
                              <>
                                <p>Published</p>
                                <p className="text-fillip-purple-500">
                                  {formatInTimezone(post.published_at, settings?.scheduler_timezone)}
                                </p>
                              </>
                            ) : (
                              <span className="text-fillip-purple-500">—</span>
                            )}
                          </div>
                        </Td>
                        <Td>
                          <div className="flex flex-wrap justify-end gap-1.5">
                            {post.status === "failed" && (
                              <Button size="sm" onClick={() => setRetryTarget(post)}>
                                <RefreshCw className="w-3.5 h-3.5 mr-1" />
                                Retry
                              </Button>
                            )}
                            {post.status === "scheduled" && (
                              <>
                                <Button size="sm" variant="outline" onClick={() => openReschedule(post)}>
                                  <Clock className="w-3.5 h-3.5 mr-1" />
                                  Reschedule
                                </Button>
                                <Button size="sm" variant="danger" onClick={() => setCancelTarget(post)}>
                                  <XCircle className="w-3.5 h-3.5 mr-1" />
                                  Cancel
                                </Button>
                              </>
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
        </div>
      )}

      {/* OAuth start / complete modal */}
      <Modal
        isOpen={Boolean(connectionData)}
        onClose={() => !completing && setConnectionData(null)}
        title={`Connect ${platformLabel(connectionData?.platform)}`}
      >
        {connectionData && (
          <div className="space-y-4">
            {connectError && <Alert variant="error">{connectError}</Alert>}
            <Alert variant="info">{connectionData.instructions}</Alert>
            <div className="space-y-1">
              <p className="text-xs uppercase text-fillip-purple-500">Authorization URL</p>
              <a
                href={connectionData.authorization_url}
                target="_blank"
                rel="noreferrer"
                className="text-sm text-fillip-purple-700 underline break-all flex items-start gap-1"
              >
                <ExternalLink className="w-4 h-4 mt-0.5 flex-shrink-0" />
                {connectionData.authorization_url}
              </a>
              <Button
                variant="outline"
                size="sm"
                className="mt-2"
                onClick={() => window.open(connectionData.authorization_url, "_blank", "noopener,noreferrer")}
              >
                <ExternalLink className="w-4 h-4 mr-1" />
                Open authorization page
              </Button>
            </div>
            <div className="text-xs text-fillip-purple-500 space-y-0.5">
              <p>Redirect URI: {connectionData.redirect_uri}</p>
              <p>State: {connectionData.state}</p>
              <p>Link expires: {formatInTimezone(connectionData.expires_at)}</p>
            </div>
            <Input
              label="Authorization code"
              value={completeCode}
              onChange={(event) => setCompleteCode(event.target.value)}
              helperText="Paste the code shown after approving access. In mock mode any non-empty code works."
            />
            <Input
              label="External account ID (optional)"
              value={completeExternalId}
              onChange={(event) => setCompleteExternalId(event.target.value)}
              helperText="Needed by some platforms/pages; leave empty if unknown."
            />
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setConnectionData(null)} disabled={completing}>
                Cancel
              </Button>
              <Button onClick={handleCompleteConnection} loading={completing} disabled={completing || !completeCode.trim()}>
                <CheckCircle2 className="w-4 h-4 mr-1" />
                Complete connection
              </Button>
            </div>
          </div>
        )}
      </Modal>

      <ConfirmDialog
        isOpen={Boolean(disconnectTarget)}
        title="Disconnect account?"
        message={`"${disconnectTarget?.display_name || "Account"}" will be disconnected from the dashboard. Scheduled posts for this account may fail until it is reconnected.`}
        confirmLabel={disconnecting ? "Disconnecting..." : "Disconnect"}
        danger
        loading={disconnecting}
        onConfirm={handleDisconnect}
        onClose={() => setDisconnectTarget(null)}
      />

      <ConfirmDialog
        isOpen={publishOpen}
        title={mode === "mock" ? "Simulate publishing now?" : "Publish to the platform now?"}
        message={
          mode === "mock"
            ? "This is mock mode: the post is recorded as simulated and nothing is sent to the real platform."
            : "This will immediately publish the post to your connected account. This cannot be undone."
        }
        confirmLabel={publishing ? "Publishing..." : "Publish Now"}
        danger={false}
        loading={publishing}
        onConfirm={handlePublishNow}
        onClose={() => setPublishOpen(false)}
      />

      <ConfirmDialog
        isOpen={scheduleOpen}
        title="Schedule this post"
        message={`Pick when to publish to ${platformLabel(composePlatform)}.${mode === "mock" ? " In mock mode publishing will be simulated when due." : ""}`}
        confirmLabel={scheduling ? "Scheduling..." : "Schedule Post"}
        danger={false}
        loading={scheduling}
        onConfirm={handleSchedulePost}
        onClose={() => setScheduleOpen(false)}
      >
        <div className="space-y-3">
          <Input
            label={`Date & time (${scheduleTimezone})`}
            type="datetime-local"
            value={scheduleAt}
            onChange={(event) => setScheduleAt(event.target.value)}
          />
          <Select
            label="Timezone"
            options={timezoneOptions}
            value={scheduleTimezone}
            onChange={(event) => {
              const nextTz = event.target.value
              setScheduleTimezone(nextTz)
              setScheduleAt(nowPlusInZone(60, nextTz))
            }}
          />
        </div>
      </ConfirmDialog>

      <ConfirmDialog
        isOpen={Boolean(retryTarget)}
        title="Retry failed post?"
        message={
          mode === "mock"
            ? "This retries publishing in mock mode (simulated)."
            : "This will attempt to publish the post to the real platform again."
        }
        confirmLabel={retrying ? "Retrying..." : "Retry now"}
        danger={false}
        loading={retrying}
        onConfirm={handleRetry}
        onClose={() => setRetryTarget(null)}
      />

      <ConfirmDialog
        isOpen={Boolean(cancelTarget)}
        title="Cancel scheduled post?"
        message="The scheduled post will be cancelled and will not be published."
        confirmLabel={cancelling ? "Cancelling..." : "Cancel post"}
        danger
        loading={cancelling}
        onConfirm={handleCancelPost}
        onClose={() => setCancelTarget(null)}
      />

      <Modal
        isOpen={Boolean(reschedulePost)}
        onClose={() => setReschedulePost(null)}
        title="Reschedule post"
        size="sm"
      >
        {reschedulePost && (
          <div className="space-y-4">
            <p className="text-sm text-fillip-purple-700">
              {truncate(reschedulePost.title || reschedulePost.caption || "Social post", 100)}
            </p>
            {rescheduleError && <Alert variant="error">{rescheduleError}</Alert>}
            <Input
              label={`New date & time (${rescheduleTimezone})`}
              type="datetime-local"
              value={rescheduleAt}
              onChange={(event) => setRescheduleAt(event.target.value)}
            />
            <Select
              label="Timezone"
              options={timezoneOptions}
              value={rescheduleTimezone}
              onChange={(event) => {
                const nextTz = event.target.value
                setRescheduleTimezone(nextTz)
                setRescheduleAt(nowPlusInZone(60, nextTz))
              }}
            />
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setReschedulePost(null)} disabled={rescheduling}>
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
