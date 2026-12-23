import React, { useEffect, useMemo, useState } from "react"
import { Link } from "react-router-dom"
import { Image as ImageIcon, RefreshCw, Save, Send, Sparkles, Clock, Eye, Pencil } from "lucide-react"
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Select,
  Textarea,
} from "../components/ui"
import { Alert, ConfirmDialog, PageHeader } from "../components/Feedback"
import { api, errorMessage } from "../lib/api"
import {
  formatInTimezone,
  generateIdempotencyKey,
  nowPlusInZone,
  zonedInputToUtcIso,
} from "../lib/utils"

const LANGUAGES = [
  { value: "", label: "Use default language" },
  { value: "en", label: "English" },
  { value: "hi", label: "Hindi" },
  { value: "es", label: "Spanish" },
  { value: "fr", label: "French" },
  { value: "de", label: "German" },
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

interface DraftFields {
  title: string
  slug: string
  excerpt: string
  body_markdown: string
  category: string
  tags: string
  featured_image: string
  alt_text: string
  author_name: string
  meta_title: string
  meta_description: string
  focus_keyword: string
  secondary_keywords: string
}

function toDraftFields(blog: any): DraftFields {
  return {
    title: blog.title || "",
    slug: blog.slug || "",
    excerpt: blog.excerpt || "",
    body_markdown: blog.body_markdown || "",
    category: blog.category || "",
    tags: (blog.tags || []).join(", "),
    featured_image: blog.featured_image || "",
    alt_text: blog.alt_text || "",
    author_name: blog.author_name || "",
    meta_title: blog.meta_title || "",
    meta_description: blog.meta_description || "",
    focus_keyword: blog.focus_keyword || "",
    secondary_keywords: (blog.secondary_keywords || []).join(", "),
  }
}

function splitList(value: string): string[] {
  return value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean)
}

export default function BlogCreatorPage() {
  const [settings, setSettings] = useState<any>(null)
  const [topic, setTopic] = useState("")
  const [description, setDescription] = useState("")
  const [audience, setAudience] = useState("")
  const [tone, setTone] = useState("")
  const [category, setCategory] = useState("")
  const [language, setLanguage] = useState("")
  const [targetWordCount, setTargetWordCount] = useState(1200)
  const [generateImage, setGenerateImage] = useState(false)

  const [generating, setGenerating] = useState(false)
  const [generateError, setGenerateError] = useState<string | null>(null)
  const [generated, setGenerated] = useState<any>(null)
  const [blogId, setBlogId] = useState<string>("")
  const [blogStatus, setBlogStatus] = useState<string>("draft")
  const [simulated, setSimulated] = useState(false)
  const [draft, setDraft] = useState<DraftFields | null>(null)
  const [idempotencyKey, setIdempotencyKey] = useState(() => generateIdempotencyKey("gen"))

  const [view, setView] = useState<"edit" | "preview">("edit")
  const [saving, setSaving] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [successMessage, setSuccessMessage] = useState<string | null>(null)

  const [publishOpen, setPublishOpen] = useState(false)
  const [publishing, setPublishing] = useState(false)

  const [scheduleOpen, setScheduleOpen] = useState(false)
  const [scheduleAt, setScheduleAt] = useState("")
  const [scheduleTimezone, setScheduleTimezone] = useState("UTC")
  const [scheduling, setScheduling] = useState(false)

  const [imageLoading, setImageLoading] = useState(false)

  useEffect(() => {
    api.settings
      .overview()
      .then((data) => {
        setSettings(data)
        const tz = data.scheduler_timezone || data.timezone?.default || "UTC"
        setScheduleTimezone(tz)
        setLanguage(data.default_language || "")
      })
      .catch(() => {
        // Settings are optional for the creator; defaults stay usable.
      })
  }, [])

  const categories = useMemo(() => {
    const list: string[] = settings?.category_list || []
    return [
      { value: "", label: "Auto-detect category" },
      ...list.map((item: string) => ({ value: item, label: item })),
    ]
  }, [settings])

  const timezoneOptions = useMemo(() => {
    const opts: string[] = settings?.timezone?.options || DEFAULT_TIMEZONES
    return opts.map((tz: string) => ({ value: tz, label: tz }))
  }, [settings])

  const wordCount = useMemo(
    () => (draft?.body_markdown || "").trim().split(/\s+/).filter(Boolean).length,
    [draft]
  )

  function updateField(field: keyof DraftFields, value: string) {
    setDraft((current) => (current ? { ...current, [field]: value } : current))
  }

  async function handleGenerate() {
    if (!topic.trim()) {
      setGenerateError("Please enter a topic first.")
      return
    }
    if (generating) return
    try {
      setGenerating(true)
      setGenerateError(null)
      setActionError(null)
      setSuccessMessage(null)
      setNotice(null)
      const result = await api.blogs.generate({
        topic: topic.trim(),
        description: description.trim(),
        audience: audience.trim(),
        tone: tone.trim(),
        category,
        generate_image: generateImage,
        target_word_count: Number(targetWordCount) || 1200,
        language: language || undefined,
        idempotency_key: idempotencyKey,
      })
      setGenerated(result)
      setBlogId(result.blog?.id || "")
      setBlogStatus(result.blog?.status || "draft")
      setSimulated(Boolean(result.blog?.simulated))
      setDraft(toDraftFields(result.blog || {}))
      setView("edit")
      setIdempotencyKey(generateIdempotencyKey("gen"))
      setNotice(
        `Draft saved (${result.blog?.status || "draft"}). Review and edit below, then publish or schedule when ready.`
      )
    } catch (err) {
      setGenerateError(errorMessage(err))
      setIdempotencyKey(generateIdempotencyKey("gen"))
    } finally {
      setGenerating(false)
    }
  }

  function buildPatchPayload() {
    if (!draft) return null
    return {
      title: draft.title,
      slug: draft.slug,
      excerpt: draft.excerpt,
      body_markdown: draft.body_markdown,
      category: draft.category,
      tags: splitList(draft.tags),
      featured_image: draft.featured_image,
      alt_text: draft.alt_text,
      author_name: draft.author_name,
      meta_title: draft.meta_title,
      meta_description: draft.meta_description,
      focus_keyword: draft.focus_keyword,
      secondary_keywords: splitList(draft.secondary_keywords),
    }
  }

  async function saveDraft(showNotice = true): Promise<boolean> {
    if (!blogId || !draft) return false
    const payload = buildPatchPayload()
    if (!payload) return false
    try {
      setSaving(true)
      setActionError(null)
      const updated = await api.blogs.update(blogId, payload)
      setBlogStatus(updated.status || blogStatus)
      setSimulated(Boolean(updated.simulated))
      if (showNotice) setNotice("Changes saved.")
      return true
    } catch (err) {
      setActionError(errorMessage(err))
      return false
    } finally {
      setSaving(false)
    }
  }

  async function handlePublish() {
    if (!blogId || publishing) return
    const saved = await saveDraft(false)
    if (!saved) {
      setPublishOpen(false)
      return
    }
    try {
      setPublishing(true)
      setActionError(null)
      const result = await api.blogs.publish(blogId, true)
      setBlogStatus("published")
      setSimulated(Boolean(result.simulated))
      setSuccessMessage(
        result.simulated
          ? `Published in mock CMS (simulated). ${result.url ? `Preview URL: ${result.url}` : ""}`
          : `Published successfully. ${result.url ? `URL: ${result.url}` : ""}`
      )
      setNotice(null)
      setPublishOpen(false)
    } catch (err) {
      setActionError(errorMessage(err))
      setPublishOpen(false)
    } finally {
      setPublishing(false)
    }
  }

  function openSchedule() {
    setScheduleAt(nowPlusInZone(60, scheduleTimezone))
    setActionError(null)
    setScheduleOpen(true)
  }

  async function handleSchedule() {
    if (!blogId || !scheduleAt || scheduling) return
    if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(scheduleAt)) {
      setActionError("Please choose a valid date and time.")
      return
    }
    const saved = await saveDraft(false)
    if (!saved) return
    try {
      setScheduling(true)
      setActionError(null)
      const scheduled = await api.blogSchedule.create({
        blog_id: blogId,
        scheduled_at: zonedInputToUtcIso(scheduleAt, scheduleTimezone),
        timezone: scheduleTimezone,
        idempotency_key: generateIdempotencyKey("sched"),
      })
      setSuccessMessage(
        `Blog scheduled for ${formatInTimezone(scheduled.scheduled_at, scheduled.timezone)} (${scheduled.timezone}). Manage it in the Scheduler.`
      )
      setScheduleOpen(false)
    } catch (err) {
      setActionError(errorMessage(err))
    } finally {
      setScheduling(false)
    }
  }

  async function handleGenerateImage() {
    if (!blogId || imageLoading) return
    if (!draft) return
    try {
      setImageLoading(true)
      setActionError(null)
      const result = await api.blogs.generateImage(blogId, {
        title: draft.title,
        category: draft.category,
        focus_keyword: draft.focus_keyword,
        alt_text: draft.alt_text,
      })
      const updated = result.blog || {}
      setDraft((current) =>
        current
          ? {
              ...current,
              featured_image: updated.featured_image || current.featured_image,
              alt_text: updated.alt_text || current.alt_text,
            }
          : current
      )
      setNotice("Featured image generated and attached.")
    } catch (err) {
      setActionError(errorMessage(err))
    } finally {
      setImageLoading(false)
    }
  }

  const validation = generated?.validation

  return (
    <div className="space-y-6">
      <PageHeader
        title="AI Blog Creator"
        description="Enter a topic and let AI research, write and optimize a blog draft. Review the draft, then explicitly publish or schedule it."
        actions={
          <Link to="/blogs">
            <Button variant="outline" size="sm">
              All blogs
            </Button>
          </Link>
        }
      />

      <Card>
        <CardHeader>
          <CardTitle>1. What should the blog be about?</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <Textarea
            label="Topic"
            placeholder="Example: How small businesses can use AI automation to save time"
            value={topic}
            onChange={(event) => setTopic(event.target.value)}
            required
            disabled={generating}
          />
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <Textarea
              label="Short description / brief (optional)"
              placeholder="Key angle, points to cover, or things to avoid. Leave empty to let AI research the topic."
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              rows={2}
              disabled={generating}
            />
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <Input
                label="Target audience (optional)"
                placeholder="e.g. small business owners"
                value={audience}
                onChange={(event) => setAudience(event.target.value)}
                disabled={generating}
              />
              <Input
                label="Tone (optional)"
                placeholder="e.g. practical, friendly"
                value={tone}
                onChange={(event) => setTone(event.target.value)}
                disabled={generating}
                helperText="Defaults to professional B2B writing."
              />
            </div>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
            <Select
              label="Category"
              options={categories}
              value={category}
              onChange={(event) => setCategory(event.target.value)}
              disabled={generating}
            />
            <Select
              label="Language"
              options={LANGUAGES}
              value={language}
              onChange={(event) => setLanguage(event.target.value)}
              disabled={generating}
            />
            <Input
              label="Target word count"
              type="number"
              min={300}
              max={5000}
              step={100}
              value={targetWordCount}
              onChange={(event) => setTargetWordCount(Number(event.target.value))}
              disabled={generating}
            />
            <div className="flex items-end pb-2">
              <label className="inline-flex items-center gap-2 text-sm text-fillip-purple-800">
                <input
                  type="checkbox"
                  checked={generateImage}
                  onChange={(event) => setGenerateImage(event.target.checked)}
                  disabled={generating}
                />
                Generate featured image
              </label>
            </div>
          </div>
          {generateImage && settings && !settings.image_configured && (
            <Alert variant="warning">
              No image provider is configured. You can still generate the blog without an image, or configure one in Settings first.
            </Alert>
          )}
          {generateError && (
            <Alert variant="error" title="Could not generate blog" onDismiss={() => setGenerateError(null)}>
              {generateError}
            </Alert>
          )}
          <div className="flex flex-wrap items-center gap-3">
            <Button onClick={handleGenerate} loading={generating} disabled={generating || !topic.trim()}>
              <Sparkles className="w-4 h-4 mr-1" />
              {generating ? "Writing your blog..." : generated ? "Generate another draft" : "Generate Blog"}
            </Button>
            {generating && (
              <span className="text-sm text-fillip-purple-600">
                AI is researching, outlining and writing. This can take up to a minute.
              </span>
            )}
          </div>
        </CardContent>
      </Card>

      {actionError && (
        <Alert variant="error" title="Action failed" onDismiss={() => setActionError(null)}>
          {actionError}
        </Alert>
      )}
      {successMessage && (
        <Alert variant="success" title="Done" onDismiss={() => setSuccessMessage(null)}>
          {successMessage}
        </Alert>
      )}
      {notice && (
        <Alert variant="info" onDismiss={() => setNotice(null)}>
          {notice}
        </Alert>
      )}

      {generated && draft && (
        <>
          {generated.warnings?.length > 0 && (
            <Alert variant="warning" title="Generation notes">
              <ul className="list-disc pl-4 space-y-0.5">
                {generated.warnings.map((warning: string, index: number) => (
                  <li key={index}>{warning}</li>
                ))}
              </ul>
            </Alert>
          )}
          {validation && (
            <Alert variant={validation.valid ? "success" : "warning"} title={validation.valid ? "Draft passes content checks" : "Draft needs attention"}>
              <p>
                {validation.word_count ?? wordCount} words · about {validation.reading_time_minutes ?? "—"} min read
              </p>
              {validation.errors?.length > 0 && (
                <ul className="list-disc pl-4 mt-1">
                  {validation.errors.map((item: string, index: number) => (
                    <li key={index}>{item}</li>
                  ))}
                </ul>
              )}
              {validation.warnings?.length > 0 && (
                <ul className="list-disc pl-4 mt-1">
                  {validation.warnings.map((item: string, index: number) => (
                    <li key={index}>{item}</li>
                  ))}
                </ul>
              )}
            </Alert>
          )}

          <Card>
            <CardHeader className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
              <div>
                <CardTitle>2. Review and edit</CardTitle>
                <p className="text-sm text-fillip-purple-500 mt-1 flex flex-wrap items-center gap-2">
                  <span>Draft ID: {blogId}</span>
                  <Badge variant={blogStatus === "published" ? "success" : "warning"}>{blogStatus}</Badge>
                  {simulated && <Badge variant="info">simulated</Badge>}
                  <span>{wordCount} words</span>
                </p>
              </div>
              <div className="flex items-center gap-1 bg-fillip-purple-100 rounded-md p-1">
                <Button
                  size="sm"
                  variant={view === "edit" ? "primary" : "ghost"}
                  onClick={() => setView("edit")}
                >
                  <Pencil className="w-3.5 h-3.5 mr-1" />
                  Edit
                </Button>
                <Button
                  size="sm"
                  variant={view === "preview" ? "primary" : "ghost"}
                  onClick={() => setView("preview")}
                >
                  <Eye className="w-3.5 h-3.5 mr-1" />
                  Preview
                </Button>
              </div>
            </CardHeader>
            <CardContent className="space-y-4">
              {view === "edit" ? (
                <div className="space-y-4">
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    <Input
                      label="Title"
                      value={draft.title}
                      onChange={(event) => updateField("title", event.target.value)}
                    />
                    <Input
                      label="Slug (URL)"
                      value={draft.slug}
                      onChange={(event) => updateField("slug", event.target.value)}
                      helperText="Leave empty to generate from the title"
                    />
                  </div>
                  <Textarea
                    label="Excerpt"
                    value={draft.excerpt}
                    onChange={(event) => updateField("excerpt", event.target.value)}
                    rows={2}
                  />
                  <Textarea
                    label="Blog content (Markdown)"
                    value={draft.body_markdown}
                    onChange={(event) => updateField("body_markdown", event.target.value)}
                    className="min-h-[360px] font-mono text-sm"
                  />
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                    <Input
                      label="Category"
                      value={draft.category}
                      onChange={(event) => updateField("category", event.target.value)}
                      list="creator-categories"
                    />
                    <datalist id="creator-categories">
                      {(settings?.category_list || []).map((item: string) => (
                        <option key={item} value={item} />
                      ))}
                    </datalist>
                    <Input
                      label="Tags (comma separated)"
                      value={draft.tags}
                      onChange={(event) => updateField("tags", event.target.value)}
                    />
                    <Input
                      label="Author"
                      value={draft.author_name}
                      onChange={(event) => updateField("author_name", event.target.value)}
                    />
                  </div>

                  <div className="border-t border-border pt-4">
                    <h4 className="font-medium text-fillip-purple-800 mb-3">SEO fields</h4>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                      <Input
                        label="Focus keyword (required to publish)"
                        value={draft.focus_keyword}
                        onChange={(event) => updateField("focus_keyword", event.target.value)}
                      />
                      <Input
                        label="Secondary keywords (comma separated)"
                        value={draft.secondary_keywords}
                        onChange={(event) => updateField("secondary_keywords", event.target.value)}
                      />
                      <Input
                        label="Meta title (required to publish)"
                        value={draft.meta_title}
                        onChange={(event) => updateField("meta_title", event.target.value)}
                        helperText={`${draft.meta_title.length} characters (aim for under 60)`}
                      />
                      <Textarea
                        label="Meta description (required to publish)"
                        value={draft.meta_description}
                        onChange={(event) => updateField("meta_description", event.target.value)}
                        rows={2}
                        helperText={`${draft.meta_description.length} characters (aim for under 155)`}
                      />
                    </div>
                  </div>

                  <div className="border-t border-border pt-4">
                    <h4 className="font-medium text-fillip-purple-800 mb-3">Featured image</h4>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                      <Input
                        label="Image URL"
                        value={draft.featured_image}
                        onChange={(event) => updateField("featured_image", event.target.value)}
                      />
                      <Input
                        label="Image alt text"
                        value={draft.alt_text}
                        onChange={(event) => updateField("alt_text", event.target.value)}
                      />
                    </div>
                    {draft.featured_image && (
                      <img
                        src={draft.featured_image}
                        alt={draft.alt_text || "Featured image preview"}
                        className="mt-3 max-h-56 rounded-md border border-border object-cover"
                      />
                    )}
                    <div className="mt-3">
                      <Button variant="outline" size="sm" onClick={handleGenerateImage} loading={imageLoading}>
                        <ImageIcon className="w-4 h-4 mr-1" />
                        {imageLoading ? "Generating image..." : "Generate featured image"}
                      </Button>
                      {settings && !settings.image_configured && (
                        <span className="ml-3 text-xs text-fillip-purple-500">
                          Requires an image provider in Settings.
                        </span>
                      )}
                    </div>
                  </div>
                </div>
              ) : (
                <div className="space-y-4">
                  <div className="border border-border rounded-md p-4 bg-fillip-purple-50">
                    <p className="text-xs uppercase tracking-wide text-fillip-purple-500">
                      {draft.category || "Uncategorized"}
                    </p>
                    <h2 className="text-2xl font-semibold text-fillip-purple-900 mt-1">
                      {draft.title || "Untitled"}
                    </h2>
                    <p className="text-sm text-fillip-purple-600 mt-2">{draft.excerpt}</p>
                    {draft.featured_image && (
                      <img
                        src={draft.featured_image}
                        alt={draft.alt_text || draft.title}
                        className="mt-3 max-h-64 rounded-md border border-border object-cover"
                      />
                    )}
                    <p className="text-xs text-fillip-purple-500 mt-3">
                      /{draft.slug || "(slug generated on save)"}
                    </p>
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-sm">
                    <div className="border border-border rounded-md p-3">
                      <p className="text-xs uppercase text-fillip-purple-500">Meta title</p>
                      <p className="font-medium break-words">{draft.meta_title || "—"}</p>
                      <p className="text-xs text-fillip-purple-500">{draft.meta_title.length} chars</p>
                    </div>
                    <div className="border border-border rounded-md p-3 md:col-span-2">
                      <p className="text-xs uppercase text-fillip-purple-500">Meta description</p>
                      <p className="break-words">{draft.meta_description || "—"}</p>
                      <p className="text-xs text-fillip-purple-500">{draft.meta_description.length} chars</p>
                    </div>
                  </div>
                  <div className="border border-border rounded-md p-4">
                    <pre className="whitespace-pre-wrap break-words font-sans text-sm leading-6 text-fillip-purple-900">
                      {draft.body_markdown}
                    </pre>
                  </div>
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>3. Save, publish or schedule</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="flex flex-wrap gap-2">
                <Button variant="outline" onClick={() => saveDraft(true)} loading={saving} disabled={saving}>
                  <Save className="w-4 h-4 mr-1" />
                  Save Draft Changes
                </Button>
                <Button onClick={() => setPublishOpen(true)} disabled={saving || blogStatus === "published"}>
                  <Send className="w-4 h-4 mr-1" />
                  {blogStatus === "published" ? "Already published" : "Publish Now"}
                </Button>
                <Button variant="secondary" onClick={openSchedule} disabled={saving || blogStatus === "published"}>
                  <Clock className="w-4 h-4 mr-1" />
                  Schedule
                </Button>
                <Button variant="ghost" onClick={() => { setTopic(""); setGenerated(null); setDraft(null); setIdempotencyKey(generateIdempotencyKey("gen")) }}>
                  <RefreshCw className="w-4 h-4 mr-1" />
                  Start a new blog
                </Button>
              </div>
              <p className="text-xs text-fillip-purple-500">
                Generating a blog always saves it as a draft. Nothing is published until you explicitly confirm Publish Now, or the scheduled time arrives.
              </p>
            </CardContent>
          </Card>
        </>
      )}

      <ConfirmDialog
        isOpen={publishOpen}
        title="Publish this blog now?"
        message={
          <div className="space-y-2">
            <p>This will make the blog publicly visible in the {settings?.cms_mode === "mock" || simulated ? "mock CMS (simulated — nothing is sent to the website)" : "live CMS"}.</p>
            <p className="text-xs text-fillip-purple-500">
              Your latest edits will be saved first. Required fields: focus keyword, meta title, meta description and excerpt.
            </p>
          </div>
        }
        confirmLabel={publishing ? "Publishing..." : "Publish Now"}
        danger={false}
        loading={publishing}
        onConfirm={handlePublish}
        onClose={() => setPublishOpen(false)}
      />

      <ConfirmDialog
        isOpen={scheduleOpen}
        title="Schedule this blog"
        message="Choose when the blog should be published automatically."
        confirmLabel={scheduling ? "Scheduling..." : "Schedule Blog"}
        danger={false}
        loading={scheduling}
        onConfirm={handleSchedule}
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
          {scheduleAt && (
            <p className="text-xs text-fillip-purple-500">
              Will publish at {formatInTimezone(zonedInputToUtcIso(scheduleAt, scheduleTimezone), scheduleTimezone)} ({scheduleTimezone}).
            </p>
          )}
        </div>
      </ConfirmDialog>
    </div>
  )
}
