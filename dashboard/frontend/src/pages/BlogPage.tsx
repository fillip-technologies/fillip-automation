import React, { useCallback, useEffect, useMemo, useState } from "react"
import { Link } from "react-router-dom"
import {
  Clock,
  Eye,
  Pencil,
  RefreshCw,
  Search,
  Send,
  Sparkles,
  Trash2,
} from "lucide-react"
import {
  Badge,
  Button,
  Card,
  CardContent,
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
  formatDate,
  formatInTimezone,
  generateIdempotencyKey,
  getStatusColor,
  nowPlusInZone,
  zonedInputToUtcIso,
} from "../lib/utils"

const PAGE_SIZE = 10

const STATUS_OPTIONS = [
  { value: "", label: "All statuses" },
  { value: "draft", label: "Draft" },
  { value: "published", label: "Published" },
  { value: "publishing", label: "Publishing" },
  { value: "failed", label: "Failed" },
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

interface EditFields {
  title: string
  slug: string
  excerpt: string
  body_markdown: string
  category: string
  tags: string
  author_name: string
  featured_image: string
  alt_text: string
  meta_title: string
  meta_description: string
  focus_keyword: string
  secondary_keywords: string
}

function blogToFields(blog: any): EditFields {
  return {
    title: blog.title || "",
    slug: blog.slug || "",
    excerpt: blog.excerpt || "",
    body_markdown: blog.body_markdown || "",
    category: blog.category || "",
    tags: (blog.tags || []).join(", "),
    author_name: blog.author_name || "",
    featured_image: blog.featured_image || "",
    alt_text: blog.alt_text || "",
    meta_title: blog.meta_title || "",
    meta_description: blog.meta_description || "",
    focus_keyword: blog.focus_keyword || "",
    secondary_keywords: (blog.secondary_keywords || []).join(", "),
  }
}

export default function BlogPage() {
  const [blogs, setBlogs] = useState<any[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const [searchInput, setSearchInput] = useState("")
  const [search, setSearch] = useState("")
  const [statusFilter, setStatusFilter] = useState("")
  const [categoryFilter, setCategoryFilter] = useState("")
  const [page, setPage] = useState(0)

  const [settings, setSettings] = useState<any>(null)

  // Preview
  const [previewOpen, setPreviewOpen] = useState(false)
  const [previewBlog, setPreviewBlog] = useState<any>(null)
  const [previewLoading, setPreviewLoading] = useState(false)
  const [previewError, setPreviewError] = useState<string | null>(null)

  // Edit
  const [editOpen, setEditOpen] = useState(false)
  const [editId, setEditId] = useState("")
  const [editFields, setEditFields] = useState<EditFields | null>(null)
  const [editLoading, setEditLoading] = useState(false)
  const [editSaving, setEditSaving] = useState(false)
  const [editError, setEditError] = useState<string | null>(null)

  // Publish / unpublish
  const [publishTarget, setPublishTarget] = useState<{ blog: any; published: boolean } | null>(null)
  const [publishing, setPublishing] = useState(false)

  // Schedule
  const [scheduleTarget, setScheduleTarget] = useState<any>(null)
  const [scheduleAt, setScheduleAt] = useState("")
  const [scheduleTimezone, setScheduleTimezone] = useState("UTC")
  const [scheduling, setScheduling] = useState(false)
  const [scheduleError, setScheduleError] = useState<string | null>(null)

  // Delete
  const [deleteTarget, setDeleteTarget] = useState<any>(null)
  const [deleting, setDeleting] = useState(false)

  const timezoneOptions = useMemo(() => {
    const opts: string[] = settings?.timezone?.options || DEFAULT_TIMEZONES
    return opts.map((tz: string) => ({ value: tz, label: tz }))
  }, [settings])

  const categoryOptions = useMemo(() => {
    const list: string[] = settings?.category_list || []
    return [
      { value: "", label: "All categories" },
      ...list.map((item: string) => ({ value: item, label: item })),
    ]
  }, [settings])

  const fetchBlogs = useCallback(async () => {
    try {
      setLoading(true)
      setError(null)
      const data = await api.blogs.list({
        q: search || undefined,
        status: statusFilter || undefined,
        category: categoryFilter || undefined,
        limit: PAGE_SIZE,
        offset: page * PAGE_SIZE,
      })
      setBlogs(data.items || [])
      setTotal(data.total || 0)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [search, statusFilter, categoryFilter, page])

  useEffect(() => {
    fetchBlogs()
  }, [fetchBlogs])

  useEffect(() => {
    api.settings
      .overview()
      .then((data) => {
        setSettings(data)
        setScheduleTimezone(data.scheduler_timezone || data.timezone?.default || "UTC")
      })
      .catch(() => {})
  }, [])

  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(null), 6000)
    return () => clearTimeout(timer)
  }, [notice])

  function submitSearch(event: React.FormEvent) {
    event.preventDefault()
    setPage(0)
    setSearch(searchInput.trim())
  }

  function resetFilters() {
    setSearchInput("")
    setSearch("")
    setStatusFilter("")
    setCategoryFilter("")
    setPage(0)
  }

  async function openPreview(blog: any) {
    try {
      setPreviewOpen(true)
      setPreviewLoading(true)
      setPreviewError(null)
      setPreviewBlog(null)
      const full = await api.blogs.get(blog.id)
      setPreviewBlog(full)
    } catch (err) {
      setPreviewError(errorMessage(err))
    } finally {
      setPreviewLoading(false)
    }
  }

  async function openEdit(blog: any) {
    try {
      setEditOpen(true)
      setEditId(blog.id)
      setEditLoading(true)
      setEditError(null)
      setEditFields(null)
      const full = await api.blogs.get(blog.id)
      setEditFields(blogToFields(full))
    } catch (err) {
      setEditError(errorMessage(err))
    } finally {
      setEditLoading(false)
    }
  }

  function updateEditField(field: keyof EditFields, value: string) {
    setEditFields((current) => (current ? { ...current, [field]: value } : current))
  }

  async function handleSaveEdit() {
    if (!editId || !editFields || editSaving) return
    try {
      setEditSaving(true)
      setEditError(null)
      await api.blogs.update(editId, {
        title: editFields.title,
        slug: editFields.slug,
        excerpt: editFields.excerpt,
        body_markdown: editFields.body_markdown,
        category: editFields.category,
        tags: editFields.tags.split(",").map((item) => item.trim()).filter(Boolean),
        author_name: editFields.author_name,
        featured_image: editFields.featured_image,
        alt_text: editFields.alt_text,
        meta_title: editFields.meta_title,
        meta_description: editFields.meta_description,
        focus_keyword: editFields.focus_keyword,
        secondary_keywords: editFields.secondary_keywords
          .split(",")
          .map((item) => item.trim())
          .filter(Boolean),
      })
      setEditOpen(false)
      setNotice("Blog updated.")
      await fetchBlogs()
    } catch (err) {
      setEditError(errorMessage(err))
    } finally {
      setEditSaving(false)
    }
  }

  async function handlePublishToggle() {
    if (!publishTarget || publishing) return
    try {
      setPublishing(true)
      const result = await api.blogs.publish(publishTarget.blog.id, publishTarget.published)
      setNotice(
        publishTarget.published
          ? `Blog published${result.simulated ? " (simulated, mock CMS)" : ""}.`
          : "Blog unpublished and moved back to draft."
      )
      setPublishTarget(null)
      await fetchBlogs()
    } catch (err) {
      setError(errorMessage(err))
      setPublishTarget(null)
    } finally {
      setPublishing(false)
    }
  }

  function openSchedule(blog: any) {
    setScheduleError(null)
    setScheduleTarget(blog)
    setScheduleAt(nowPlusInZone(60, scheduleTimezone))
  }

  async function handleSchedule() {
    if (!scheduleTarget || scheduling) return
    if (!scheduleAt) {
      setScheduleError("Please choose a date and time.")
      return
    }
    try {
      setScheduling(true)
      setScheduleError(null)
      const scheduled = await api.blogSchedule.create({
        blog_id: scheduleTarget.id,
        scheduled_at: zonedInputToUtcIso(scheduleAt, scheduleTimezone),
        timezone: scheduleTimezone,
        idempotency_key: generateIdempotencyKey("sched"),
      })
      setNotice(
        `Scheduled for ${formatInTimezone(scheduled.scheduled_at, scheduled.timezone)} (${scheduled.timezone}).`
      )
      setScheduleTarget(null)
      await fetchBlogs()
    } catch (err) {
      setScheduleError(errorMessage(err))
    } finally {
      setScheduling(false)
    }
  }

  async function handleDelete() {
    if (!deleteTarget || deleting) return
    try {
      setDeleting(true)
      await api.blogs.delete(deleteTarget.id, true)
      setNotice(`Deleted "${deleteTarget.title || deleteTarget.slug}".`)
      setDeleteTarget(null)
      await fetchBlogs()
    } catch (err) {
      setError(errorMessage(err))
      setDeleteTarget(null)
    } finally {
      setDeleting(false)
    }
  }

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))

  return (
    <div className="space-y-5">
      <PageHeader
        title="Blog Management"
        description="Search, preview, edit, publish, schedule and delete blogs."
        actions={
          <>
            <Button variant="outline" size="sm" onClick={fetchBlogs} loading={loading}>
              <RefreshCw className="w-4 h-4 mr-1" />
              Refresh
            </Button>
            <Link to="/blogs/new">
              <Button size="sm">
                <Sparkles className="w-4 h-4 mr-1" />
                Create Blog
              </Button>
            </Link>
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

      <Card>
        <CardContent className="space-y-3">
          <form onSubmit={submitSearch} className="grid grid-cols-1 md:grid-cols-12 gap-3 items-end">
            <div className="md:col-span-5">
              <Input
                label="Search blogs"
                placeholder="Search by title, slug, category or ID"
                value={searchInput}
                onChange={(event) => setSearchInput(event.target.value)}
              />
            </div>
            <div className="md:col-span-3">
              <Select
                label="Status"
                options={STATUS_OPTIONS}
                value={statusFilter}
                onChange={(event) => {
                  setStatusFilter(event.target.value)
                  setPage(0)
                }}
              />
            </div>
            <div className="md:col-span-2">
              <Select
                label="Category"
                options={categoryOptions}
                value={categoryFilter}
                onChange={(event) => {
                  setCategoryFilter(event.target.value)
                  setPage(0)
                }}
              />
            </div>
            <div className="md:col-span-2 flex gap-2">
              <Button type="submit" className="w-full">
                <Search className="w-4 h-4 mr-1" />
                Search
              </Button>
            </div>
          </form>
          {(search || statusFilter || categoryFilter || searchInput) && (
            <div className="flex items-center justify-between">
              <p className="text-xs text-fillip-purple-500">
                {total} blog{total === 1 ? "" : "s"} found
              </p>
              <Button variant="ghost" size="sm" onClick={resetFilters}>
                Clear filters
              </Button>
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardContent className="p-0">
          {loading && blogs.length === 0 ? (
            <LoadingState label="Loading blogs..." />
          ) : error && blogs.length === 0 ? (
            <div className="p-4">
              <ErrorState message={error} onRetry={fetchBlogs} />
            </div>
          ) : blogs.length === 0 ? (
            <EmptyState
              title="No blogs found"
              description={
                search || statusFilter || categoryFilter
                  ? "Try changing your search or filters."
                  : "Create a blog with AI or import Markdown/TXT files."
              }
              action={
                <Link to="/blogs/new">
                  <Button size="sm">
                    <Sparkles className="w-4 h-4 mr-1" />
                    Create Blog
                  </Button>
                </Link>
              }
            />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <Th>Title</Th>
                  <Th>Status</Th>
                  <Th>Category</Th>
                  <Th>Published</Th>
                  <Th className="text-right">Actions</Th>
                </TableRow>
              </TableHeader>
              <TableBody>
                {blogs.map((blog: any) => (
                  <TableRow key={blog.id}>
                    <Td>
                      <div className="min-w-0">
                        <p className="font-medium text-fillip-purple-900 max-w-xs truncate" title={blog.title}>
                          {blog.title || "Untitled"}
                        </p>
                        <p className="text-xs text-fillip-purple-500 max-w-xs truncate">
                          /{blog.slug || "—"}
                        </p>
                      </div>
                    </Td>
                    <Td>
                      <div className="flex flex-wrap items-center gap-1">
                        <Badge variant={getStatusColor(blog.status)}>{blog.status}</Badge>
                        {blog.simulated && <Badge variant="info">simulated</Badge>}
                      </div>
                    </Td>
                    <Td>{blog.category || "—"}</Td>
                    <Td>{formatDate(blog.published_at)}</Td>
                    <Td>
                      <div className="flex flex-wrap justify-end gap-1.5">
                        <Button variant="ghost" size="sm" onClick={() => openPreview(blog)} title="Preview blog">
                          <Eye className="w-4 h-4" />
                          <span className="sr-only">Preview</span>
                        </Button>
                        <Button variant="outline" size="sm" onClick={() => openEdit(blog)}>
                          <Pencil className="w-3.5 h-3.5 mr-1" />
                          Edit
                        </Button>
                        {blog.status === "published" ? (
                          <Button
                            variant="secondary"
                            size="sm"
                            onClick={() => setPublishTarget({ blog, published: false })}
                          >
                            Unpublish
                          </Button>
                        ) : (
                          <Button
                            variant="primary"
                            size="sm"
                            onClick={() => setPublishTarget({ blog, published: true })}
                            disabled={blog.status === "publishing"}
                          >
                            <Send className="w-3.5 h-3.5 mr-1" />
                            Publish
                          </Button>
                        )}
                        {blog.status !== "published" && (
                          <Button variant="outline" size="sm" onClick={() => openSchedule(blog)}>
                            <Clock className="w-3.5 h-3.5 mr-1" />
                            Schedule
                          </Button>
                        )}
                        <Button variant="danger" size="sm" onClick={() => setDeleteTarget(blog)}>
                          <Trash2 className="w-3.5 h-3.5" />
                          <span className="sr-only">Delete</span>
                        </Button>
                      </div>
                    </Td>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
        {total > PAGE_SIZE && (
          <div className="flex items-center justify-between px-4 py-3 border-t border-border">
            <p className="text-xs text-fillip-purple-500">
              Page {page + 1} of {totalPages} ({total} total)
            </p>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" disabled={page === 0} onClick={() => setPage((p) => Math.max(0, p - 1))}>
                Previous
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={page + 1 >= totalPages}
                onClick={() => setPage((p) => p + 1)}
              >
                Next
              </Button>
            </div>
          </div>
        )}
      </Card>

      {/* Preview modal */}
      <Modal isOpen={previewOpen} onClose={() => setPreviewOpen(false)} title={previewBlog?.title || "Blog preview"} size="xl">
        {previewLoading ? (
          <LoadingState label="Loading blog..." />
        ) : previewError ? (
          <Alert variant="error">{previewError}</Alert>
        ) : previewBlog ? (
          <div className="space-y-4 max-h-[70vh] overflow-y-auto pr-1">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant={getStatusColor(previewBlog.status)}>{previewBlog.status}</Badge>
              {previewBlog.simulated && <Badge variant="info">simulated</Badge>}
              {previewBlog.category && <Badge variant="default">{previewBlog.category}</Badge>}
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
              <p className="text-sm text-fillip-purple-700 italic">{previewBlog.excerpt}</p>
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
                <p className="text-xs uppercase text-fillip-purple-500">Focus keyword</p>
                <p>{previewBlog.focus_keyword || "—"}</p>
              </div>
              <div className="md:col-span-2">
                <p className="text-xs uppercase text-fillip-purple-500">Meta description</p>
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

      {/* Edit modal */}
      <Modal isOpen={editOpen} onClose={() => setEditOpen(false)} title="Edit blog" size="xl">
        {editLoading ? (
          <LoadingState label="Loading blog..." />
        ) : editError && !editFields ? (
          <Alert variant="error">{editError}</Alert>
        ) : editFields ? (
          <div className="space-y-4 max-h-[70vh] overflow-y-auto pr-1">
            {editError && <Alert variant="error">{editError}</Alert>}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <Input label="Title" value={editFields.title} onChange={(e) => updateEditField("title", e.target.value)} />
              <Input label="Slug" value={editFields.slug} onChange={(e) => updateEditField("slug", e.target.value)} />
            </div>
            <Textarea label="Excerpt" value={editFields.excerpt} onChange={(e) => updateEditField("excerpt", e.target.value)} rows={2} />
            <Textarea
              label="Content (Markdown)"
              value={editFields.body_markdown}
              onChange={(e) => updateEditField("body_markdown", e.target.value)}
              className="min-h-[240px] font-mono text-sm"
            />
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              <Input label="Category" value={editFields.category} onChange={(e) => updateEditField("category", e.target.value)} />
              <Input label="Tags (comma separated)" value={editFields.tags} onChange={(e) => updateEditField("tags", e.target.value)} />
              <Input label="Author" value={editFields.author_name} onChange={(e) => updateEditField("author_name", e.target.value)} />
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <Input label="Focus keyword" value={editFields.focus_keyword} onChange={(e) => updateEditField("focus_keyword", e.target.value)} />
              <Input label="Secondary keywords (comma separated)" value={editFields.secondary_keywords} onChange={(e) => updateEditField("secondary_keywords", e.target.value)} />
              <Input label="Meta title" value={editFields.meta_title} onChange={(e) => updateEditField("meta_title", e.target.value)} />
              <Textarea label="Meta description" value={editFields.meta_description} onChange={(e) => updateEditField("meta_description", e.target.value)} rows={2} />
              <Input label="Featured image URL" value={editFields.featured_image} onChange={(e) => updateEditField("featured_image", e.target.value)} />
              <Input label="Image alt text" value={editFields.alt_text} onChange={(e) => updateEditField("alt_text", e.target.value)} />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <Button variant="outline" onClick={() => setEditOpen(false)} disabled={editSaving}>
                Cancel
              </Button>
              <Button onClick={handleSaveEdit} loading={editSaving} disabled={editSaving}>
                Save changes
              </Button>
            </div>
          </div>
        ) : null}
      </Modal>

      {/* Publish / unpublish confirm */}
      <ConfirmDialog
        isOpen={Boolean(publishTarget)}
        title={publishTarget?.published ? "Publish this blog?" : "Unpublish this blog?"}
        message={
          publishTarget?.published
            ? `"${publishTarget?.blog?.title || "Untitled"}" will be published. Required SEO fields (focus keyword, meta title, meta description, excerpt) must be filled in.`
            : `"${publishTarget?.blog?.title || "Untitled"}" will no longer be publicly visible and will return to draft.`
        }
        confirmLabel={publishTarget?.published ? "Publish" : "Unpublish"}
        danger={!publishTarget?.published}
        loading={publishing}
        onConfirm={handlePublishToggle}
        onClose={() => setPublishTarget(null)}
      />

      {/* Schedule modal */}
      <Modal isOpen={Boolean(scheduleTarget)} onClose={() => setScheduleTarget(null)} title="Schedule blog publication" size="sm">
        <div className="space-y-4">
          <p className="text-sm text-fillip-purple-700">
            Schedule "{scheduleTarget?.title || "Untitled"}" to publish automatically.
          </p>
          {scheduleError && <Alert variant="error">{scheduleError}</Alert>}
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
              Publishes at {formatInTimezone(zonedInputToUtcIso(scheduleAt, scheduleTimezone), scheduleTimezone)} ({scheduleTimezone}).
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setScheduleTarget(null)} disabled={scheduling}>
              Cancel
            </Button>
            <Button onClick={handleSchedule} loading={scheduling} disabled={scheduling}>
              Schedule
            </Button>
          </div>
        </div>
      </Modal>

      {/* Delete confirm */}
      <ConfirmDialog
        isOpen={Boolean(deleteTarget)}
        title="Delete this blog permanently?"
        message={
          <div className="space-y-2">
            <p>
              "{deleteTarget?.title || "Untitled"}" will be permanently deleted from the CMS. This cannot be undone.
            </p>
            <p className="text-xs text-fillip-purple-500">
              If a blog schedule exists for this blog, cancel it in the Scheduler.
            </p>
          </div>
        }
        confirmLabel={deleting ? "Deleting..." : "Delete permanently"}
        danger
        loading={deleting}
        onConfirm={handleDelete}
        onClose={() => setDeleteTarget(null)}
      />
    </div>
  )
}
