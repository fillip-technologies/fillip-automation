import React, { useCallback, useEffect, useMemo, useState } from "react"
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Eye,
  FileText,
  History,
  Info,
  Loader2,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  Shield,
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
} from "../components/Feedback"
import { api, errorMessage } from "../lib/api"
import { formatDate, generateIdempotencyKey, getStatusColor } from "../lib/utils"

const STAGE_LABELS: Record<string, string> = {
  queued: "Queued",
  fetching: "Fetching blog from CMS",
  researching: "Researching keywords",
  auditing: "Auditing current content",
  optimizing: "Writing optimized content",
  comparing: "Comparing audits and changes",
  completed: "Completed",
  failed: "Failed",
}

const RECORD_STATUS_OPTIONS = [
  { value: "", label: "All job statuses" },
  { value: "queued", label: "Queued" },
  { value: "running", label: "Running" },
  { value: "completed", label: "Completed" },
  { value: "saved_draft", label: "Saved as draft" },
  { value: "updated", label: "Updated existing" },
  { value: "failed", label: "Failed" },
]

const BLOG_STATUS_OPTIONS = [
  { value: "", label: "All blogs" },
  { value: "published", label: "Published" },
  { value: "draft", label: "Drafts" },
  { value: "unpublished", label: "Any unpublished" },
]

function recordStatusVariant(
  status: string
): "default" | "success" | "warning" | "danger" | "info" {
  switch (status) {
    case "completed":
    case "saved_draft":
    case "updated":
      return "success"
    case "failed":
      return "danger"
    case "queued":
      return "info"
    case "running":
      return "warning"
    default:
      return "default"
  }
}

function recordStatusLabel(status: string): string {
  switch (status) {
    case "saved_draft":
      return "Saved as draft"
    case "updated":
      return "Updated existing"
    case "completed":
      return "Completed"
    case "failed":
      return "Failed"
    case "queued":
      return "Queued"
    case "running":
      return "Running"
    default:
      return status || "Unknown"
  }
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

function FieldDiff({ label, before, after }: { label: string; before: string; after: string }) {
  const long = (before || "").length > 260 || (after || "").length > 260
  return (
    <div className="border border-border rounded-md overflow-hidden">
      <div className="px-3 py-2 bg-fillip-purple-50 flex items-center justify-between gap-2">
        <span className="text-sm font-medium text-fillip-purple-800">{label}</span>
        {before === after ? <Badge>Unchanged</Badge> : <Badge variant="warning">Changed</Badge>}
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-border">
        <div className="p-3">
          <p className="text-xs uppercase tracking-wide text-fillip-purple-500 mb-1">Original</p>
          <div
            className={`text-sm text-fillip-purple-700 whitespace-pre-wrap break-words ${
              long ? "max-h-56 overflow-y-auto" : ""
            }`}
          >
            {before || <span className="italic text-fillip-purple-400">Empty</span>}
          </div>
        </div>
        <div className="p-3 bg-fillip-purple-50/30">
          <p className="text-xs uppercase tracking-wide text-fillip-purple-500 mb-1">Optimized</p>
          <div
            className={`text-sm text-fillip-purple-900 whitespace-pre-wrap break-words ${
              long ? "max-h-56 overflow-y-auto" : ""
            }`}
          >
            {after || <span className="italic text-fillip-purple-400">Empty</span>}
          </div>
        </div>
      </div>
    </div>
  )
}

function AuditSummary({ audit }: { audit: any }) {
  if (!audit) return null
  const checks = Object.entries(audit.checks || {})
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <div className="rounded-lg border border-fillip-purple-200 bg-fillip-purple-50 px-4 py-2">
          <p className="text-xs uppercase tracking-wide text-fillip-purple-500">
            Checklist score
          </p>
          <p className="text-2xl font-semibold text-fillip-purple-900">{audit.score}/100</p>
        </div>
        <div className="text-xs text-fillip-purple-600 max-w-xl">
          This is a deterministic content-checklist score (metadata, keyword placement,
          headings and length). It does not crawl the web or measure/guarantee Google rankings.
        </div>
      </div>
      {checks.length > 0 && (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
          {checks.map(([key, passed]) => (
            <div
              key={key}
              className="flex items-center gap-2 text-xs px-2 py-1.5 rounded border border-border"
            >
              {passed ? (
                <CheckCircle2 className="w-3.5 h-3.5 text-green-600 flex-shrink-0" />
              ) : (
                <XCircle className="w-3.5 h-3.5 text-red-500 flex-shrink-0" />
              )}
              <span className="text-fillip-purple-700 break-words">
                {key.replace(/_/g, " ")}
              </span>
            </div>
          ))}
        </div>
      )}
      {(audit.issues || []).length > 0 && (
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-fillip-purple-500 mb-1">
            Issues found
          </p>
          <ul className="list-disc pl-4 space-y-0.5 text-sm text-red-700">
            {(audit.issues || []).map((issue: string, index: number) => (
              <li key={index}>{issue}</li>
            ))}
          </ul>
        </div>
      )}
      {(audit.suggestions || []).length > 0 && (
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-fillip-purple-500 mb-1">
            Suggestions
          </p>
          <ul className="list-disc pl-4 space-y-0.5 text-sm text-fillip-purple-700">
            {(audit.suggestions || []).map((item: string, index: number) => (
              <li key={index}>{item}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

export default function SEOOptimizerPage() {
  const [blogs, setBlogs] = useState<any[]>([])
  const [blogsTotal, setBlogsTotal] = useState(0)
  const [blogsLoading, setBlogsLoading] = useState(true)
  const [statusFilter, setStatusFilter] = useState("")
  const [search, setSearch] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [pollNotice, setPollNotice] = useState("")
  const [selectedIds, setSelectedIds] = useState<Record<string, boolean>>({})
  const [bulkKeyword, setBulkKeyword] = useState("")
  const [bulkBusy, setBulkBusy] = useState<"" | "audit" | "optimize">("")
  const [bulkAuditItems, setBulkAuditItems] = useState<any[]>([])

  const [detail, setDetail] = useState<any>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [auditingId, setAuditingId] = useState("")

  const [optimizeTarget, setOptimizeTarget] = useState<any>(null)
  const [optimizeKeyword, setOptimizeKeyword] = useState("")
  const [optimizing, setOptimizing] = useState(false)

  const [records, setRecords] = useState<any[]>([])
  const [recordsLoading, setRecordsLoading] = useState(false)
  const [recordStatusFilter, setRecordStatusFilter] = useState("")
  const [activeRecord, setActiveRecord] = useState<any>(null)
  const [recordLoading, setRecordLoading] = useState(false)
  const [retryingId, setRetryingId] = useState("")
  const [retryingAll, setRetryingAll] = useState(false)
  const [showAllChanges, setShowAllChanges] = useState(false)

  const [saveTarget, setSaveTarget] = useState<"update_existing" | null>(null)
  const [updateAck, setUpdateAck] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveResult, setSaveResult] = useState<any>(null)

  const selectedBlogIds = useMemo(
    () => Object.keys(selectedIds).filter((id) => selectedIds[id]),
    [selectedIds]
  )

  const loadBlogs = useCallback(async () => {
    try {
      setBlogsLoading(true)
      setError(null)
      const res = await api.seoOptimizer.listBlogs({
        status: statusFilter || undefined,
        q: search.trim() || undefined,
        limit: 50,
      })
      setBlogs(res.items || [])
      setBlogsTotal(res.total || 0)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBlogsLoading(false)
    }
  }, [search, statusFilter])

  const loadRecords = useCallback(async () => {
    try {
      setRecordsLoading(true)
      const res = await api.seoOptimizer.listRecords({
        status: recordStatusFilter || undefined,
        limit: 150,
      })
      setRecords(res.items || [])
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setRecordsLoading(false)
    }
  }, [recordStatusFilter])

  useEffect(() => {
    const timer = setTimeout(() => {
      loadBlogs()
    }, 250)
    return () => clearTimeout(timer)
  }, [loadBlogs])

  useEffect(() => {
    loadRecords()
  }, [loadRecords])

  const openDetail = useCallback(
    async (blogId: string) => {
      try {
        setDetailLoading(true)
        setError(null)
        setSaveResult(null)
        const res = await api.seoOptimizer.getBlog(blogId)
        setDetail(res)
        if (res.latest_record?.id) {
          await showRecord(res.latest_record.id)
        } else {
          setActiveRecord(null)
        }
      } catch (err) {
        setError(errorMessage(err))
      } finally {
        setDetailLoading(false)
      }
    },
    // showRecord is defined below with stable behavior; include via function indirection
    []
  )

  const fetchRecord = useCallback(async (recordId: string) => {
    const view = await api.seoOptimizer.getRecord(recordId)
    setActiveRecord(view)
    return view
  }, [])

  async function showRecord(recordId: string) {
    try {
      setRecordLoading(true)
      setError(null)
      setSaveResult(null)
      await fetchRecord(recordId)
      const res = await api.seoOptimizer.getRecord(recordId)
      if (res.record?.blog_id && detail?.blog?.id !== res.record.blog_id) {
        const blogDetail = await api.seoOptimizer.getBlog(res.record.blog_id)
        setDetail(blogDetail)
      }
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setRecordLoading(false)
    }
  }

  async function waitForRecord(recordId: string, blogId?: string) {
    for (let attempt = 0; attempt < 240; attempt += 1) {
      try {
        const view = await api.seoOptimizer.getRecord(recordId)
        setActiveRecord(view)
        const record = view.record
        if (!record || (record.status !== "queued" && record.status !== "running")) {
          setPollNotice("")
          if (record?.blog_id) {
            const blogDetail = await api.seoOptimizer.getBlog(record.blog_id)
            setDetail(blogDetail)
          }
          await Promise.all([loadBlogs(), loadRecords()])
          return view
        }
        setPollNotice(
          `${record.blog_title || "Optimization"}: ${
            STAGE_LABELS[record.stage] || record.stage || "Working"
          } (${record.progress ?? 0}%)`
        )
      } catch (err) {
        setPollNotice(`Could not refresh progress: ${errorMessage(err)}`)
      }
      await sleep(1500)
    }
    setPollNotice("Optimization is still running in the background. Refresh the record list shortly.")
    return null
  }

  async function handleOptimizeStart() {
    if (!optimizeTarget || optimizing) return
    const target = optimizeTarget
    try {
      setOptimizing(true)
      setError(null)
      setNotice(null)
      setSaveResult(null)
      setActiveRecord(null)
      const record = await api.seoOptimizer.optimizeBlog(target.id, {
        background: true,
        focus_keyword: optimizeKeyword.trim(),
        idempotency_key: generateIdempotencyKey("seo-opt"),
      })
      setOptimizeTarget(null)
      setOptimizeKeyword("")
      setNotice(`Optimization started for "${target.title}".`)
      setActiveRecord({ record, comparison: null, disclaimer: "" })
      await waitForRecord(record.id, target.id)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setOptimizing(false)
      setPollNotice("")
    }
  }

  async function handleAudit(blogId: string) {
    try {
      setAuditingId(blogId)
      setError(null)
      setNotice(null)
      const res = await api.seoOptimizer.auditBlog(blogId)
      setDetail((current: any) =>
        current && current.blog?.id === blogId
          ? { ...current, audit: res.audit, audit_basis: res.audit_basis, disclaimer: res.disclaimer }
          : current
      )
      setNotice(`Audit completed for "${detail?.blog?.title || "blog"}".`)
      await openDetail(blogId)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setAuditingId("")
    }
  }

  async function handleBulkAudit() {
    const ids = selectedBlogIds
    if (ids.length === 0 || bulkBusy) return
    try {
      setBulkBusy("audit")
      setError(null)
      setNotice(null)
      const res = await api.seoOptimizer.bulkAudit(ids)
      const items = res.items || []
      setBulkAuditItems(items)
      const ok = items.filter((item: any) => item.audit).length
      setNotice(`Audited ${ok} of ${items.length} selected blog(s).`)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBulkBusy("")
    }
  }

  async function handleBulkOptimize() {
    const ids = selectedBlogIds
    if (ids.length === 0 || bulkBusy) return
    try {
      setBulkBusy("optimize")
      setError(null)
      setNotice(null)
      const res = await api.seoOptimizer.bulkOptimize({
        blog_ids: ids,
        focus_keyword: bulkKeyword.trim(),
        idempotency_key: generateIdempotencyKey("seo-bulk"),
      })
      setNotice(res.message || `Optimization queued for ${ids.length} blog(s).`)
      const recordIds: string[] = (res.records || []).map((item: any) => item.id)
      const pending = (res.records || []).filter((item: any) =>
        ["queued", "running"].includes(item.status)
      )
      if (pending.length > 0) {
        for (let attempt = 0; attempt < 240; attempt += 1) {
          await sleep(2000)
          const listing = await api.seoOptimizer.listRecords({ limit: 500 })
          const items: any[] = listing.items || []
          setRecords(items)
          const still = items.filter(
            (item: any) =>
              recordIds.includes(item.id) && ["queued", "running"].includes(item.status)
          )
          if (still.length === 0) break
          const sample = still[0]
          setPollNotice(
            `${still.length} job(s) in progress — ${sample.blog_title || "blog"}: ${
              STAGE_LABELS[sample.stage] || sample.stage || "Working"
            } (${sample.progress ?? 0}%)`
          )
          if (attempt === 239) {
            setPollNotice("Some jobs are still running in the background. Refresh shortly.")
          }
        }
        setPollNotice("")
      }
      setSelectedIds({})
      setBulkKeyword("")
      await Promise.all([loadBlogs(), loadRecords()])
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBulkBusy("")
    }
  }

  async function handleRetryRecord(recordId: string) {
    try {
      setRetryingId(recordId)
      setError(null)
      setNotice(null)
      const record = await api.seoOptimizer.retryRecord(recordId)
      setNotice(`Retry queued for "${record.blog_title || "blog"}".`)
      await waitForRecord(recordId, record.blog_id)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setRetryingId("")
      setPollNotice("")
    }
  }

  async function handleRetryFailed() {
    if (retryingAll) return
    try {
      setRetryingAll(true)
      setError(null)
      setNotice(null)
      const retried = await api.seoOptimizer.retryFailed()
      setNotice(`Queued ${Array.isArray(retried) ? retried.length : 0} failed optimization(s) for retry.`)
      await loadRecords()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setRetryingAll(false)
    }
  }

  async function performSave(target: "new_draft" | "update_existing", confirm: boolean) {
    const view = activeRecord
    if (!view?.record?.id || saving) return
    try {
      setSaving(true)
      setError(null)
      setNotice(null)
      const res = await api.seoOptimizer.saveRecord(view.record.id, {
        target,
        confirm,
        idempotency_key: generateIdempotencyKey(`seo-save-${target}`),
      })
      setSaveResult(res)
      setActiveRecord({
        record: res.record,
        comparison: res.comparison,
        disclaimer: res.disclaimer,
      })
      setNotice(res.message || (target === "new_draft" ? "Draft saved." : "Blog updated."))
      setSaveTarget(null)
      setUpdateAck(false)
      await Promise.all([loadBlogs(), loadRecords()])
      if (res.record?.blog_id) {
        const blogDetail = await api.seoOptimizer.getBlog(res.record.blog_id)
        setDetail(blogDetail)
      }
    } catch (err) {
      setError(errorMessage(err))
      setSaveTarget(null)
      setUpdateAck(false)
    } finally {
      setSaving(false)
    }
  }

  function requestSave(target: "new_draft" | "update_existing") {
    if (!activeRecord?.record) return
    if (target === "new_draft") {
      performSave("new_draft", false)
    } else {
      setUpdateAck(false)
      setSaveTarget("update_existing")
    }
  }

  function toggleSelected(blogId: string) {
    setSelectedIds((current) => ({ ...current, [blogId]: !current[blogId] }))
  }

  function toggleSelectAll() {
    if (selectedBlogIds.length === blogs.length) {
      setSelectedIds({})
      return
    }
    const next: Record<string, boolean> = {}
    for (const blog of blogs) next[blog.id] = true
    setSelectedIds(next)
  }

  const record = activeRecord?.record
  const comparison = activeRecord?.comparison
  const failedRecordsCount = records.filter((item) => item.status === "failed").length
  const changes: any[] = comparison?.changes || []
  const visibleChanges = showAllChanges ? changes : changes.filter((item) => item.changed)
  const blogStatusOptions = BLOG_STATUS_OPTIONS

  return (
    <div className="space-y-5">
      <PageHeader
        title="AI SEO Optimizer"
        description="Audit and improve existing published or draft CMS blogs. Changes never publish, and existing URLs are preserved unless you explicitly change them."
        actions={
          <>
            {failedRecordsCount > 0 && (
              <Button variant="outline" size="sm" onClick={handleRetryFailed} loading={retryingAll}>
                <RotateCcw className="w-4 h-4 mr-1" />
                Retry failed ({failedRecordsCount})
              </Button>
            )}
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                loadBlogs()
                loadRecords()
              }}
              loading={blogsLoading || recordsLoading}
            >
              <RefreshCw className="w-4 h-4 mr-1" />
              Refresh
            </Button>
          </>
        }
      />

      <Alert variant="info" title="SEO suggestions are not ranking guarantees">
        Audit scores are deterministic checklist indicators for metadata, structure and
        completeness. They do not predict, measure or guarantee Google rankings or traffic.
        Review facts, links and claims before publishing.
      </Alert>

      {error && (
        <Alert variant="error" onDismiss={() => setError(null)}>
          {error}
        </Alert>
      )}
      {notice && (
        <Alert variant="success" onDismiss={() => setNotice(null)}>
          {notice}
        </Alert>
      )}
      {pollNotice && (
        <Alert variant="info" title="Optimization progress">
          <div className="flex items-center gap-2">
            <Loader2 className="w-4 h-4 animate-spin flex-shrink-0" />
            <span>{pollNotice}</span>
          </div>
        </Alert>
      )}

      <Card>
        <CardHeader>
          <div className="flex flex-col md:flex-row md:items-end md:justify-between gap-3">
            <div>
              <CardTitle className="flex items-center gap-2">
                <FileText className="w-5 h-5 text-fillip-purple-600" />
                Existing CMS blogs
              </CardTitle>
              <CardDescription>
                {blogsTotal} blog(s) found. Select one or more blogs to audit or optimize.
              </CardDescription>
            </div>
            <div className="flex flex-col sm:flex-row gap-2 w-full md:w-auto">
              <div className="relative w-full sm:w-64">
                <Search className="w-4 h-4 text-fillip-purple-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <Input
                  aria-label="Search blogs"
                  placeholder="Search title, slug, keyword..."
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  className="pl-9"
                />
              </div>
              <Select
                aria-label="Filter by blog status"
                options={blogStatusOptions}
                value={statusFilter}
                onChange={(event) => setStatusFilter(event.target.value)}
                className="w-full sm:w-44"
              />
            </div>
          </div>
        </CardHeader>
        <CardContent className="space-y-3">
          {blogsLoading && blogs.length === 0 ? (
            <LoadingState label="Loading CMS blogs..." />
          ) : blogs.length === 0 ? (
            <EmptyState
              title="No blogs found"
              description="Create or publish blogs in Blog Management first, then return here to optimize them."
            />
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <Th className="w-10">
                      <input
                        type="checkbox"
                        aria-label="Select all blogs"
                        checked={blogs.length > 0 && selectedBlogIds.length === blogs.length}
                        onChange={toggleSelectAll}
                      />
                    </Th>
                    <Th>Title</Th>
                    <Th>Status</Th>
                    <Th>Focus keyword</Th>
                    <Th>Latest optimization</Th>
                    <Th>Actions</Th>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {blogs.map((blog: any) => {
                    const latest = blog.latest_record
                    const selected = Boolean(selectedIds[blog.id])
                    return (
                      <TableRow
                        key={blog.id}
                        className={selected ? "bg-fillip-purple-50/60" : ""}
                      >
                        <Td>
                          <input
                            type="checkbox"
                            aria-label={`Select ${blog.title}`}
                            checked={selected}
                            onChange={() => toggleSelected(blog.id)}
                          />
                        </Td>
                        <Td>
                          <button
                            type="button"
                            className="text-left"
                            onClick={() => openDetail(blog.id)}
                          >
                            <p className="text-sm font-medium text-fillip-purple-900 hover:underline">
                              {blog.title}
                            </p>
                            <p className="text-xs text-fillip-purple-500 break-all">
                              {blog.url || blog.slug || blog.id}
                            </p>
                          </button>
                        </Td>
                        <Td>
                          <Badge variant={getStatusColor(blog.status)}>{blog.status}</Badge>
                        </Td>
                        <Td className="text-sm text-fillip-purple-700">
                          {blog.focus_keyword || (
                            <span className="text-fillip-purple-400 italic">Not set</span>
                          )}
                        </Td>
                        <Td>
                          {latest ? (
                            <button
                              type="button"
                              className="flex items-center gap-2"
                              onClick={() => showRecord(latest.id)}
                            >
                              <Badge variant={recordStatusVariant(latest.status)}>
                                {recordStatusLabel(latest.status)}
                              </Badge>
                              {["queued", "running"].includes(latest.status) && (
                                <span className="text-xs text-fillip-purple-500">
                                  {latest.progress ?? 0}%
                                </span>
                              )}
                            </button>
                          ) : (
                            <span className="text-xs text-fillip-purple-400">Never optimized</span>
                          )}
                        </Td>
                        <Td>
                          <div className="flex flex-wrap gap-1.5">
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => openDetail(blog.id)}
                            >
                              <Eye className="w-3.5 h-3.5 mr-1" />
                              View
                            </Button>
                            <Button
                              variant="outline"
                              size="sm"
                              loading={auditingId === blog.id}
                              onClick={() => handleAudit(blog.id)}
                            >
                              Audit
                            </Button>
                            <Button
                              variant="primary"
                              size="sm"
                              onClick={() => {
                                setOptimizeKeyword("")
                                setOptimizeTarget(blog)
                              }}
                            >
                              <Sparkles className="w-3.5 h-3.5 mr-1" />
                              Optimize
                            </Button>
                          </div>
                        </Td>
                      </TableRow>
                    )
                  })}
                </TableBody>
              </Table>
            </div>
          )}

          {selectedBlogIds.length > 0 && (
            <div className="rounded-md border border-border bg-fillip-purple-50/60 p-3 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-sm font-medium text-fillip-purple-800">
                  {selectedBlogIds.length} blog(s) selected
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    loading={bulkBusy === "audit"}
                    disabled={bulkBusy !== ""}
                    onClick={handleBulkAudit}
                  >
                    <Shield className="w-3.5 h-3.5 mr-1" />
                    Bulk audit
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={bulkBusy !== ""}
                    onClick={() => setSelectedIds({})}
                  >
                    Clear selection
                  </Button>
                </div>
              </div>
              <div className="flex flex-col sm:flex-row gap-2 sm:items-end">
                <div className="flex-1">
                  <Input
                    label="Optional focus keyword for bulk optimization"
                    placeholder="Leave blank to research a keyword for each post"
                    value={bulkKeyword}
                    onChange={(event) => setBulkKeyword(event.target.value)}
                    maxLength={200}
                  />
                </div>
                <Button
                  variant="primary"
                  size="sm"
                  loading={bulkBusy === "optimize"}
                  disabled={bulkBusy !== ""}
                  onClick={handleBulkOptimize}
                >
                  <Sparkles className="w-4 h-4 mr-1" />
                  Queue bulk optimization
                </Button>
              </div>
              <p className="text-xs text-fillip-purple-500">
                Bulk optimization never publishes and never changes existing slugs/URLs. Results
                are saved to history for review first.
              </p>
            </div>
          )}

          {bulkAuditItems.length > 0 && (
            <div className="border border-border rounded-md p-3 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <p className="text-sm font-semibold text-fillip-purple-800">Bulk audit results</p>
                <Button variant="ghost" size="sm" onClick={() => setBulkAuditItems([])}>
                  Hide
                </Button>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
                {bulkAuditItems.map((item: any) => (
                  <button
                    key={item.blog_id}
                    type="button"
                    onClick={() => openDetail(item.blog_id)}
                    className="text-left border border-border rounded-md px-3 py-2 hover:bg-fillip-purple-50"
                  >
                    <p className="text-sm font-medium text-fillip-purple-800 truncate">
                      {item.title || item.blog_id}
                    </p>
                    {item.audit ? (
                      <div className="flex items-center gap-2 mt-1">
                        <Badge variant={item.audit.score >= 70 ? "success" : "warning"}>
                          Checklist score {item.audit.score}/100
                        </Badge>
                        <span className="text-xs text-fillip-purple-500">
                          {item.audit.issues?.length || 0} issue(s)
                        </span>
                      </div>
                    ) : (
                      <p className="text-xs text-red-600 mt-1">{item.error || "Audit failed."}</p>
                    )}
                  </button>
                ))}
              </div>
            </div>
          )}
        </CardContent>
      </Card>

      {detailLoading && (
        <Card>
          <CardContent>
            <LoadingState label="Loading blog audit..." />
          </CardContent>
        </Card>
      )}

      {detail && !detailLoading && (
        <Card>
          <CardHeader className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-2">
            <div>
              <CardTitle className="flex items-center gap-2">
                <Shield className="w-5 h-5 text-fillip-purple-600" />
                {detail.blog?.title}
              </CardTitle>
              <CardDescription>
                <Badge variant={getStatusColor(detail.blog?.status || "draft")}>
                  {detail.blog?.status}
                </Badge>{" "}
                <span className="break-all">{detail.blog?.url || detail.blog?.slug}</span>
              </CardDescription>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button
                variant="outline"
                size="sm"
                loading={auditingId === detail.blog?.id}
                onClick={() => handleAudit(detail.blog.id)}
              >
                <RefreshCw className="w-3.5 h-3.5 mr-1" />
                Re-run audit
              </Button>
              <Button
                variant="primary"
                size="sm"
                onClick={() => {
                  setOptimizeKeyword("")
                  setOptimizeTarget(detail.blog)
                }}
              >
                <Sparkles className="w-3.5 h-3.5 mr-1" />
                Optimize this blog
              </Button>
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            <AuditSummary audit={detail.audit} />
            {detail.audit_basis?.description && (
              <p className="text-xs text-fillip-purple-500 border-t border-border pt-3">
                <span className="font-medium">Audit basis:</span> {detail.audit_basis.description}
              </p>
            )}
            {detail.blog?.focus_keyword && (
              <p className="text-xs text-fillip-purple-600">
                Current focus keyword:{" "}
                <span className="font-medium">{detail.blog.focus_keyword}</span>
              </p>
            )}
            {detail.history?.length > 0 && (
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-fillip-purple-500 mb-1">
                  Optimization history for this blog
                </p>
                <div className="flex flex-wrap gap-2">
                  {detail.history.map((item: any) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => showRecord(item.id)}
                      className="flex items-center gap-2 border border-border rounded-md px-2 py-1 hover:bg-fillip-purple-50"
                    >
                      <Badge variant={recordStatusVariant(item.status)}>
                        {recordStatusLabel(item.status)}
                      </Badge>
                      <span className="text-xs text-fillip-purple-500">
                        {formatDate(item.created_at)}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {recordLoading && (
        <Card>
          <CardContent>
            <LoadingState label="Loading optimization result..." />
          </CardContent>
        </Card>
      )}

      {activeRecord && !recordLoading && record && (
        <Card>
          <CardHeader className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-3">
            <div>
              <CardTitle className="flex items-center gap-2">
                <Sparkles className="w-5 h-5 text-fillip-purple-600" />
                Optimization result: {record.blog_title || detail?.blog?.title || record.blog_id}
              </CardTitle>
              <CardDescription className="flex flex-wrap items-center gap-2 mt-1">
                <Badge variant={recordStatusVariant(record.status)}>
                  {recordStatusLabel(record.status)}
                </Badge>
                {["queued", "running"].includes(record.status) && (
                  <span className="text-xs text-fillip-purple-600">
                    {STAGE_LABELS[record.stage] || record.stage} ({record.progress ?? 0}%)
                  </span>
                )}
                {record.saved_blog_url && (
                  <span className="text-xs text-fillip-purple-600 break-all">
                    Saved result: {record.saved_blog_url}
                  </span>
                )}
              </CardDescription>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button
                variant="outline"
                size="sm"
                onClick={() => showRecord(record.id)}
              >
                <RefreshCw className="w-3.5 h-3.5 mr-1" />
                Refresh
              </Button>
              {record.status === "failed" && (
                <Button
                  variant="outline"
                  size="sm"
                  loading={retryingId === record.id}
                  onClick={() => handleRetryRecord(record.id)}
                >
                  <RotateCcw className="w-3.5 h-3.5 mr-1" />
                  Retry
                </Button>
              )}
              {record.status === "completed" && (
                <>
                  <Button
                    variant="outline"
                    size="sm"
                    loading={saving}
                    onClick={() => requestSave("new_draft")}
                  >
                    <Save className="w-3.5 h-3.5 mr-1" />
                    Save as new draft
                  </Button>
                  <Button
                    variant="primary"
                    size="sm"
                    disabled={saving}
                    onClick={() => requestSave("update_existing")}
                  >
                    <CheckCircle2 className="w-3.5 h-3.5 mr-1" />
                    Update existing post
                  </Button>
                </>
              )}
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            {["queued", "running"].includes(record.status) && (
              <div className="space-y-1">
                <div className="h-2 rounded-full bg-fillip-purple-100 overflow-hidden">
                  <div
                    className="h-full bg-fillip-purple-600 transition-all"
                    style={{ width: `${Math.max(2, Math.min(100, record.progress ?? 0))}%` }}
                  />
                </div>
                <p className="text-xs text-fillip-purple-500">
                  {STAGE_LABELS[record.stage] || record.stage} — the optimizer runs in the
                  background. This panel refreshes automatically.
                </p>
              </div>
            )}

            {record.status === "failed" && (
              <Alert variant="error" title="Optimization failed">
                {record.error || "The AI provider did not return a usable response."}
              </Alert>
            )}

            {record.status === "queued" && record.error === "" && (
              <Alert variant="info">
                This optimization is queued for "{record.blog_title}". Use Refresh shortly or
                wait for the progress panel to update.
              </Alert>
            )}

            {activeRecord.disclaimer && (
              <p className="text-xs text-fillip-purple-500">{activeRecord.disclaimer}</p>
            )}

            {comparison && (
              <>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <div className="border border-border rounded-md p-3">
                    <p className="text-xs uppercase tracking-wide text-fillip-purple-500">
                      Checklist score before
                    </p>
                    <p className="text-2xl font-semibold text-fillip-purple-900">
                      {comparison.audit_before?.score ?? "—"}/100
                    </p>
                  </div>
                  <div className="border border-border rounded-md p-3">
                    <p className="text-xs uppercase tracking-wide text-fillip-purple-500">
                      Checklist score after
                    </p>
                    <p className="text-2xl font-semibold text-fillip-purple-900">
                      {comparison.audit_after?.score ?? "—"}/100
                    </p>
                  </div>
                  <div className="border border-border rounded-md p-3">
                    <p className="text-xs uppercase tracking-wide text-fillip-purple-500">
                      Difference
                    </p>
                    <p className="text-2xl font-semibold text-fillip-purple-900">
                      {typeof comparison.score_delta === "number"
                        ? `${comparison.score_delta > 0 ? "+" : ""}${comparison.score_delta}`
                        : "—"}
                    </p>
                    <p className="text-xs text-fillip-purple-500 mt-1">
                      Deterministic checklist only — not a Google ranking prediction.
                    </p>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant={comparison.slug_preserved ? "success" : "danger"}>
                    {comparison.slug_preserved
                      ? `Slug preserved: ${comparison.slug_before}`
                      : `Slug changed: ${comparison.slug_before} → ${comparison.slug_after}`}
                  </Badge>
                  {!comparison.url_changed && <Badge variant="success">URL unchanged</Badge>}
                  {comparison.original_preserved && (
                    <Badge variant="success">Original snapshot kept in history</Badge>
                  )}
                  <Badge variant="info">No ranking improvement claimed</Badge>
                  {record.optimized?.slug_suggestion && (
                    <Badge variant="warning">
                      Advisory slug suggestion (not applied): {record.optimized.slug_suggestion}
                    </Badge>
                  )}
                </div>

                <div className="space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-sm font-semibold text-fillip-purple-800">
                      Original vs optimized
                    </p>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setShowAllChanges((value) => !value)}
                    >
                      {showAllChanges ? (
                        <ChevronUp className="w-4 h-4 mr-1" />
                      ) : (
                        <ChevronDown className="w-4 h-4 mr-1" />
                      )}
                      {showAllChanges
                        ? "Show changed fields only"
                        : `Show all fields (${changes.length})`}
                    </Button>
                  </div>
                  {visibleChanges.length === 0 ? (
                    <p className="text-sm text-fillip-purple-500">
                      No field differences were recorded.
                    </p>
                  ) : (
                    <div className="space-y-2">
                      {visibleChanges.map((change: any) => (
                        <FieldDiff
                          key={change.field}
                          label={change.label}
                          before={change.before || ""}
                          after={change.after || ""}
                        />
                      ))}
                    </div>
                  )}
                </div>

                {record.optimized && (
                  <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                    <div className="border border-border rounded-md p-3 space-y-2">
                      <p className="text-sm font-semibold text-fillip-purple-800">
                        Optimizer notes
                      </p>
                      {(record.optimized.change_summary || []).length > 0 && (
                        <div>
                          <p className="text-xs uppercase text-fillip-purple-500">
                            Change summary
                          </p>
                          <ul className="list-disc pl-4 text-sm text-fillip-purple-700">
                            {record.optimized.change_summary.map((item: string, index: number) => (
                              <li key={index}>{item}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {(record.optimized.content_gaps || []).length > 0 && (
                        <div>
                          <p className="text-xs uppercase text-fillip-purple-500">Content gaps</p>
                          <ul className="list-disc pl-4 text-sm text-fillip-purple-700">
                            {record.optimized.content_gaps.map((item: string, index: number) => (
                              <li key={index}>{item}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {(record.optimized.outdated_sections || []).length > 0 && (
                        <div>
                          <p className="text-xs uppercase text-fillip-purple-500">
                            Verify outdated info
                          </p>
                          <ul className="list-disc pl-4 text-sm text-yellow-800">
                            {record.optimized.outdated_sections.map(
                              (item: string, index: number) => (
                                <li key={index}>{item}</li>
                              )
                            )}
                          </ul>
                        </div>
                      )}
                      {(record.optimized.notes || []).length > 0 && (
                        <div>
                          <p className="text-xs uppercase text-fillip-purple-500">Warnings</p>
                          <ul className="list-disc pl-4 text-sm text-yellow-800">
                            {record.optimized.notes.map((item: string, index: number) => (
                              <li key={index}>{item}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </div>
                    <div className="border border-border rounded-md p-3 space-y-2">
                      <p className="text-sm font-semibold text-fillip-purple-800">
                        Suggested links & FAQs
                      </p>
                      {(record.optimized.internal_link_suggestions || []).length === 0 ? (
                        <p className="text-sm text-fillip-purple-500">
                          No verified internal link suggestions were proposed.
                        </p>
                      ) : (
                        <ul className="space-y-1.5">
                          {record.optimized.internal_link_suggestions.map((link: any) => (
                            <li key={link.target_blog_id} className="text-sm text-fillip-purple-700">
                              <span className="font-medium">{link.anchor_text}</span> →{" "}
                              <span className="break-all">{link.target_title}</span>{" "}
                              <Badge variant="success">Verified CMS post</Badge>
                              <p className="text-xs text-fillip-purple-500">{link.reason}</p>
                            </li>
                          ))}
                        </ul>
                      )}
                      {(record.optimized.faq || []).length > 0 && (
                        <details className="text-sm">
                          <summary className="cursor-pointer font-medium text-fillip-purple-800">
                            FAQ items ({record.optimized.faq.length})
                          </summary>
                          <div className="mt-1 space-y-2">
                            {record.optimized.faq.map((item: any, index: number) => (
                              <div key={index}>
                                <p className="font-medium text-fillip-purple-800">
                                  {item.question}
                                </p>
                                <p className="text-fillip-purple-600">{item.answer}</p>
                              </div>
                            ))}
                          </div>
                        </details>
                      )}
                    </div>
                  </div>
                )}
              </>
            )}

            {saveResult && (
              <Alert variant="success" title="Save result">
                {saveResult.message}
                {saveResult.blog?.id && (
                  <span className="block text-xs mt-1 break-all">
                    Blog ID: {saveResult.blog.id}
                    {saveResult.blog.url ? ` — ${saveResult.blog.url}` : ""}
                  </span>
                )}
              </Alert>
            )}
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-3">
          <div>
            <CardTitle className="flex items-center gap-2">
              <History className="w-5 h-5 text-fillip-purple-600" />
              Optimization history
            </CardTitle>
            <CardDescription>
              Persisted jobs and results. History is kept even if a blog is later edited or
              saved.
            </CardDescription>
          </div>
          <Select
            aria-label="Filter optimization history by status"
            options={RECORD_STATUS_OPTIONS}
            value={recordStatusFilter}
            onChange={(event) => setRecordStatusFilter(event.target.value)}
            className="w-full sm:w-52"
          />
        </CardHeader>
        <CardContent>
          {recordsLoading && records.length === 0 ? (
            <LoadingState label="Loading optimization history..." />
          ) : records.length === 0 ? (
            <EmptyState
              title="No optimization history yet"
              description="Run an optimization on any existing blog above to see original-vs-optimized comparisons here."
            />
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <Th>Blog</Th>
                    <Th>Status</Th>
                    <Th>Progress</Th>
                    <Th>Created</Th>
                    <Th>Actions</Th>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {records.map((item: any) => (
                    <TableRow key={item.id}>
                      <Td>
                        <button
                          type="button"
                          className="text-left"
                          onClick={() => showRecord(item.id)}
                        >
                          <p className="text-sm font-medium text-fillip-purple-900 hover:underline">
                            {item.blog_title || item.blog_id}
                          </p>
                          <p className="text-xs text-fillip-purple-500">
                            {item.slug_preserved ? "URL preserved" : "URL changed"} ·{" "}
                            {item.saved_mode || "not saved"}
                          </p>
                        </button>
                      </Td>
                      <Td>
                        <Badge variant={recordStatusVariant(item.status)}>
                          {recordStatusLabel(item.status)}
                        </Badge>
                      </Td>
                      <Td className="text-xs text-fillip-purple-600">
                        {["queued", "running"].includes(item.status)
                          ? `${STAGE_LABELS[item.stage] || item.stage} (${item.progress ?? 0}%)`
                          : item.error
                          ? item.error.slice(0, 80)
                          : "—"}
                      </Td>
                      <Td className="text-xs text-fillip-purple-500">
                        {formatDate(item.created_at)}
                      </Td>
                      <Td>
                        <div className="flex flex-wrap gap-1.5">
                          <Button variant="outline" size="sm" onClick={() => showRecord(item.id)}>
                            <ArrowRight className="w-3.5 h-3.5 mr-1" />
                            View
                          </Button>
                          {item.status === "failed" && (
                            <Button
                              variant="outline"
                              size="sm"
                              loading={retryingId === item.id}
                              onClick={() => handleRetryRecord(item.id)}
                            >
                              <RotateCcw className="w-3.5 h-3.5 mr-1" />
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
          )}
        </CardContent>
      </Card>

      <Modal
        isOpen={Boolean(optimizeTarget)}
        onClose={() => !optimizing && setOptimizeTarget(null)}
        title="Optimize existing blog"
      >
        {optimizeTarget && (
          <div className="space-y-4">
            <div className="rounded-md border border-border bg-fillip-purple-50/60 p-3">
              <p className="text-sm font-medium text-fillip-purple-900">
                {optimizeTarget.title}
              </p>
              <p className="text-xs text-fillip-purple-500 break-all">
                {optimizeTarget.url || optimizeTarget.slug}
              </p>
              <div className="flex flex-wrap gap-1.5 mt-2">
                <Badge variant={getStatusColor(optimizeTarget.status)}>
                  {optimizeTarget.status}
                </Badge>
                <Badge variant="success">URL kept</Badge>
                <Badge variant="info">Never publishes</Badge>
              </div>
            </div>
            <Input
              label="Optional focus keyword"
              placeholder="Leave blank to let the optimizer research one"
              value={optimizeKeyword}
              onChange={(event) => setOptimizeKeyword(event.target.value)}
              maxLength={200}
            />
            <Alert variant="info">
              The optimizer uses the configured AI provider and existing SEO engine to draft
              improved metadata, headings, internal links and content. Nothing is saved or
              published until you review the comparison and choose <strong>Save as new draft</strong>{" "}
              or <strong>Update existing post</strong>.
            </Alert>
            <div className="flex justify-end gap-2">
              <Button
                variant="outline"
                disabled={optimizing}
                onClick={() => setOptimizeTarget(null)}
              >
                Cancel
              </Button>
              <Button variant="primary" loading={optimizing} onClick={handleOptimizeStart}>
                <Sparkles className="w-4 h-4 mr-1" />
                Run optimization
              </Button>
            </div>
          </div>
        )}
      </Modal>

      <ConfirmDialog
        isOpen={Boolean(saveTarget)}
        title="Update existing blog post?"
        message={
          <div className="space-y-2">
            <p>
              This will modify the existing post
              {record?.blog_title ? ` "${record.blog_title}"` : ""} in your CMS. Its slug and URL
              will be preserved. The original CMS snapshot remains available in optimization
              history, but the live post will change immediately.
            </p>
            <label className="flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                className="mt-1"
                checked={updateAck}
                onChange={(event) => setUpdateAck(event.target.checked)}
              />
              <span>
                I understand this updates the existing blog and keeps its current URL/slug.
              </span>
            </label>
          </div>
        }
        confirmLabel={saving ? "Updating..." : "Update existing post"}
        loading={saving}
        danger
        onClose={() => {
          if (!saving) {
            setSaveTarget(null)
            setUpdateAck(false)
          }
        }}
        onConfirm={() => {
          if (!updateAck) {
            setError("Please tick the confirmation checkbox before updating the existing blog.")
            return
          }
          performSave("update_existing", true)
        }}
      />
    </div>
  )
}
