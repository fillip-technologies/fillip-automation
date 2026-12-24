const API_BASE = (import.meta as any).env?.VITE_API_BASE || "/api"

export class ApiError extends Error {
  status: number
  code: string
  details?: unknown

  constructor(message: string, status = 0, code = "request_failed", details?: unknown) {
    super(message)
    this.name = "ApiError"
    this.status = status
    this.code = code
    this.details = details
  }
}

interface RequestOptions extends RequestInit {
  timeoutMs?: number
  retries?: number
}

function parseErrorMessage(body: any, status: number): { message: string; code: string; details?: unknown } {
  const error = body?.error
  let message = ""
  if (error && typeof error === "object") {
    if (typeof error.message === "string") message = error.message
    if (!message && Array.isArray(error.details) && error.details.length > 0) {
      const first = error.details[0]
      message = typeof first?.msg === "string" ? first.msg : "Validation failed"
    }
    if (message) {
      return { message, code: error.code || `http_${status}`, details: error.details }
    }
  }
  if (typeof body?.detail === "string") {
    message = body.detail
  } else if (Array.isArray(body?.detail)) {
    const first = body.detail[0]
    message = first?.msg
      ? `${(first.loc || []).slice(1).join(".") || "request"}: ${first.msg}`
      : "Validation failed"
  } else if (typeof body?.message === "string") {
    message = body.message
  }
  if (!message) {
    if (status === 401) message = "Not authorized. Sign in to continue."
    else if (status === 403) message = "You do not have permission to perform this action."
    else if (status === 404) message = "The requested item was not found."
    else if (status === 422) message = "Some fields are invalid. Please check your input."
    else if (status >= 500) message = "The server could not complete the request."
    else message = `Request failed (HTTP ${status}).`
  }
  return { message, code: body?.error?.code || `http_${status}`, details: body?.error?.details }
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { timeoutMs = 30000, retries = 0, ...init } = options
  const isFormData = typeof FormData !== "undefined" && init.body instanceof FormData
  const headers: Record<string, string> = {
    ...(isFormData ? {} : { "Content-Type": "application/json" }),
    ...((init.headers as Record<string, string>) || {}),
  }

  let lastError: ApiError | null = null
  for (let attempt = 0; attempt <= retries; attempt++) {
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), timeoutMs)
    try {
      const res = await fetch(`${API_BASE}${path}`, {
        ...init,
        headers,
        credentials: "include",
        signal: controller.signal,
      })
      clearTimeout(timer)
      if (!res.ok) {
        let body: any = null
        try {
          body = await res.json()
        } catch {
          body = null
        }
        const parsed = parseErrorMessage(body, res.status)
        const error = new ApiError(parsed.message, res.status, parsed.code, parsed.details)
        if (
          res.status === 401 &&
          !path.startsWith("/auth/") &&
          typeof window !== "undefined"
        ) {
          window.dispatchEvent(new CustomEvent("fillip:unauthorized"))
        }
        // Retry only transient gateway/server errors on idempotent requests.
        const retryable = res.status === 502 || res.status === 504 || res.status === 429
        if (retryable && attempt < retries) {
          lastError = error
          await new Promise((resolve) => setTimeout(resolve, 400 * (attempt + 1)))
          continue
        }
        throw error
      }
      if (res.status === 204) return undefined as T
      const text = await res.text()
      return (text ? JSON.parse(text) : undefined) as T
    } catch (err: any) {
      clearTimeout(timer)
      if (err instanceof ApiError) throw err
      const aborted = err?.name === "AbortError"
      const message = aborted
        ? "The request timed out. The server may still be processing; check before retrying."
        : "Cannot reach the dashboard backend. Is it running on http://127.0.0.1:8100?"
      const error = new ApiError(message, 0, aborted ? "timeout" : "network_error")
      if (!aborted && attempt < retries) {
        lastError = error
        await new Promise((resolve) => setTimeout(resolve, 400 * (attempt + 1)))
        continue
      }
      throw error
    }
  }
  throw lastError || new ApiError("Request failed", 0, "request_failed")
}

function queryString(params: Record<string, string | number | boolean | undefined | null>): string {
  const search = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value))
  })
  const text = search.toString()
  return text ? `?${text}` : ""
}

export function errorMessage(err: unknown): string {
  if (err instanceof Error && err.message) return err.message
  if (typeof err === "string" && err) return err
  return "Something went wrong. Please try again."
}

export const api = {
  auth: {
    status: () =>
      request<{ auth_required: boolean; authenticated: boolean }>("/auth/status", {
        retries: 1,
      }),
    login: (identifier: string, password: string) =>
      request<{ success: boolean; auth_required: boolean; authenticated: boolean }>(
        "/auth/login",
        {
          method: "POST",
          body: JSON.stringify({ identifier, password }),
        }
      ),
    logout: () =>
      request<{ success: boolean; authenticated: boolean }>("/auth/logout", {
        method: "POST",
      }),
  },

  blogs: {
    list: (params?: {
      status?: string
      category?: string
      q?: string
      limit?: number
      offset?: number
    }) =>
      request<any>(`/blogs${queryString(params || {})}`, { retries: 1 }),
    get: (id: string) => request<any>(`/blogs/${encodeURIComponent(id)}`, { retries: 1 }),
    create: (data: any) =>
      request<any>("/blogs", { method: "POST", body: JSON.stringify(data) }),
    update: (id: string, data: any) =>
      request<any>(`/blogs/${encodeURIComponent(id)}`, {
        method: "PATCH",
        body: JSON.stringify(data),
      }),
    publish: (id: string, published = true) =>
      request<any>(`/blogs/${encodeURIComponent(id)}/publish`, {
        method: "POST",
        body: JSON.stringify({ published }),
        timeoutMs: 90000,
      }),
    delete: (id: string, confirm = true) =>
      request<any>(`/blogs/${encodeURIComponent(id)}?confirm=${confirm}`, { method: "DELETE" }),
    generate: (data: {
      topic: string
      description?: string
      audience?: string
      tone?: string
      category?: string
      generate_image?: boolean
      target_word_count?: number
      language?: string
      idempotency_key?: string
    }) =>
      request<any>("/blogs/generate", {
        method: "POST",
        body: JSON.stringify(data),
        timeoutMs: 300000,
      }),
    generateOutline: (data: any) =>
      request<any>("/blogs/outline", {
        method: "POST",
        body: JSON.stringify(data),
        timeoutMs: 120000,
      }),
    generateImage: (id: string, data?: any) =>
      request<any>(`/blogs/${encodeURIComponent(id)}/image`, {
        method: "POST",
        body: JSON.stringify(data || {}),
        timeoutMs: 180000,
      }),
  },

  blogImport: {
    listFiles: (contentDir?: string) =>
      request<any>(`/blogs/import/files${queryString({ content_dir: contentDir })}`, { retries: 1 }),
    import: (files?: string[], contentDir?: string) =>
      request<any>("/blogs/import", {
        method: "POST",
        body: JSON.stringify({ files, content_dir: contentDir || "" }),
        timeoutMs: 90000,
      }),
    preview: (files: File[]) => {
      const form = new FormData()
      files.forEach((file) => form.append("files", file, file.name))
      return request<any>("/blogs/import/preview", {
        method: "POST",
        body: form,
        timeoutMs: 60000,
      })
    },
    upload: (files: File[]) => {
      const form = new FormData()
      files.forEach((file) => form.append("files", file, file.name))
      return request<any>("/blogs/import/upload", {
        method: "POST",
        body: form,
        timeoutMs: 120000,
      })
    },
  },

  blogSchedule: {
    list: (params?: { status?: string; blog_id?: string; limit?: number }) =>
      request<any>(`/blogs/schedule${queryString(params || {})}`, { retries: 1 }),
    create: (data: { blog_id: string; scheduled_at: string; timezone?: string; idempotency_key?: string }) =>
      request<any>("/blogs/schedule", { method: "POST", body: JSON.stringify(data) }),
    cancel: (scheduleId: string) =>
      request<any>(`/blogs/schedule/${encodeURIComponent(scheduleId)}/cancel`, { method: "POST" }),
    reschedule: (scheduleId: string, data: { scheduled_at: string; timezone?: string }) =>
      request<any>(`/blogs/schedule/${encodeURIComponent(scheduleId)}/reschedule`, {
        method: "POST",
        body: JSON.stringify(data),
      }),
    retry: (scheduleId: string, runNow = true) =>
      request<any>(`/blogs/schedule/${encodeURIComponent(scheduleId)}/retry`, {
        method: "POST",
        body: JSON.stringify({ run_now: runNow }),
        timeoutMs: 120000,
      }),
    processDue: (limit = 25) =>
      request<any>("/blogs/schedule/process-due", {
        method: "POST",
        body: JSON.stringify({ limit }),
        timeoutMs: 120000,
      }),
  },

  seo: {
    researchKeywords: (data: { topic: string; explicit_primary?: string; language?: string }) =>
      request<any>("/seo/keywords", {
        method: "POST",
        body: JSON.stringify(data),
        timeoutMs: 120000,
      }),
    generateMetadata: (data: any) =>
      request<any>("/seo/metadata", {
        method: "POST",
        body: JSON.stringify(data),
        timeoutMs: 120000,
      }),
    audit: (data: any) =>
      request<any>("/seo/audit", { method: "POST", body: JSON.stringify(data) }),
    optimize: (data: any) =>
      request<any>("/seo/optimize", {
        method: "POST",
        body: JSON.stringify(data),
        timeoutMs: 120000,
      }),
    capabilities: () => request<any>("/seo", { retries: 1 }),
  },

  social: {
    listAccounts: (platform?: string, refresh = false) =>
      request<any>(`/social${queryString({ platform, refresh: refresh || undefined })}`, {
        retries: 1,
      }),
    status: () => request<any>("/social/status", { retries: 1 }),
    startConnection: (platform: string, accountType = "person") =>
      request<any>(`/social/connect/${encodeURIComponent(platform)}`, {
        method: "POST",
        body: JSON.stringify({ account_type: accountType }),
      }),
    completeConnection: (
      platform: string,
      payload: { code: string; state: string; external_id?: string }
    ) =>
      request<any>(`/social/complete/${encodeURIComponent(platform)}`, {
        method: "POST",
        body: JSON.stringify({
          code: payload.code,
          state: payload.state,
          external_id: payload.external_id || "",
        }),
        timeoutMs: 60000,
      }),
    disconnect: (accountId: string) =>
      request<any>(`/social/disconnect/${encodeURIComponent(accountId)}`, { method: "POST" }),
    getCapabilities: () => request<any>("/social/capabilities", { retries: 1 }),
    generate: (data: {
      platform: string
      topic?: string
      account_id?: string
      source_blog_id?: string
      tone?: string
      language?: string
    }) =>
      request<any>("/social/generate", {
        method: "POST",
        body: JSON.stringify(data),
        timeoutMs: 120000,
      }),
    preview: (draft: any) =>
      request<any>("/social/preview", { method: "POST", body: JSON.stringify({ draft }) }),
    publish: (accountId: string, draft: any, idempotencyKey?: string) =>
      request<any>(`/social/${encodeURIComponent(accountId)}/publish`, {
        method: "POST",
        body: JSON.stringify({ draft, idempotency_key: idempotencyKey || "" }),
        timeoutMs: 120000,
      }),
    listPosts: (params?: { platform?: string; status?: string; limit?: number }) =>
      request<any>(`/social/posts${queryString(params || {})}`, { retries: 1 }),
    failures: (limit = 100) =>
      request<any>(`/social/posts${queryString({ status: "failed", limit })}`, { retries: 1 }),
    diagnostic: () => request<any>("/social/diagnostic", { retries: 1 }),
  },

  scheduledPosts: {
    list: (params?: { platform?: string; status?: string; limit?: number }) =>
      request<any>(`/scheduled-posts${queryString(params || {})}`, { retries: 1 }),
    calendar: (params?: { kind?: string; status?: string; limit?: number }) =>
      request<any>(`/scheduled-posts/calendar${queryString(params || {})}`, { retries: 1 }),
    processDue: (limit = 25) =>
      request<any>("/scheduled-posts/process-due", {
        method: "POST",
        body: JSON.stringify({ limit }),
        timeoutMs: 180000,
      }),
    cancel: (postId: string) =>
      request<any>(`/scheduled-posts/${encodeURIComponent(postId)}/cancel`, { method: "POST" }),
    retry: (postId: string) =>
      request<any>(`/scheduled-posts/${encodeURIComponent(postId)}/retry`, {
        method: "POST",
        timeoutMs: 120000,
      }),
    reschedule: (postId: string, data: { scheduled_at: string; timezone?: string }) =>
      request<any>(`/scheduled-posts/${encodeURIComponent(postId)}/reschedule`, {
        method: "POST",
        body: JSON.stringify(data),
      }),
  },

  automations: {
    list: (enabled?: boolean) =>
      request<any>(`/automations${queryString({ enabled })}`, { retries: 1 }),
    get: (id: string) => request<any>(`/automations/${encodeURIComponent(id)}`, { retries: 1 }),
    create: (data: any) =>
      request<any>("/automations", { method: "POST", body: JSON.stringify(data) }),
    update: (id: string, data: any) =>
      request<any>(`/automations/${encodeURIComponent(id)}`, {
        method: "PUT",
        body: JSON.stringify(data),
      }),
    remove: (id: string) =>
      request<any>(`/automations/${encodeURIComponent(id)}`, { method: "DELETE" }),
    setEnabled: (id: string, enabled: boolean) =>
      request<any>(`/automations/${encodeURIComponent(id)}/enable`, {
        method: "POST",
        body: JSON.stringify({ enabled }),
      }),
    run: (id: string) =>
      request<any>(`/automations/${encodeURIComponent(id)}/run`, {
        method: "POST",
        timeoutMs: 180000,
      }),
    listRuns: (automationId?: string, limit = 20) =>
      request<any>(
        `/automations/runs${queryString({ automation_id: automationId, limit })}`,
        { retries: 1 }
      ),
  },

  autopilot: {
    status: () => request<any>("/autopilot/status", { retries: 1 }),
    startRun: (idempotencyKey?: string) =>
      request<any>("/autopilot/runs", {
        method: "POST",
        body: JSON.stringify({ idempotency_key: idempotencyKey || "" }),
        timeoutMs: 60000,
      }),
    listRuns: (limit = 20) =>
      request<any>(`/autopilot/runs${queryString({ limit })}`, { retries: 1 }),
    getRun: (runId: string) =>
      request<any>(`/autopilot/runs/${encodeURIComponent(runId)}`, { retries: 1 }),
    retryRun: (runId: string) =>
      request<any>(`/autopilot/runs/${encodeURIComponent(runId)}/retry`, {
        method: "POST",
        timeoutMs: 60000,
      }),
    listCampaigns: (params?: { status?: string; limit?: number } | number) => {
      const query = typeof params === "number" ? { limit: params } : params || {}
      return request<any>(`/autopilot/campaigns${queryString(query)}`, { retries: 1 })
    },
    getCampaign: (campaignId: string) =>
      request<any>(`/autopilot/campaigns/${encodeURIComponent(campaignId)}`, { retries: 1 }),
    createCampaign: (data: any) =>
      request<any>("/autopilot/campaigns", {
        method: "POST",
        body: JSON.stringify(data),
        timeoutMs: 300000,
      }),
    pauseCampaign: (campaignId: string) =>
      request<any>(`/autopilot/campaigns/${encodeURIComponent(campaignId)}/pause`, {
        method: "POST",
      }),
    resumeCampaign: (campaignId: string) =>
      request<any>(`/autopilot/campaigns/${encodeURIComponent(campaignId)}/resume`, {
        method: "POST",
      }),
    cancelCampaign: (campaignId: string) =>
      request<any>(`/autopilot/campaigns/${encodeURIComponent(campaignId)}/cancel`, {
        method: "POST",
      }),
    retryFailed: (campaignId: string) =>
      request<any>(`/autopilot/campaigns/${encodeURIComponent(campaignId)}/retry-failed`, {
        method: "POST",
      }),
    retryFailedPost: (campaignId: string, postId: string) =>
      request<any>(
        `/autopilot/campaigns/${encodeURIComponent(campaignId)}/posts/${encodeURIComponent(postId)}/retry`,
        { method: "POST" }
      ),
    approvePost: (campaignId: string, postId: string) =>
      request<any>(
        `/autopilot/campaigns/${encodeURIComponent(campaignId)}/posts/${encodeURIComponent(postId)}/approve`,
        { method: "POST", timeoutMs: 120000 }
      ),
    processDue: (limit = 25) =>
      request<any>("/autopilot/process-due", {
        method: "POST",
        body: JSON.stringify({ limit }),
        timeoutMs: 180000,
      }),
  },


  analytics: {
    overview: () => request<any>("/analytics/overview", { retries: 1, timeoutMs: 60000 }),
    postMetrics: (postId: string) =>
      request<any>(`/analytics/post/${encodeURIComponent(postId)}`, {
        method: "POST",
        timeoutMs: 60000,
      }),
    accountMetrics: (accountId: string) =>
      request<any>(`/analytics/account/${encodeURIComponent(accountId)}`, {
        method: "POST",
        timeoutMs: 60000,
      }),
    performanceSummary: (postId: string, includeInsights = false) =>
      request<any>(`/analytics/summary/${encodeURIComponent(postId)}`, {
        method: "POST",
        body: JSON.stringify({ include_insights: includeInsights }),
        timeoutMs: 120000,
      }),
  },


  settings: {
    overview: () => request<any>("/settings", { retries: 1 }),
    aiStatus: () => request<any>("/settings/ai", { retries: 1 }),
    cmsStatus: () => request<any>("/settings/cms", { retries: 1 }),
    socialStatus: () => request<any>("/settings/social", { retries: 1 }),
    integrationsStatus: () => request<any>("/settings/integrations", { retries: 1 }),
    managed: () => request<any>("/settings/managed", { retries: 1 }),
    updateManaged: (data: {
      settings?: Record<string, any>
      reset?: string[]
    }) =>
      request<any>("/settings/managed", {
        method: "PUT",
        body: JSON.stringify(data),
        timeoutMs: 60000,
      }),
    testConnection: (data: {
      target: "ai" | "image" | "cms" | "social"
      platform?: string
      overrides?: Record<string, any>
    }) =>
      request<any>("/settings/test-connection", {
        method: "POST",
        body: JSON.stringify(data),
        timeoutMs: 60000,
      }),
    refreshModels: (data: {
      provider: string
      target: "ai" | "image"
    }) =>
      request<any>("/settings/refresh-models", {
        method: "POST",
        body: JSON.stringify(data),
        timeoutMs: 60000,
      }),
    connections: () => request<any>("/settings/connections", { retries: 1 }),
  },

  seoOptimizer: {
    listBlogs: (params?: {
      status?: string
      q?: string
      limit?: number
      offset?: number
    }) =>
      request<any>(`/seo-optimizer/blogs${queryString(params || {})}`, {
        retries: 1,
      }),
    getBlog: (blogId: string) =>
      request<any>(`/seo-optimizer/blogs/${encodeURIComponent(blogId)}`, {
        retries: 1,
      }),
    auditBlog: (blogId: string) =>
      request<any>(`/seo-optimizer/blogs/${encodeURIComponent(blogId)}/audit`, {
        method: "POST",
        timeoutMs: 60000,
      }),
    bulkAudit: (blogIds: string[]) =>
      request<any>("/seo-optimizer/blogs/bulk-audit", {
        method: "POST",
        body: JSON.stringify({ blog_ids: blogIds }),
        timeoutMs: 120000,
      }),
    optimizeBlog: (
      blogId: string,
      data?: { background?: boolean; focus_keyword?: string; idempotency_key?: string }
    ) =>
      request<any>(`/seo-optimizer/blogs/${encodeURIComponent(blogId)}/optimize`, {
        method: "POST",
        body: JSON.stringify(data || { background: true }),
        timeoutMs: 600000,
      }),
    bulkOptimize: (data: {
      blog_ids: string[]
      focus_keyword?: string
      idempotency_key?: string
    }) =>
      request<any>("/seo-optimizer/blogs/bulk-optimize", {
        method: "POST",
        body: JSON.stringify(data),
        timeoutMs: 120000,
      }),
    listRecords: (params?: { blog_id?: string; status?: string; limit?: number }) =>
      request<any>(`/seo-optimizer/records${queryString(params || {})}`, {
        retries: 1,
      }),
    getRecord: (recordId: string) =>
      request<any>(`/seo-optimizer/records/${encodeURIComponent(recordId)}`, {
        retries: 1,
      }),
    retryRecord: (recordId: string) =>
      request<any>(
        `/seo-optimizer/records/${encodeURIComponent(recordId)}/retry`,
        { method: "POST", timeoutMs: 60000 }
      ),
    retryFailed: () =>
      request<any>("/seo-optimizer/records/retry-failed", {
        method: "POST",
        timeoutMs: 60000,
      }),
    saveRecord: (
      recordId: string,
      data: {
        target: "new_draft" | "update_existing"
        confirm?: boolean
        idempotency_key?: string
      }
    ) =>
      request<any>(`/seo-optimizer/records/${encodeURIComponent(recordId)}/save`, {
        method: "POST",
        body: JSON.stringify(data),
        timeoutMs: 120000,
      }),
  },
}
