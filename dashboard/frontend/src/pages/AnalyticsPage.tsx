import React, { useCallback, useEffect, useMemo, useState } from "react"
import { Link } from "react-router-dom"
import { BarChart3, RefreshCw } from "lucide-react"
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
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
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
  StatCard,
} from "../components/Feedback"
import { api, errorMessage } from "../lib/api"
import {
  formatInTimezone,
  formatRelativeTime,
  getStatusColor,
  platformLabel,
  truncate,
} from "../lib/utils"

function SimpleBars({
  title,
  data,
  accent,
}: {
  title: string
  data: Array<{ date: string; total: number; blogs: number; social: number }>
  accent: string
}) {
  const max = Math.max(1, ...data.map((item) => item.total))
  return (
    <div>
      <div className="flex items-center justify-between mb-2">
        <p className="text-sm font-medium text-fillip-purple-800">{title}</p>
        <p className="text-xs text-fillip-purple-500">
          {data.reduce((sum, item) => sum + item.total, 0)} total
        </p>
      </div>
      <div className="flex items-end gap-1 h-36">
        {data.map((item) => (
          <div key={item.date} className="flex-1 flex flex-col items-center justify-end h-full group">
            <span className="text-[10px] text-fillip-purple-500 opacity-0 group-hover:opacity-100">
              {item.total}
            </span>
            <div
              className={`w-full rounded-t ${accent}`}
              style={{ height: `${Math.max(2, (item.total / max) * 100)}%` }}
              title={`${item.date}: ${item.total} (blogs ${item.blogs}, social ${item.social})`}
            />
            <span className="text-[9px] text-fillip-purple-400 mt-1 rotate-0">
              {item.date.slice(5)}
            </span>
          </div>
        ))}
      </div>
    </div>
  )
}

export default function AnalyticsPage() {
  const [overview, setOverview] = useState<any>(null)
  const [overviewLoading, setOverviewLoading] = useState(true)
  const [overviewError, setOverviewError] = useState<string | null>(null)
  const [settings, setSettings] = useState<any>(null)

  const [posts, setPosts] = useState<any[]>([])
  const [accounts, setAccounts] = useState<any[]>([])
  const [optionsLoading, setOptionsLoading] = useState(false)
  const [optionsError, setOptionsError] = useState<string | null>(null)

  const [tab, setTab] = useState<"overview" | "post" | "account" | "summary">("overview")

  const [postId, setPostId] = useState("")
  const [postMetrics, setPostMetrics] = useState<any>(null)
  const [postLoading, setPostLoading] = useState(false)
  const [postError, setPostError] = useState<string | null>(null)

  const [accountId, setAccountId] = useState("")
  const [accountMetrics, setAccountMetrics] = useState<any>(null)
  const [accountLoading, setAccountLoading] = useState(false)
  const [accountError, setAccountError] = useState<string | null>(null)

  const [summaryPostId, setSummaryPostId] = useState("")
  const [includeInsights, setIncludeInsights] = useState(false)
  const [summary, setSummary] = useState<any>(null)
  const [summaryLoading, setSummaryLoading] = useState(false)
  const [summaryError, setSummaryError] = useState<string | null>(null)

  const defaultTz = settings?.scheduler_timezone || "UTC"

  const loadOverview = useCallback(async () => {
    try {
      setOverviewLoading(true)
      setOverviewError(null)
      const data = await api.analytics.overview()
      setOverview(data)
    } catch (err) {
      setOverviewError(errorMessage(err))
    } finally {
      setOverviewLoading(false)
    }
  }, [])

  const loadOptions = useCallback(async () => {
    try {
      setOptionsLoading(true)
      setOptionsError(null)
      const [postData, accountData] = await Promise.all([
        api.social.listPosts({ limit: 200 }),
        api.social.listAccounts(),
      ])
      const postItems = postData.items || []
      const accountItems = accountData.items || []
      setPosts(postItems)
      setAccounts(accountItems)
      setPostId((current) =>
        current && postItems.some((post: any) => post.id === current)
          ? current
          : postItems.find((post: any) => post.status === "published")?.id || postItems[0]?.id || ""
      )
      setSummaryPostId((current) =>
        current && postItems.some((post: any) => post.id === current)
          ? current
          : postItems.find((post: any) => post.status === "published")?.id || postItems[0]?.id || ""
      )
      setAccountId((current) =>
        current && accountItems.some((account: any) => account.id === current)
          ? current
          : accountItems[0]?.id || ""
      )
    } catch (err) {
      setOptionsError(errorMessage(err))
    } finally {
      setOptionsLoading(false)
    }
  }, [])

  useEffect(() => {
    loadOverview()
    loadOptions()
    api.settings
      .overview()
      .then((data) => setSettings(data))
      .catch(() => {})
  }, [loadOverview, loadOptions])

  const postOptions = useMemo(
    () =>
      posts.length === 0
        ? [{ value: "", label: "No social posts yet" }]
        : posts.map((post: any) => ({
            value: post.id,
            label: `${platformLabel(post.platform)} · ${truncate(post.title || post.caption || post.id, 48)} (${post.status})`,
          })),
    [posts]
  )

  const accountOptions = useMemo(
    () =>
      accounts.length === 0
        ? [{ value: "", label: "No connected accounts" }]
        : accounts.map((account: any) => ({
            value: account.id,
            label: `${platformLabel(account.platform)} · ${account.display_name}`,
          })),
    [accounts]
  )

  async function handlePostMetrics() {
    if (!postId) return
    try {
      setPostLoading(true)
      setPostError(null)
      setPostMetrics(await api.analytics.postMetrics(postId))
    } catch (err) {
      setPostError(errorMessage(err))
    } finally {
      setPostLoading(false)
    }
  }

  async function handleAccountMetrics() {
    if (!accountId) return
    try {
      setAccountLoading(true)
      setAccountError(null)
      setAccountMetrics(await api.analytics.accountMetrics(accountId))
    } catch (err) {
      setAccountError(errorMessage(err))
    } finally {
      setAccountLoading(false)
    }
  }

  async function handleSummary() {
    if (!summaryPostId) return
    try {
      setSummaryLoading(true)
      setSummaryError(null)
      setSummary(await api.analytics.performanceSummary(summaryPostId, includeInsights))
    } catch (err) {
      setSummaryError(errorMessage(err))
    } finally {
      setSummaryLoading(false)
    }
  }

  function renderMetrics(metrics: any) {
    const entries = Object.entries(metrics.metrics || {})
    return (
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant={metrics.metrics_available ? "success" : "warning"}>
            {metrics.metrics_available ? "Metrics available" : "Metrics unavailable"}
          </Badge>
          {metrics.simulated && <Badge variant="info">simulated</Badge>}
          <Badge variant="default">{platformLabel(metrics.platform)}</Badge>
          <span className="text-xs text-fillip-purple-500">
            Fetched {formatInTimezone(metrics.fetched_at, defaultTz)}
          </span>
        </div>
        {entries.length > 0 ? (
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            {entries.map(([key, value]) => (
              <div key={key} className="border border-border rounded-md p-3">
                <p className="text-xs uppercase text-fillip-purple-500">{key.replace(/_/g, " ")}</p>
                <p className="text-lg font-semibold text-fillip-purple-900">{String(value)}</p>
                {metrics.metric_changes && key in metrics.metric_changes && (
                  <p className="text-xs text-fillip-purple-500">
                    Change: {String(metrics.metric_changes[key])}
                  </p>
                )}
              </div>
            ))}
          </div>
        ) : (
          <p className="text-sm text-fillip-purple-500">
            The platform returned no metrics for this item. No values are estimated.
          </p>
        )}
        {metrics.url && (
          <a href={metrics.url} target="_blank" rel="noreferrer" className="text-xs text-fillip-purple-600 underline break-all">
            {metrics.url}
          </a>
        )}
        {(metrics.notes || []).length > 0 && (
          <Alert variant="info">
            <ul className="list-disc pl-4 space-y-0.5">
              {metrics.notes.map((note: string, index: number) => (
                <li key={index}>{note}</li>
              ))}
            </ul>
          </Alert>
        )}
      </div>
    )
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Analytics"
        description="Publishing activity from stored records and real platform metrics. Nothing is estimated or invented."
        actions={
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              loadOverview()
              loadOptions()
            }}
            loading={overviewLoading}
          >
            <RefreshCw className="w-4 h-4 mr-1" />
            Refresh
          </Button>
        }
      />

      <div className="flex flex-wrap gap-1 bg-white border border-border rounded-lg p-1 w-fit">
        {[
          { id: "overview", label: "Overview" },
          { id: "post", label: "Post metrics" },
          { id: "account", label: "Account metrics" },
          { id: "summary", label: "Performance summary" },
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

      {tab === "overview" && (
        <>
          {overviewLoading && !overview ? (
            <LoadingState label="Loading analytics..." />
          ) : overviewError && !overview ? (
            <ErrorState message={overviewError} onRetry={loadOverview} />
          ) : overview ? (
            <div className="space-y-5">
              {overviewError && (
                <Alert variant="error" onDismiss={() => setOverviewError(null)}>
                  {overviewError}
                </Alert>
              )}
              {(overview.modes?.cms === "mock" || overview.modes?.social === "mock") && (
                <Alert variant="info" title="Mock mode note">
                  Simulated publishing is clearly included in these counts.{" "}
                  {overview.modes?.cms === "mock" && "CMS is in mock mode. "}
                  {overview.modes?.social === "mock" && "Social is in mock mode."}
                </Alert>
              )}

              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                <StatCard label="Total blogs" value={overview.blogs?.total ?? 0} />
                <StatCard label="Published blogs" value={overview.blogs?.published ?? 0} accent="success" />
                <StatCard label="Draft blogs" value={overview.blogs?.draft ?? 0} accent="warning" />
                <StatCard
                  label="Blog schedules"
                  value={overview.schedules?.total ?? 0}
                  hint={`${overview.schedules?.scheduled ?? 0} scheduled · ${overview.schedules?.failed ?? 0} failed`}
                  accent={(overview.schedules?.failed ?? 0) > 0 ? "danger" : "default"}
                />
                <StatCard label="Social accounts" value={overview.social?.accounts_total ?? 0} />
                <StatCard label="Social posts" value={overview.social?.posts_total ?? 0} />
                <StatCard label="Social published" value={overview.social?.published ?? 0} accent="success" />
                <StatCard
                  label="Social failed"
                  value={overview.social?.failed ?? 0}
                  accent={(overview.social?.failed ?? 0) > 0 ? "danger" : "default"}
                  hint={`${overview.social?.scheduled ?? 0} scheduled`}
                />
              </div>

              <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
                <Card>
                  <CardHeader>
                    <CardTitle>Published in the last 14 days</CardTitle>
                  </CardHeader>
                  <CardContent>
                    <SimpleBars
                      title="Blogs + social published"
                      data={overview.trends?.published_by_day || []}
                      accent="bg-fillip-purple-500"
                    />
                  </CardContent>
                </Card>
                <Card>
                  <CardHeader>
                    <CardTitle>Upcoming in the next 14 days</CardTitle>
                  </CardHeader>
                  <CardContent>
                    <SimpleBars
                      title="Scheduled blogs + social"
                      data={overview.trends?.upcoming_by_day || []}
                      accent="bg-blue-500"
                    />
                  </CardContent>
                </Card>
              </div>

              <Card>
                <CardHeader>
                  <CardTitle>Platform breakdown</CardTitle>
                </CardHeader>
                <CardContent className="p-0">
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <Th>Platform</Th>
                        <Th>Accounts</Th>
                        <Th>Published</Th>
                        <Th>Scheduled</Th>
                        <Th>Failed</Th>
                        <Th>Cancelled</Th>
                        <Th>Total</Th>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {(overview.social?.platforms || []).map((row: any) => (
                        <TableRow key={row.platform}>
                          <Td className="font-medium">{row.label || platformLabel(row.platform)}</Td>
                          <Td>{row.connected_accounts}</Td>
                          <Td>{row.published}</Td>
                          <Td>{row.scheduled}</Td>
                          <Td className={row.failed > 0 ? "text-red-700 font-medium" : ""}>{row.failed}</Td>
                          <Td>{row.cancelled}</Td>
                          <Td>{row.total}</Td>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </CardContent>
              </Card>

              <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
                <Card>
                  <CardHeader>
                    <CardTitle>Recent activity</CardTitle>
                  </CardHeader>
                  <CardContent>
                    {(overview.recent_activity || []).length === 0 ? (
                      <EmptyState title="No activity yet" />
                    ) : (
                      <ul className="divide-y divide-border">
                        {overview.recent_activity.map((item: any, index: number) => (
                          <li key={index} className="py-2 flex items-start justify-between gap-2">
                            <div className="min-w-0">
                              <p className="text-sm text-fillip-purple-900">
                                <span className="font-medium">{item.action}:</span>{" "}
                                {truncate(item.title || "Untitled", 80)}
                              </p>
                              <p className="text-xs text-fillip-purple-500">
                                {formatInTimezone(item.timestamp, defaultTz)} · {formatRelativeTime(item.timestamp)}
                              </p>
                            </div>
                            <Badge variant={getStatusColor(item.status)}>{item.status}</Badge>
                          </li>
                        ))}
                      </ul>
                    )}
                  </CardContent>
                </Card>

                <Card>
                  <CardHeader className="flex items-center justify-between">
                    <CardTitle>Failed items</CardTitle>
                    <Link to="/scheduled-posts" className="text-sm text-fillip-purple-600 hover:underline">
                      Open scheduler
                    </Link>
                  </CardHeader>
                  <CardContent>
                    {(overview.attention || []).length === 0 ? (
                      <EmptyState title="No failed items" description="Everything is running cleanly." />
                    ) : (
                      <ul className="divide-y divide-border">
                        {overview.attention.map((item: any) => (
                          <li key={`${item.kind}-${item.id}`} className="py-2">
                            <p className="text-sm font-medium text-fillip-purple-900 truncate">
                              {item.title || "Untitled"}
                            </p>
                            <p className="text-xs text-red-700 break-words">{item.error || "Failed"}</p>
                            <p className="text-xs text-fillip-purple-500">
                              {platformLabel(item.platform)} · {item.kind.replace("_", " ")} · attempts {item.attempts ?? 0}
                            </p>
                          </li>
                        ))}
                      </ul>
                    )}
                  </CardContent>
                </Card>
              </div>

              <p className="text-xs text-fillip-purple-500">
                {overview.trends?.basis} {overview.metrics_note} Generated{" "}
                {formatInTimezone(overview.generated_at, defaultTz)}.
              </p>
            </div>
          ) : null}
        </>
      )}

      {(tab === "post" || tab === "account" || tab === "summary") && (
        <Card>
          <CardHeader>
            <CardTitle>
              {tab === "post" && "Platform post metrics"}
              {tab === "account" && "Platform account metrics"}
              {tab === "summary" && "Post performance summary"}
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            {optionsError && (
              <Alert variant="error" onDismiss={() => setOptionsError(null)}>
                {optionsError}
              </Alert>
            )}
            <Alert variant="info" title="Real metrics only">
              {overview?.metrics_note ||
                "Metrics are requested live from the platform. Some platforms do not expose post metrics; unavailable values are reported instead of estimated."}
            </Alert>

            {tab === "post" && (
              <>
                <div className="grid grid-cols-1 sm:grid-cols-4 gap-3 items-end">
                  <div className="sm:col-span-3">
                    <Select
                      label="Choose a social post"
                      options={postOptions}
                      value={postId}
                      onChange={(event) => {
                        setPostId(event.target.value)
                        setPostMetrics(null)
                      }}
                      disabled={optionsLoading || posts.length === 0}
                    />
                  </div>
                  <Button onClick={handlePostMetrics} loading={postLoading} disabled={!postId || postLoading}>
                    Load metrics
                  </Button>
                </div>
                {posts.length === 0 && !optionsLoading && (
                  <EmptyState
                    title="No social posts yet"
                    description="Publish a social post first, then return here for its metrics."
                  />
                )}
                {postError && <Alert variant="error">{postError}</Alert>}
                {postLoading && <LoadingState label="Fetching post metrics..." />}
                {postMetrics && renderMetrics(postMetrics)}
              </>
            )}

            {tab === "account" && (
              <>
                <div className="grid grid-cols-1 sm:grid-cols-4 gap-3 items-end">
                  <div className="sm:col-span-3">
                    <Select
                      label="Choose a connected account"
                      options={accountOptions}
                      value={accountId}
                      onChange={(event) => {
                        setAccountId(event.target.value)
                        setAccountMetrics(null)
                      }}
                      disabled={optionsLoading || accounts.length === 0}
                    />
                  </div>
                  <Button onClick={handleAccountMetrics} loading={accountLoading} disabled={!accountId || accountLoading}>
                    Load metrics
                  </Button>
                </div>
                {accounts.length === 0 && !optionsLoading && (
                  <EmptyState
                    title="No connected accounts"
                    description="Connect a social account on the Social page first."
                  />
                )}
                {accountError && <Alert variant="error">{accountError}</Alert>}
                {accountLoading && <LoadingState label="Fetching account metrics..." />}
                {accountMetrics && renderMetrics(accountMetrics)}
              </>
            )}

            {tab === "summary" && (
              <>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <Select
                    label="Choose a social post"
                    options={postOptions}
                    value={summaryPostId}
                    onChange={(event) => {
                      setSummaryPostId(event.target.value)
                      setSummary(null)
                    }}
                    disabled={optionsLoading || posts.length === 0}
                  />
                  <div className="flex items-end">
                    <label className="inline-flex items-center gap-2 text-sm text-fillip-purple-800">
                      <input
                        type="checkbox"
                        checked={includeInsights}
                        onChange={(event) => setIncludeInsights(event.target.checked)}
                      />
                      Include AI insights (uses the configured AI provider)
                    </label>
                  </div>
                </div>
                {settings && !settings.ai_configured && includeInsights && (
                  <Alert variant="warning">
                    No AI provider is configured. Turn off AI insights or configure AI in Settings.
                  </Alert>
                )}
                <Button
                  onClick={handleSummary}
                  loading={summaryLoading}
                  disabled={!summaryPostId || summaryLoading}
                >
                  <BarChart3 className="w-4 h-4 mr-1" />
                  Get performance summary
                </Button>
                {summaryError && <Alert variant="error">{summaryError}</Alert>}
                {summaryLoading && <LoadingState label="Summarising performance..." />}
                {summary && (
                  <div className="space-y-3">
                    {renderMetrics(summary)}
                    {summary.insights && (
                      <div className="border border-border rounded-md p-4 bg-fillip-purple-50 space-y-2">
                        <p className="text-sm font-medium text-fillip-purple-900">AI insights</p>
                        <p className="text-sm text-fillip-purple-800">{summary.insights.summary}</p>
                        {(summary.insights.strengths || []).length > 0 && (
                          <div>
                            <p className="text-xs uppercase text-fillip-purple-500">Strengths</p>
                            <ul className="list-disc pl-4 text-sm text-fillip-purple-800">
                              {summary.insights.strengths.map((item: string, index: number) => (
                                <li key={index}>{item}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                        {(summary.insights.suggestions || []).length > 0 && (
                          <div>
                            <p className="text-xs uppercase text-fillip-purple-500">Suggestions</p>
                            <ul className="list-disc pl-4 text-sm text-fillip-purple-800">
                              {summary.insights.suggestions.map((item: string, index: number) => (
                                <li key={index}>{item}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  )
}
