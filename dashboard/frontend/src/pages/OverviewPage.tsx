import React, { useCallback, useEffect, useState } from "react"
import { Link } from "react-router-dom"
import {
  BarChart3,
  Calendar,
  Clock,
  FileText,
  RefreshCw,
  Send,
  Share2,
  Sparkles,
  Upload,
} from "lucide-react"
import { Badge, Button, Card, CardContent, CardHeader, CardTitle } from "../components/ui"
import { Alert, EmptyState, ErrorState, LoadingState, PageHeader, StatCard } from "../components/Feedback"
import { api, errorMessage } from "../lib/api"
import {
  formatInTimezone,
  formatRelativeTime,
  getStatusColor,
  platformLabel,
} from "../lib/utils"

export default function OverviewPage() {
  const [overview, setOverview] = useState<any>(null)
  const [settings, setSettings] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api.settings
      .overview()
      .then((data) => setSettings(data))
      .catch(() => {
        // Settings are optional here; timezone falls back to UTC.
      })
  }, [])

  const load = useCallback(async () => {
    try {
      setLoading(true)
      setError(null)
      const data = await api.analytics.overview()
      setOverview(data)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  if (loading && !overview) {
    return (
      <div>
        <PageHeader title="Overview" description="A quick look at your blog, social and schedule activity." />
        <LoadingState label="Loading overview..." />
      </div>
    )
  }

  if (error && !overview) {
    return (
      <div>
        <PageHeader title="Overview" />
        <ErrorState message={error} onRetry={load} />
      </div>
    )
  }

  if (!overview) return null

  const blogs = overview.blogs || {}
  const social = overview.social || {}
  const schedules = overview.schedules || {}
  const upcoming = overview.upcoming || []
  const attention = overview.attention || []
  const activity = overview.recent_activity || []
  const modes = overview.modes || {}

  const scheduledTotal = (schedules.scheduled || 0) + (social.scheduled || 0)
  const failedTotal = (schedules.failed || 0) + (social.failed || 0) + (blogs.failed || 0)
  const defaultTz = settings?.scheduler_timezone || settings?.timezone?.default || "UTC"

  return (
    <div className="space-y-6">
      <PageHeader
        title="Overview"
        description="A quick look at your blog, social and schedule activity. All numbers come from stored records."
        actions={
          <>
            <Button variant="outline" size="sm" onClick={load} loading={loading}>
              <RefreshCw className="w-4 h-4 mr-1" />
              Refresh
            </Button>
            <Link to="/blogs/new">
              <Button size="sm">
                <Sparkles className="w-4 h-4 mr-1" />
                Create Blog
              </Button>
            </Link>
            <Link to="/blogs">
              <Button variant="secondary" size="sm">
                <Send className="w-4 h-4 mr-1" />
                Publish Now
              </Button>
            </Link>
            <Link to="/scheduled-posts">
              <Button variant="outline" size="sm">
                <Clock className="w-4 h-4 mr-1" />
                Schedule Post
              </Button>
            </Link>
          </>
        }
      />

      {error && <Alert variant="error" onDismiss={() => setError(null)}>{error}</Alert>}

      {(modes.cms === "mock" || modes.social === "mock") && (
        <Alert variant="info" title="Safe mock mode is active">
          {modes.cms === "mock" && "Blogs are stored in the local mock CMS and are not sent to the website. "}
          {modes.social === "mock" && "Social publishing is simulated and nothing is posted to real platforms."}
        </Alert>
      )}

      {(overview.social?.warnings || []).length > 0 && (
        <Alert variant="warning" title="Social account warnings">
          <ul className="list-disc pl-4 space-y-0.5">
            {overview.social.warnings.map((warning: string, index: number) => (
              <li key={index}>{warning}</li>
            ))}
          </ul>
        </Alert>
      )}

      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">
        <StatCard label="Total blogs" value={blogs.total ?? 0} hint={`${blogs.categories?.length ?? 0} categories`} />
        <StatCard label="Published" value={blogs.published ?? 0} accent="success" hint="Live or simulated published" />
        <StatCard label="Drafts" value={blogs.draft ?? 0} accent="warning" />
        <StatCard
          label="Scheduled"
          value={scheduledTotal}
          accent="warning"
          hint={`${schedules.scheduled ?? 0} blog · ${social.scheduled ?? 0} social`}
        />
        <StatCard label="Failed" value={failedTotal} accent={failedTotal > 0 ? "danger" : "default"} />
        <StatCard
          label="Social accounts"
          value={social.accounts_total ?? 0}
          hint={`${social.published ?? 0} posts published`}
        />
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
        <Link to="/blogs/new" className="block">
          <Card className="hover:border-fillip-purple-400 transition-colors h-full">
            <CardContent className="flex items-center gap-3">
              <Sparkles className="w-6 h-6 text-fillip-purple-600" />
              <div>
                <p className="font-medium text-fillip-purple-900">Create Blog</p>
                <p className="text-xs text-fillip-purple-500">Generate a full blog draft with AI</p>
              </div>
            </CardContent>
          </Card>
        </Link>
        <Link to="/blogs" className="block">
          <Card className="hover:border-fillip-purple-400 transition-colors h-full">
            <CardContent className="flex items-center gap-3">
              <FileText className="w-6 h-6 text-fillip-purple-600" />
              <div>
                <p className="font-medium text-fillip-purple-900">Manage Blogs</p>
                <p className="text-xs text-fillip-purple-500">Edit, publish or delete drafts</p>
              </div>
            </CardContent>
          </Card>
        </Link>
        <Link to="/social" className="block">
          <Card className="hover:border-fillip-purple-400 transition-colors h-full">
            <CardContent className="flex items-center gap-3">
              <Share2 className="w-6 h-6 text-fillip-purple-600" />
              <div>
                <p className="font-medium text-fillip-purple-900">Social Media</p>
                <p className="text-xs text-fillip-purple-500">Connect accounts and compose posts</p>
              </div>
            </CardContent>
          </Card>
        </Link>
        <Link to="/blogs/import" className="block">
          <Card className="hover:border-fillip-purple-400 transition-colors h-full">
            <CardContent className="flex items-center gap-3">
              <Upload className="w-6 h-6 text-fillip-purple-600" />
              <div>
                <p className="font-medium text-fillip-purple-900">Import Blogs</p>
                <p className="text-xs text-fillip-purple-500">Upload Markdown or TXT as drafts</p>
              </div>
            </CardContent>
          </Card>
        </Link>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        <Card>
          <CardHeader className="flex items-center justify-between">
            <CardTitle>Upcoming schedule</CardTitle>
            <Link to="/scheduled-posts" className="text-sm text-fillip-purple-600 hover:underline">
              Open scheduler
            </Link>
          </CardHeader>
          <CardContent>
            {upcoming.length === 0 ? (
              <EmptyState
                title="Nothing scheduled yet"
                description="Schedule a draft blog or a social post and it will appear here."
              />
            ) : (
              <ul className="divide-y divide-border">
                {upcoming.map((item: any) => (
                  <li key={`${item.kind}-${item.id}`} className="py-2.5 flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="text-sm font-medium text-fillip-purple-900 truncate">
                        {item.title || "Untitled"}
                      </p>
                      <p className="text-xs text-fillip-purple-500">
                        {formatInTimezone(item.scheduled_at, item.timezone || defaultTz)} ·{" "}
                        {formatRelativeTime(item.scheduled_at)}
                      </p>
                    </div>
                    <div className="flex items-center gap-1.5 flex-shrink-0">
                      <Badge variant="info">{platformLabel(item.platform)}</Badge>
                      <Badge variant={getStatusColor(item.status)}>{item.status}</Badge>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex items-center justify-between">
            <CardTitle>Needs attention</CardTitle>
            <Badge variant={attention.length > 0 ? "danger" : "success"}>{attention.length}</Badge>
          </CardHeader>
          <CardContent>
            {attention.length === 0 ? (
              <EmptyState title="No failed items" description="Failed posts and schedules will show up here." />
            ) : (
              <ul className="divide-y divide-border">
                {attention.map((item: any) => (
                  <li key={`${item.kind}-${item.id}`} className="py-2.5">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <p className="text-sm font-medium text-fillip-purple-900 truncate">
                          {item.title || "Untitled"}
                        </p>
                        <p className="text-xs text-red-700 break-words">
                          {item.error || "Publishing failed"}
                        </p>
                        <p className="text-xs text-fillip-purple-500">
                          {platformLabel(item.platform)} · {item.kind.replace("_", " ")} · attempts {item.attempts ?? 0}
                        </p>
                      </div>
                      <Link
                        to="/scheduled-posts"
                        className="text-xs text-fillip-purple-600 hover:underline flex-shrink-0"
                      >
                        Open
                      </Link>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader className="flex items-center justify-between">
          <CardTitle>Recent activity</CardTitle>
          <Link to="/analytics" className="text-sm text-fillip-purple-600 hover:underline inline-flex items-center gap-1">
            <BarChart3 className="w-4 h-4" />
            View analytics
          </Link>
        </CardHeader>
        <CardContent>
          {activity.length === 0 ? (
            <EmptyState
              title="No activity yet"
              description="Create a blog or publish a social post to see activity here."
            />
          ) : (
            <ul className="divide-y divide-border">
              {activity.map((item: any, index: number) => (
                <li key={`${item.type}-${item.id}-${index}`} className="py-2.5 flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="text-sm text-fillip-purple-900">
                      <span className="font-medium">{item.action}:</span> {item.title || "Untitled"}
                    </p>
                    <p className="text-xs text-fillip-purple-500">
                      {formatInTimezone(item.timestamp, defaultTz)} · {formatRelativeTime(item.timestamp)}
                      {item.detail ? ` · ${item.detail}` : ""}
                    </p>
                  </div>
                  <div className="flex items-center gap-1.5 flex-shrink-0">
                    {'simulated' in item && item.simulated && <Badge variant="warning">simulated</Badge>}
                    <Badge variant="info">{platformLabel(item.platform)}</Badge>
                    <Badge variant={getStatusColor(item.status)}>{item.status}</Badge>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      <div className="flex items-center gap-2 text-xs text-fillip-purple-500">
        <Calendar className="w-4 h-4" />
        <span>
          Updated {formatInTimezone(overview.generated_at, defaultTz)}. {overview.metrics_note}
        </span>
      </div>
    </div>
  )
}
