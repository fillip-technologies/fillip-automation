import React, { useCallback, useEffect, useMemo, useState } from "react"
import { Link } from "react-router-dom"
import {
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  ExternalLink,
  Globe,
  Image as ImageIcon,
  Link2,
  RefreshCw,
  RotateCcw,
  Save,
  Settings as SettingsIcon,
  Share2,
  Sparkles,
  Unlink,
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
  ErrorState,
  LoadingState,
  PageHeader,
} from "../components/Feedback"
import { api, errorMessage } from "../lib/api"
import {
  formatInTimezone,
  platformLabel,
  summarizeValidationError,
} from "../lib/utils"

type GroupId =
  | "content"
  | "ai"
  | "image"
  | "cms"
  | "social"
  | "automation"
type FieldType = "text" | "number" | "select" | "checkbox"

interface FieldDef {
  key: string
  label: string
  type: FieldType
  optionsKey?: string
  modelProvider?: string
  options?: { value: string; label: string }[]
  helper?: string
  placeholder?: string
}

interface GroupDef {
  id: GroupId
  label: string
  description: string
  fields: FieldDef[]
}

const GROUPS: GroupDef[] = [
  {
    id: "content",
    label: "Content & SEO",
    description:
      "Default language and company profile used as context for blog generation, SEO optimization and AI Autopilot. Company names, descriptions and categories are never invented by the AI.",
    fields: [
      {
        key: "default_language",
        label: "Default content language",
        type: "text",
        placeholder: "en",
        helper: "Language code used for generated content and metadata.",
      },
      {
        key: "company_name",
        label: "Company name",
        type: "text",
      },
      {
        key: "company_author_name",
        label: "Default author name",
        type: "text",
      },
      {
        key: "company_website",
        label: "Company website",
        type: "text",
        placeholder: "https://example.com",
      },
      {
        key: "company_categories",
        label: "Company categories",
        type: "text",
        helper: "Comma-separated categories used for topic and SEO context.",
      },
      {
        key: "company_description",
        label: "Company description",
        type: "text",
        helper:
          "Short factual description used as brand context; avoid unverifiable claims.",
      },
    ],
  },
  {
    id: "ai",
    label: "AI writing",
    description:
      "Choose the single AI provider used for blog generation, autopilot and SEO optimization. Only providers and models configured in the server environment are offered. There is no silent fallback to another provider.",
    fields: [
      {
        key: "ai_provider",
        label: "AI provider",
        type: "text",
        optionsKey: "ai_providers",
        helper:
          "Only the selected provider is used. If its credentials are missing, actions fail with a clear configuration error.",
      },
      {
        key: "anthropic_model",
        label: "Claude model",
        type: "text",
        optionsKey: "ai_models",
        modelProvider: "claude",
      },
      {
        key: "anthropic_max_tokens",
        label: "Claude max output tokens",
        type: "number",
      },
      {
        key: "anthropic_timeout_seconds",
        label: "Claude timeout (seconds)",
        type: "number",
      },
      {
        key: "gemini_model",
        label: "Gemini model",
        type: "text",
        optionsKey: "ai_models",
        modelProvider: "gemini",
      },
      {
        key: "gemini_timeout_seconds",
        label: "Gemini timeout (seconds)",
        type: "number",
      },
      {
        key: "ollama_model",
        label: "Ollama model",
        type: "text",
        optionsKey: "ai_models",
        modelProvider: "ollama",
      },
      {
        key: "ollama_timeout_seconds",
        label: "Ollama timeout (seconds)",
        type: "number",
      },
    ],
  },
  {
    id: "image",
    label: "Featured images",
    description:
      "Optional featured image generation. Leave the provider as None to skip images. Image provider credentials and endpoint URLs are configured only in the server environment.",
    fields: [
      {
        key: "image_provider",
        label: "Image provider",
        type: "text",
        optionsKey: "image_providers",
      },
      {
        key: "openai_image_model",
        label: "OpenAI image model",
        type: "text",
        optionsKey: "image_models",
      },
      {
        key: "openai_image_size",
        label: "OpenAI image size",
        type: "text",
        placeholder: "Leave empty for default (for example 1024x1024)",
      },
      {
        key: "image_timeout_seconds",
        label: "Image timeout (seconds)",
        type: "number",
      },
      {
        key: "image_max_bytes",
        label: "Maximum image size (bytes)",
        type: "number",
      },
    ],
  },
  {
    id: "cms",
    label: "Website CMS",
    description:
      "Where generated, autopilot and optimized blogs are stored. CMS mode, base URL and API key are configured only in the server environment. CMS client changes require a backend restart.",
    fields: [
      {
        key: "fillip_cms_timeout_seconds",
        label: "CMS request timeout (seconds)",
        type: "number",
      },
      {
        key: "fillip_cms_max_retries",
        label: "CMS rate-limit retries",
        type: "number",
      },
    ],
  },
  {
    id: "social",
    label: "Social platforms",
    description:
      "OAuth app credentials for LinkedIn, Facebook/Instagram (Meta), X and YouTube are configured only in the server environment. Connect or disconnect accounts in the Connections section below.",
    fields: [],
  },
  {
    id: "automation",
    label: "Autopilot & automation",
    description:
      "Defaults for AI Autopilot campaigns, scheduler timezone and retry behavior.",
    fields: [
      {
        key: "autopilot_enabled",
        label: "Enable AI Autopilot",
        type: "checkbox",
        helper: "Master switch for one-click publishing and AI content campaigns.",
      },
      {
        key: "autopilot_default_mode",
        label: "Default campaign mode",
        type: "text",
        optionsKey: "campaign_modes",
        helper:
          "Review First saves generated posts as drafts for approval; Auto Publish publishes on schedule.",
      },
      {
        key: "autopilot_default_frequency",
        label: "Default campaign frequency",
        type: "text",
        optionsKey: "frequencies",
      },
      {
        key: "autopilot_default_time",
        label: "Default publishing time",
        type: "text",
        placeholder: "09:00",
        helper: "24-hour HH:MM in the selected timezone.",
      },
      {
        key: "scheduler_timezone",
        label: "Default timezone",
        type: "text",
        optionsKey: "timezones",
      },
      {
        key: "autopilot_max_campaign_posts",
        label: "Maximum posts per campaign",
        type: "number",
      },
      {
        key: "autopilot_batch_size",
        label: "Autopilot posts processed per cycle",
        type: "number",
      },
      {
        key: "automation_poll_seconds",
        label: "Background polling interval (seconds)",
        type: "number",
        helper: "0 turns background polling off (manual / external scheduler only).",
      },
      {
        key: "automation_max_attempts",
        label: "Maximum retry attempts",
        type: "number",
      },
      {
        key: "blog_schedule_retry_base_seconds",
        label: "Retry base delay (seconds)",
        type: "number",
      },
      {
        key: "blog_schedule_retry_max_seconds",
        label: "Retry maximum delay (seconds)",
        type: "number",
      },
    ],
  },
]

const ALL_FIELDS: FieldDef[] = GROUPS.flatMap((group) => group.fields)
const FIELD_BY_KEY: Record<string, FieldDef> = Object.fromEntries(
  ALL_FIELDS.map((field) => [field.key, field])
)
const PLATFORMS = ["linkedin", "facebook", "instagram", "x", "youtube"]
const ACCOUNT_TYPES = [
  { value: "person", label: "Person / Profile" },
  { value: "page", label: "Page / Business" },
  { value: "channel", label: "Channel" },
]

function labelForKey(key: string): string {
  return FIELD_BY_KEY[key]?.label || key
}

function valuesDiffer(left: any, right: any, isNumber?: boolean): boolean {
  if (isNumber) {
    if (left === "" || left === null || left === undefined) return true
    if (right === null || right === undefined) return true
    return Number(left) !== Number(right)
  }
  return left !== right
}

function displayValue(value: any): React.ReactNode {
  if (value === "" || value === undefined || value === null) {
    return <span className="text-fillip-purple-400">Not set</span>
  }
  return String(value)
}

function ConfiguredBadge({ configured }: { configured: boolean }) {
  return (
    <Badge variant={configured ? "success" : "warning"}>
      {configured ? "Configured" : "Not configured"}
    </Badge>
  )
}

function InfoRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-1 py-2 border-b border-border last:border-b-0">
      <span className="text-sm text-fillip-purple-600">{label}</span>
      <span className="text-sm font-medium text-fillip-purple-900 break-all sm:text-right">
        {children}
      </span>
    </div>
  )
}

export default function SettingsPage() {
  const [data, setData] = useState<any>(null)
  const [managed, setManaged] = useState<any>(null)
  const [connections, setConnections] = useState<any>(null)
  const [form, setForm] = useState<Record<string, any>>({})
  const [activeTab, setActiveTab] = useState<GroupId>("ai")
  const [testResults, setTestResults] = useState<Record<string, any>>({})
  const [testingTarget, setTestingTarget] = useState("")
  const [refreshingModels, setRefreshingModels] = useState("")
  const [discoveredModels, setDiscoveredModels] = useState<Record<string, string[]>>(
    {}
  )
  const [saving, setSaving] = useState(false)
  const [resetting, setResetting] = useState(false)

  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [advancedOpen, setAdvancedOpen] = useState(false)
  const [resetOpen, setResetOpen] = useState(false)

  // Existing OAuth connection flow (mirrors the Social page).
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

  const loadConnections = useCallback(async () => {
    try {
      const result = await api.settings.connections()
      setConnections(result)
    } catch {
      // Connection status is auxiliary; keep the last known view.
    }
  }, [])

  const refreshAux = useCallback(async () => {
    const [overviewResult, connectionsResult] = await Promise.allSettled([
      api.settings.overview(),
      api.settings.connections(),
    ])
    if (overviewResult.status === "fulfilled") setData(overviewResult.value)
    if (connectionsResult.status === "fulfilled") setConnections(connectionsResult.value)
  }, [])

  const load = useCallback(async () => {
    try {
      setLoading(true)
      setError(null)
      const [overviewResult, managedResult, connectionsResult] =
        await Promise.allSettled([
          api.settings.overview(),
          api.settings.managed(),
          api.settings.connections(),
        ])
      if (overviewResult.status === "fulfilled") {
        setData(overviewResult.value)
      } else {
        setError(errorMessage(overviewResult.reason))
      }
      if (managedResult.status === "fulfilled") {
        const nextManaged = managedResult.value
        setManaged(nextManaged)
        setForm({ ...(nextManaged.values || {}) })
      } else {
        setError((previous) => previous || errorMessage(managedResult.reason))
      }
      if (connectionsResult.status === "fulfilled") {
        setConnections(connectionsResult.value)
      }
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const dirtySettingKeys = useMemo(() => {
    if (!managed) return []
    return ALL_FIELDS.filter((field) =>
      valuesDiffer(
        form[field.key],
        managed.values?.[field.key],
        field.type === "number"
      )
    ).map((field) => field.key)
  }, [form, managed])

  const hasChanges = dirtySettingKeys.length > 0

  const dashboardOverrideKeys = useMemo(() => {
    if (!managed) return []
    return ALL_FIELDS.filter(
      (field) => managed.sources?.[field.key] === "dashboard"
    ).map((field) => field.key)
  }, [managed])

  function applyManagedResponse(response: any) {
    const updated = response?.managed
    if (!updated) return
    setManaged(updated)
    setForm({ ...(updated.values || {}) })
  }

  function discardChanges() {
    if (!managed) return
    setForm({ ...(managed.values || {}) })
    setNotice(null)
  }

  async function handleSave() {
    if (!managed || saving || !hasChanges) return
    const settings: Record<string, any> = {}
    for (const field of ALL_FIELDS) {
      if (
        valuesDiffer(
          form[field.key],
          managed.values?.[field.key],
          field.type === "number"
        )
      ) {
        settings[field.key] = form[field.key]
      }
    }
    if (Object.keys(settings).length === 0) {
      setNotice("No changes to save.")
      return
    }
    try {
      setSaving(true)
      setError(null)
      setNotice(null)
      const response = await api.settings.updateManaged({ settings })
      applyManagedResponse(response)
      const applied: string[] = response?.applied || []
      const restart: string[] = response?.restart_required || []
      const parts: string[] = ["Settings saved."]
      if (applied.length > 0) {
        parts.push(
          `Applied immediately: ${applied.map(labelForKey).join(", ")}.`
        )
      }
      if (restart.length > 0) {
        parts.push(
          `Restart the backend to apply: ${restart.map(labelForKey).join(", ")}.`
        )
      }
      setNotice(parts.join(" "))
      await refreshAux()
    } catch (err) {
      const details = (err as any)?.details
      const validation = summarizeValidationError(details)
      setError(
        validation.length > 0
          ? `${errorMessage(err)} (${validation.join("; ")})`
          : errorMessage(err)
      )
    } finally {
      setSaving(false)
    }
  }

  async function handleResetAll() {
    if (!managed || resetting || dashboardOverrideKeys.length === 0) return
    try {
      setResetting(true)
      setError(null)
      setNotice(null)
      const response = await api.settings.updateManaged({
        reset: dashboardOverrideKeys,
      })
      applyManagedResponse(response)
      setResetOpen(false)
      setNotice(
        `Cleared ${dashboardOverrideKeys.length} dashboard override(s). Environment/.env defaults apply again.`
      )
      await refreshAux()
    } catch (err) {
      setError(errorMessage(err))
      setResetOpen(false)
    } finally {
      setResetting(false)
    }
  }

  async function handleTest(target: GroupId) {
    if (testingTarget) return
    const group = GROUPS.find((item) => item.id === target)
    if (!group || target === "automation") return
    const overrides: Record<string, any> = {}
    for (const field of group.fields) {
      overrides[field.key] = form[field.key]
    }
    try {
      setTestingTarget(target)
      setError(null)
      setTestResults((previous) => ({ ...previous, [target]: undefined }))
      const result = await api.settings.testConnection({
        target: target as "ai" | "image" | "cms" | "social",
        overrides,
      })
      setTestResults((previous) => ({ ...previous, [target]: result }))
    } catch (err) {
      setTestResults((previous) => ({
        ...previous,
        [target]: {
          ok: false,
          message: errorMessage(err),
          checked_at: "",
          duration_ms: 0,
        },
      }))
    } finally {
      setTestingTarget("")
    }
  }

  async function handleRefreshModels(
    provider: string,
    target: "ai" | "image"
  ) {
    const key = `${target}:${provider}`
    if (refreshingModels === key) return
    setRefreshingModels(key)
    try {
      const result = await api.settings.refreshModels({ provider, target })
      const models: string[] = Array.isArray(result?.models) ? result.models : []
      setDiscoveredModels((previous) => ({ ...previous, [key]: models }))
      setNotice(
        result?.message
          ? `${provider} models: ${result.message}`
          : `Refreshed ${provider} models.`
      )
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setRefreshingModels("")
    }
  }

  async function handleStartConnect(platformOverride?: string) {
    if (connecting) return
    const platform = platformOverride || connectPlatform
    const type = platformOverride
      ? platform === "youtube"
        ? "channel"
        : "person"
      : connectType
    try {
      setConnecting(true)
      setConnectError(null)
      setConnectPlatform(platform)
      const started = await api.social.startConnection(platform, type)
      setConnectionData(started)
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
      setNotice(`${platformLabel(connectionData.platform)} account connected.`)
      setConnectionData(null)
      setCompleteCode("")
      setCompleteExternalId("")
      await loadConnections()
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
      setError(null)
      await api.social.disconnect(disconnectTarget.id)
      setNotice(`${disconnectTarget.display_name} disconnected.`)
      setDisconnectTarget(null)
      await loadConnections()
    } catch (err) {
      setError(errorMessage(err))
      setDisconnectTarget(null)
    } finally {
      setDisconnecting(false)
    }
  }

  if (loading && !data && !managed) {
    return (
      <div>
        <PageHeader
          title="Settings"
          description="Manage AI, images, CMS, social, autopilot and scheduler settings."
        />
        <LoadingState label="Loading settings..." />
      </div>
    )
  }

  if (error && !data && !managed) {
    return (
      <div>
        <PageHeader title="Settings" />
        <ErrorState message={error} onRetry={load} />
      </div>
    )
  }

  if (!data && !managed) return null

  const ai = data?.ai || {}
  const image = data?.image || {}
  const cms = data?.cms || {}
  const social = data?.social || {}
  const automation = data?.automation || {}
  const advanced = data?.advanced || {}
  const warnings: string[] = data?.startup_warnings || []
  const platformConfigured = social.platforms_configured || {}
  const redirectUris = social.redirect_uris || {}
  const activeGroup = GROUPS.find((group) => group.id === activeTab) || GROUPS[0]
  const limits = managed?.limits || {}
  const pendingRestart: string[] = managed?.pending_restart || []
  const socialConnections = connections?.social || {}
  const socialPlatforms = socialConnections.platforms || {}

  return (
    <div className="space-y-5">
      <PageHeader
        title="Settings"
        description="Manage non-secret AI, image, CMS, autopilot and scheduler preferences. API keys, tokens and all credentials are configured only in the server environment."
        actions={
          <Button variant="outline" size="sm" onClick={load} loading={loading}>
            <RefreshCw className="w-4 h-4 mr-1" />
            Refresh
          </Button>
        }
      />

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

      <Alert variant="info" title="How settings work">
        The server <code>.env</code> file and deployment environment variables
        are the only place credentials can be configured. This dashboard stores
        and edits non-secret preferences only; it never edits, adds, replaces or
        deletes API keys, OAuth secrets, tokens or encryption keys, and{" "}
        <code>.env</code> is never modified. Provider and model choices are
        limited to providers configured on the server. AI, image, autopilot and
        retry changes apply immediately; CMS client changes are saved and apply
        after a backend restart.
      </Alert>

      {data?.ai && data.ai.configured === false && (
        <Alert variant="warning" title="AI provider not configured">
          {data.ai.message ||
            "Provider not configured. Contact your system administrator."}
        </Alert>
      )}

      {warnings.length > 0 && (
        <Alert variant="warning" title="Configuration warnings">
          <ul className="list-disc pl-4 space-y-1">
            {warnings.map((warning, index) => (
              <li key={index}>{warning}</li>
            ))}
          </ul>
        </Alert>
      )}

      {managed && (
        <Card>
          <CardHeader>
            <div className="flex flex-col lg:flex-row lg:items-start lg:justify-between gap-3">
              <div>
                <CardTitle className="flex items-center gap-2">
                  <SettingsIcon className="w-5 h-5 text-fillip-purple-600" />
                  Managed settings
                </CardTitle>
                <CardDescription>
                  Edit non-secret preferences only. API keys, tokens, OAuth
                  secrets and provider URLs are configured exclusively in the
                  server <code>.env</code> / environment. Fields marked
                  &quot;Needs restart&quot; are validated and saved now but only
                  take effect after the backend restarts.{" "}
                  <Badge variant="info">Dashboard override</Badge> means the
                  value comes from this dashboard instead of <code>.env</code>.
                </CardDescription>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={discardChanges}
                  disabled={!hasChanges || saving}
                >
                  <RotateCcw className="w-4 h-4 mr-1" />
                  Discard
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setResetOpen(true)}
                  disabled={dashboardOverrideKeys.length === 0 || saving}
                >
                  Reset overrides ({dashboardOverrideKeys.length})
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  onClick={handleSave}
                  loading={saving}
                  disabled={!hasChanges || saving}
                >
                  <Save className="w-4 h-4 mr-1" />
                  Save changes
                </Button>
              </div>
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            {pendingRestart.length > 0 && (
              <Alert variant="warning" title="Backend restart required">
                Saved changes are pending a restart for:{" "}
                {pendingRestart.map(labelForKey).join(", ")}. Until the backend
                restarts, the current in-memory connections are still used.
              </Alert>
            )}

            <div
              role="tablist"
              aria-label="Settings sections"
              className="flex flex-wrap gap-1 border-b border-border pb-2"
            >
              {GROUPS.map((group) => (
                <button
                  key={group.id}
                  type="button"
                  role="tab"
                  aria-selected={activeTab === group.id}
                  onClick={() => setActiveTab(group.id)}
                  className={`rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${activeTab === group.id
                    ? "bg-fillip-purple-100 text-fillip-purple-800"
                    : "text-fillip-purple-600 hover:bg-fillip-purple-50"
                    }`}
                >
                  {group.label}
                </button>
              ))}
            </div>

            <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-2">
              <div>
                <p className="text-sm font-medium text-fillip-purple-800">
                  {activeGroup.label}
                </p>
                <p className="text-xs text-fillip-purple-500 mt-0.5 max-w-3xl">
                  {activeGroup.description}
                </p>
              </div>
              {activeGroup.id !== "automation" && activeGroup.id !== "content" && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => handleTest(activeGroup.id)}
                  loading={testingTarget === activeGroup.id}
                  disabled={Boolean(testingTarget)}
                >
                  <CheckCircle2 className="w-4 h-4 mr-1" />
                  Test connection
                </Button>
              )}
            </div>

            {testResults[activeGroup.id] && (
              <Alert
                variant={testResults[activeGroup.id].ok ? "success" : "error"}
                title={
                  testResults[activeGroup.id].ok
                    ? "Connection test passed"
                    : "Connection test failed"
                }
                onDismiss={() =>
                  setTestResults((previous) => ({
                    ...previous,
                    [activeGroup.id]: undefined,
                  }))
                }
              >
                <p>{testResults[activeGroup.id].message}</p>
                {testResults[activeGroup.id].checked_at && (
                  <p className="text-xs opacity-80 mt-0.5">
                    Checked {formatInTimezone(testResults[activeGroup.id].checked_at)} (
                    {testResults[activeGroup.id].duration_ms} ms)
                  </p>
                )}
              </Alert>
            )}

            {activeGroup.id === "automation" && managed.options && (
              <Alert variant="info" title="Automatic SEO maintenance">
                {managed.options.seo_maintenance_note ||
                  "Automatic SEO maintenance is not implemented."}{" "}
                <Link to="/seo-optimizer" className="underline">
                  Open AI SEO Optimizer
                </Link>
              </Alert>
            )}

            {activeGroup.id === "social" && (
              <Alert variant="info" title="Social app credentials are environment-managed">
                LinkedIn, Meta, X and YouTube client IDs, client secrets and
                redirect URIs are configured only in the server <code>.env</code>{" "}
                file. Use the Connections &amp; accounts section below to connect
                or disconnect accounts; tokens are never displayed.
              </Alert>
            )}

            {activeGroup.fields.length === 0 ? (
              <p className="text-sm text-fillip-purple-500">
                There are no dashboard-editable preferences in this section.
                Connection and credential status is shown below and in the
                environment variable reference.
              </p>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {activeGroup.fields.map((field) => {
                  const source = managed.sources?.[field.key] || "env"
                  const applies = managed.apply?.[field.key] || "immediate"
                  const limit = limits[field.key]
                  const rawOptions =
                    field.options ||
                    (field.optionsKey === "ai_models"
                      ? managed.options?.ai_models?.[
                      field.modelProvider || String(form.ai_provider || "")
                      ] || []
                      : managed.options?.[field.optionsKey || ""] || [])
                  const resolvedOptions: { value: string; label: string }[] = (
                    Array.isArray(rawOptions) ? rawOptions : []
                  ).map((option: any) =>
                    typeof option === "string"
                      ? { value: option, label: option }
                      : option
                  )
                  const currentValue = String(form[field.key] ?? "")
                  if (
                    currentValue &&
                    !resolvedOptions.some(
                      (option) => String(option.value) === currentValue
                    )
                  ) {
                    resolvedOptions.push({
                      value: currentValue,
                      label: currentValue,
                    })
                  }

                  if (field.type === "checkbox") {
                    return (
                      <div
                        key={field.key}
                        className="md:col-span-2 rounded-md border border-border p-3"
                      >
                        <div className="flex items-start gap-2">
                          <input
                            id={`managed-${field.key}`}
                            type="checkbox"
                            className="mt-1"
                            checked={Boolean(form[field.key])}
                            onChange={(event) =>
                              setForm((previous) => ({
                                ...previous,
                                [field.key]: event.target.checked,
                              }))
                            }
                          />
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-2">
                              <label
                                htmlFor={`managed-${field.key}`}
                                className="text-sm font-medium text-fillip-purple-800"
                              >
                                {field.label}
                              </label>
                              {source === "dashboard" && (
                                <Badge variant="info">Dashboard override</Badge>
                              )}
                              {applies === "restart" && (
                                <Badge variant="warning">Needs restart</Badge>
                              )}
                            </div>
                            {field.helper && (
                              <p className="text-xs text-fillip-purple-500 mt-1">
                                {field.helper}
                              </p>
                            )}
                          </div>
                        </div>
                      </div>
                    )
                  }

                  return (
                    <div key={field.key} className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <label
                          htmlFor={`managed-${field.key}`}
                          className="text-sm font-medium text-fillip-purple-700"
                        >
                          {field.label}
                        </label>
                        {source === "dashboard" && (
                          <Badge variant="info">Dashboard override</Badge>
                        )}
                        {applies === "restart" && (
                          <Badge variant="warning">Needs restart</Badge>
                        )}
                      </div>

                      {field.type === "select" ? (
                        <>
                          <Select
                            id={`managed-${field.key}`}
                            aria-label={field.label}
                            options={resolvedOptions}
                            value={String(form[field.key] ?? "")}
                            onChange={(event) =>
                              setForm((previous) => ({
                                ...previous,
                                [field.key]: event.target.value,
                              }))
                            }
                          />
                          {field.helper && (
                            <p className="text-xs text-fillip-purple-500">
                              {field.helper}
                            </p>
                          )}
                        </>
                      ) : (
                        <div className="flex items-end gap-2">
                          {(field.optionsKey === "ai_models" ||
                            field.optionsKey === "image_models") && (
                            <>
                              <datalist id={`models-${field.key}`}>
                                {[...new Set([
                                  ...(discoveredModels[
                                    `${field.optionsKey === "ai_models"
                                      ? "ai"
                                      : "image"}:${
                                      field.modelProvider || "openai"
                                    }`
                                  ] || []),
                                  String(form[field.key] ?? ""),
                                ])].map((model) => (
                                  <option key={model} value={model} />
                                ))}
                              </datalist>
                              <Input
                                id={`managed-${field.key}`}
                                type="text"
                                list={`models-${field.key}`}
                                aria-label={field.label}
                                value={form[field.key] ?? ""}
                                placeholder={field.placeholder}
                                onChange={(event) => {
                                  const raw = event.target.value
                                  setForm((previous) => ({
                                    ...previous,
                                    [field.key]: raw,
                                  }))
                                }}
                                helperText={
                                  (field.helper ? `${field.helper} ` : "") +
                                  "Enter any valid model ID for the selected provider."
                                }
                              />
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() =>
                                  handleRefreshModels(
                                    field.modelProvider || "openai",
                                    field.optionsKey === "ai_models"
                                      ? "ai"
                                      : "image"
                                  )
                                }
                                disabled={
                                  refreshingModels ===
                                  `${field.optionsKey === "ai_models" ? "ai" : "image"}:${
                                    field.modelProvider || "openai"
                                  }`
                                }
                                title="Refresh models from provider"
                              >
                                {refreshingModels ===
                                `${field.optionsKey === "ai_models" ? "ai" : "image"}:${
                                  field.modelProvider || "openai"
                                }` ? (
                                  <RefreshCw className="w-3 h-3 animate-spin mr-1" />
                                ) : (
                                  <RefreshCw className="w-3 h-3 mr-1" />
                                )}
                                Discover
                              </Button>
                            </>
                          )}
                          {!(field.optionsKey === "ai_models" ||
                            field.optionsKey === "image_models") && (
                            <Input
                              id={`managed-${field.key}`}
                              type={field.type === "number" ? "number" : "text"}
                              step={field.type === "number" ? "any" : undefined}
                              min={
                                field.type === "number" && limit
                                  ? limit.min
                                  : undefined
                              }
                              max={
                                field.type === "number" && limit
                                  ? limit.max
                                  : undefined
                              }
                              aria-label={field.label}
                              value={form[field.key] ?? ""}
                              placeholder={field.placeholder}
                              onChange={(event) => {
                                const raw = event.target.value
                                const value =
                                  field.type === "number" && raw !== ""
                                    ? Number(raw)
                                    : raw
                                setForm((previous) => ({
                                  ...previous,
                                  [field.key]: value,
                                }))
                              }}
                              helperText={
                                (field.helper ? `${field.helper} ` : "") +
                                (limit
                                  ? `Allowed range: ${limit.min}-${limit.max}.`
                                  : "")
                              }
                            />
                          )}
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>
            )}

            <p className="text-xs text-fillip-purple-500">
              {managed.apply_explanation?.immediate}{" "}
              {managed.apply_explanation?.restart}
            </p>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Link2 className="w-5 h-5 text-fillip-purple-600" />
            Connections &amp; accounts
          </CardTitle>
          <CardDescription>
            Readable CMS and social connection status. Use the existing OAuth
            connect/disconnect flow; tokens are never displayed.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {!connections ? (
            <p className="text-sm text-fillip-purple-500">
              Connection status is unavailable. Refresh to try again.
            </p>
          ) : (
            <>
              <div className="border border-border rounded-md p-4 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-sm font-medium text-fillip-purple-800 flex items-center gap-2">
                    <Globe className="w-4 h-4 text-fillip-purple-600" />
                    Website blog (CMS)
                  </p>
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge
                      variant={connections.cms?.simulated ? "warning" : "success"}
                    >
                      {connections.cms?.mode}
                    </Badge>
                    <ConfiguredBadge
                      configured={Boolean(connections.cms?.configured)}
                    />
                    <Button
                      variant="outline"
                      size="sm"
                      loading={testingTarget === "cms"}
                      disabled={Boolean(testingTarget)}
                      onClick={() => handleTest("cms")}
                    >
                      Test connection
                    </Button>
                  </div>
                </div>
                <p className="text-sm text-fillip-purple-600">
                  {connections.cms?.message}
                </p>
                {testResults.cms && (
                  <Alert
                    variant={testResults.cms.ok ? "success" : "error"}
                    onDismiss={() =>
                      setTestResults((previous) => ({
                        ...previous,
                        cms: undefined,
                      }))
                    }
                  >
                    {testResults.cms.message}
                  </Alert>
                )}
              </div>

              <div className="border border-border rounded-md p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-sm font-medium text-fillip-purple-800 flex items-center gap-2">
                    <Share2 className="w-4 h-4 text-fillip-purple-600" />
                    Social platforms
                  </p>
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge
                      variant={
                        socialConnections.mode === "live" ? "success" : "warning"
                      }
                    >
                      {socialConnections.mode}
                    </Badge>
                    <Badge
                      variant={
                        socialConnections.token_key_configured
                          ? "success"
                          : "warning"
                      }
                    >
                      Token key{" "}
                      {socialConnections.token_key_configured
                        ? "configured"
                        : "not configured"}
                    </Badge>
                  </div>
                </div>
                {socialConnections.mode === "mock" && (
                  <p className="text-xs text-fillip-purple-500">
                    Mock mode simulates connections and publishing; no real
                    platform calls are made.
                  </p>
                )}
                {(socialConnections.warnings || []).length > 0 && (
                  <Alert variant="warning">
                    <ul className="list-disc pl-4 space-y-1">
                      {(socialConnections.warnings || []).map(
                        (warning: string, index: number) => (
                          <li key={index}>{warning}</li>
                        )
                      )}
                    </ul>
                  </Alert>
                )}
                {connectError && (
                  <Alert variant="error" onDismiss={() => setConnectError(null)}>
                    {connectError}
                  </Alert>
                )}

                <div className="space-y-2">
                  {PLATFORMS.map((platform) => {
                    const info = socialPlatforms[platform] || {}
                    const accounts: any[] = info.accounts || []
                    return (
                      <div
                        key={platform}
                        className="border border-border rounded-md p-3 space-y-2"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="text-sm font-medium text-fillip-purple-900">
                              {platformLabel(platform)}
                            </span>
                            <Badge
                              variant={info.configured ? "success" : "warning"}
                            >
                              {info.configured
                                ? "App credentials configured"
                                : "App credentials missing"}
                            </Badge>
                            <Badge
                              variant={info.connected ? "success" : "default"}
                            >
                              {info.connected
                                ? info.simulated
                                  ? "Simulated connection"
                                  : "Connected"
                                : "Not connected"}
                            </Badge>
                          </div>
                          <Button
                            variant="outline"
                            size="sm"
                            loading={
                              connecting && connectPlatform === platform
                            }
                            disabled={connecting}
                            onClick={() => handleStartConnect(platform)}
                          >
                            <Link2 className="w-3.5 h-3.5 mr-1" />
                            Connect
                          </Button>
                        </div>
                        <p className="text-xs text-fillip-purple-500">
                          {info.message}
                        </p>
                        {accounts.length > 0 && (
                          <ul className="space-y-1">
                            {accounts.map((account: any) => (
                              <li
                                key={account.id}
                                className="flex flex-wrap items-center justify-between gap-2 border border-border rounded px-2.5 py-1.5"
                              >
                                <div className="min-w-0">
                                  <p className="text-sm font-medium text-fillip-purple-900 truncate">
                                    {account.display_name || account.username || account.id}
                                  </p>
                                  <p className="text-xs text-fillip-purple-500 truncate">
                                    {account.account_type}
                                    {account.username ? ` · @${account.username}` : ""}
                                    {account.simulated ? " · simulated" : ""}
                                  </p>
                                </div>
                                <Button
                                  variant="outline"
                                  size="sm"
                                  onClick={() => setDisconnectTarget(account)}
                                >
                                  <Unlink className="w-3.5 h-3.5 mr-1" />
                                  Disconnect
                                </Button>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    )
                  })}
                </div>

                <div className="border border-dashed border-fillip-purple-300 rounded-md p-3 space-y-2">
                  <p className="text-sm font-medium text-fillip-purple-800">
                    Connect a social account
                  </p>
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 sm:items-end">
                    <Select
                      label="Platform"
                      options={PLATFORMS.map((platform) => ({
                        value: platform,
                        label: platformLabel(platform),
                      }))}
                      value={connectPlatform}
                      onChange={(event) => {
                        const value = event.target.value
                        setConnectPlatform(value)
                        setConnectType(value === "youtube" ? "channel" : "person")
                      }}
                    />
                    <Select
                      label="Account type"
                      options={ACCOUNT_TYPES}
                      value={connectType}
                      onChange={(event) => setConnectType(event.target.value)}
                    />
                    <Button
                      variant="primary"
                      onClick={() => handleStartConnect()}
                      loading={connecting}
                      disabled={connecting}
                    >
                      <Link2 className="w-4 h-4 mr-1" />
                      Start authorization
                    </Button>
                  </div>
                  <p className="text-xs text-fillip-purple-500">
                    You will be asked to open the authorization page and paste
                    back the code to finish connecting.
                  </p>
                </div>
              </div>
            </>
          )}
        </CardContent>
      </Card>

      {data && (
        <>
          <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
            <Card>
              <CardHeader className="flex items-center gap-2">
                <Sparkles className="w-5 h-5 text-fillip-purple-600" />
                <CardTitle>AI writing</CardTitle>
              </CardHeader>
              <CardContent>
                <InfoRow label="Provider">
                  {ai.provider || data.ai_provider}
                </InfoRow>
                <InfoRow label="Model">
                  {ai.model || data.ai_model || displayValue(null)}
                </InfoRow>
                <InfoRow label="Status">
                  <ConfiguredBadge configured={Boolean(ai.configured)} />
                </InfoRow>
                {!ai.configured && (
                  <p className="text-xs text-amber-700 mt-2">
                    {ai.message ||
                      "Provider not configured. Contact your system administrator."}
                  </p>
                )}
                <p className="text-xs text-fillip-purple-500 mt-3">
                  The dashboard uses only the selected provider. There is no
                  automatic fallback to another provider; if credentials are
                  missing, AI actions show a clear configuration error. API keys
                  are configured only in the server environment.{" "}
                  <Link to="/seo" className="underline">
                    Open SEO Studio
                  </Link>
                </p>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="flex items-center gap-2">
                <ImageIcon className="w-5 h-5 text-fillip-purple-600" />
                <CardTitle>Featured images</CardTitle>
              </CardHeader>
              <CardContent>
                <InfoRow label="Provider">
                  {image.provider_name || image.provider || "None"}
                </InfoRow>
                <InfoRow label="API key">
                  <ConfiguredBadge configured={Boolean(image.api_key_configured)} />
                </InfoRow>
                <InfoRow label="Image generation">
                  <ConfiguredBadge configured={Boolean(image.configured)} />
                </InfoRow>
                <InfoRow label="Magnific integration">
                  <ConfiguredBadge
                    configured={Boolean(image.magnificent_configured)}
                  />
                </InfoRow>
                <p className="text-xs text-fillip-purple-500 mt-3">
                  {image.note}
                </p>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="flex items-center gap-2">
                <Globe className="w-5 h-5 text-fillip-purple-600" />
                <CardTitle>Website blog (CMS)</CardTitle>
              </CardHeader>
              <CardContent>
                <InfoRow label="Mode">
                  <Badge variant={cms.mode === "live" ? "success" : "warning"}>
                    {cms.mode}
                  </Badge>
                </InfoRow>
                <InfoRow label="CMS base URL">
                  <ConfiguredBadge
                    configured={Boolean(cms.base_url_configured)}
                  />
                </InfoRow>
                <InfoRow label="CMS API key">
                  <ConfiguredBadge
                    configured={Boolean(cms.api_key_configured)}
                  />
                </InfoRow>
                <InfoRow label="Ready to publish">
                  <ConfiguredBadge configured={Boolean(cms.configured)} />
                </InfoRow>
                <p className="text-xs text-fillip-purple-500 mt-3">
                  {cms.mode_warning}
                </p>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="flex items-center gap-2">
                <Share2 className="w-5 h-5 text-fillip-purple-600" />
                <CardTitle>Social platforms</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3">
                <InfoRow label="Mode">
                  <Badge
                    variant={social.mode === "live" ? "success" : "warning"}
                  >
                    {social.mode}
                  </Badge>
                </InfoRow>
                <InfoRow label="Token encryption key">
                  <ConfiguredBadge
                    configured={Boolean(social.token_key_configured)}
                  />
                </InfoRow>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  {PLATFORMS.map((platform) => (
                    <div
                      key={platform}
                      className="border border-border rounded-md px-3 py-2 flex items-center justify-between gap-2"
                    >
                      <span className="text-sm text-fillip-purple-800">
                        {platformLabel(platform)}
                      </span>
                      <ConfiguredBadge
                        configured={Boolean(platformConfigured[platform])}
                      />
                    </div>
                  ))}
                </div>
                {social.mode === "mock" ? (
                  <p className="text-xs text-fillip-purple-500">
                    Mock mode simulates connections and publishing; no real
                    platform calls are made.
                  </p>
                ) : (
                  <p className="text-xs text-fillip-purple-500">
                    Live mode uses real platform OAuth apps.{" "}
                    <Link to="/social" className="underline">
                      Manage connections
                    </Link>
                  </p>
                )}
                <details className="text-xs text-fillip-purple-600">
                  <summary className="cursor-pointer">OAuth redirect URIs</summary>
                  <ul className="mt-1 space-y-0.5 break-all">
                    {Object.entries(redirectUris).map(([platform, uri]) => (
                      <li key={platform}>
                        <span className="font-medium">
                          {platformLabel(platform)}:
                        </span>{" "}
                        {String(uri || "") || "Not set"}
                      </li>
                    ))}
                  </ul>
                </details>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="flex items-center gap-2">
                <Clock className="w-5 h-5 text-fillip-purple-600" />
                <CardTitle>Scheduler &amp; timezone</CardTitle>
              </CardHeader>
              <CardContent>
                <InfoRow label="Default timezone">
                  {data.scheduler_timezone}
                </InfoRow>
                <InfoRow label="Automatic background polling">
                  <Badge
                    variant={automation.polling_enabled ? "success" : "warning"}
                  >
                    {automation.polling_enabled
                      ? `Every ${automation.poll_seconds}s`
                      : "Off (manual / external scheduler)"}
                  </Badge>
                </InfoRow>
                <InfoRow label="Maximum retry attempts">
                  {automation.max_attempts}
                </InfoRow>
                <InfoRow label="Retry delay">
                  starts at {automation.retry_base_seconds}s, up to{" "}
                  {automation.retry_max_seconds}s
                </InfoRow>
                <p className="text-xs text-fillip-purple-500 mt-3">
                  Scheduled times are stored in UTC and shown in the selected
                  timezone.{" "}
                  <Link to="/scheduled-posts" className="underline">
                    Open Scheduler
                  </Link>
                </p>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="flex items-center gap-2">
                <SettingsIcon className="w-5 h-5 text-fillip-purple-600" />
                <CardTitle>General</CardTitle>
              </CardHeader>
              <CardContent>
                <InfoRow label="Company">
                  {data.company_name || displayValue(null)}
                </InfoRow>
                <InfoRow label="Default author">
                  {data.company_author_name || displayValue(null)}
                </InfoRow>
                <InfoRow label="Default language">
                  {data.default_language || displayValue(null)}
                </InfoRow>
                <InfoRow label="Environment">{data.app_env}</InfoRow>
                <div className="pt-2">
                  <p className="text-xs uppercase tracking-wide text-fillip-purple-500 mb-1">
                    Blog categories
                  </p>
                  <div className="flex flex-wrap gap-1">
                    {(data.category_list || []).map((category: string) => (
                      <Badge key={category} variant="default">
                        {category}
                      </Badge>
                    ))}
                    {(data.category_list || []).length === 0 && (
                      <span className="text-sm text-fillip-purple-500">
                        No categories configured.
                      </span>
                    )}
                  </div>
                </div>
              </CardContent>
            </Card>
          </div>

          <Card>
            <CardHeader className="flex items-center justify-between">
              <div>
                <CardTitle>Advanced</CardTitle>
                <p className="text-sm text-fillip-purple-500 mt-1">
                  Technical reference for administrators. Secret values (API
                  keys, tokens) are never displayed.
                </p>
              </div>
              <Button
                variant="outline"
                size="sm"
                onClick={() => setAdvancedOpen((open) => !open)}
              >
                {advancedOpen ? (
                  <ChevronUp className="w-4 h-4 mr-1" />
                ) : (
                  <ChevronDown className="w-4 h-4 mr-1" />
                )}
                {advancedOpen ? "Hide advanced" : "Show advanced"}
              </Button>
            </CardHeader>
            {advancedOpen && (
              <CardContent className="space-y-5">
                <div>
                  <h4 className="font-medium text-fillip-purple-800 mb-2">
                    Environment variables
                  </h4>
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <Th>Variable</Th>
                        <Th>Purpose</Th>
                        <Th>Value / Status</Th>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {(advanced.env_reference || []).map((item: any) => (
                        <TableRow key={item.name}>
                          <Td className="font-mono text-xs">{item.name}</Td>
                          <Td className="text-xs">{item.description}</Td>
                          <Td>
                            <div className="flex flex-wrap items-center gap-2">
                              {item.secret ? (
                                <>
                                  <ConfiguredBadge
                                    configured={Boolean(item.configured)}
                                  />
                                  {item.configured && (
                                    <span className="text-xs text-fillip-purple-500">
                                      (hidden)
                                    </span>
                                  )}
                                </>
                              ) : (
                                <span className="text-xs font-mono break-all">
                                  {item.value === "" ||
                                    item.value === undefined ||
                                    item.value === null
                                    ? "Not set"
                                    : String(item.value)}
                                </span>
                              )}
                            </div>
                          </Td>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-sm">
                  <div className="border border-border rounded-md p-3">
                    <p className="text-xs uppercase text-fillip-purple-500 mb-2">
                      Runtime paths
                    </p>
                    <InfoRow label="Project root">
                      {advanced.project_root || "Not set"}
                    </InfoRow>
                    <InfoRow label="Blog import folder">
                      {advanced.settings?.blog_import_dir ||
                        data.blog_import_dir ||
                        "Not set"}
                    </InfoRow>
                    <InfoRow label="Mock CMS store">
                      {advanced.settings?.mock_cms_path || "Not set"}
                    </InfoRow>
                    <InfoRow label="Social store">
                      {advanced.settings?.social_store_path || "Not set"}
                    </InfoRow>
                    <InfoRow label="Import registry">
                      {advanced.settings?.blog_import_store_path || "Not set"}
                    </InfoRow>
                    <InfoRow label="Schedule store">
                      {advanced.settings?.blog_schedule_store_path || "Not set"}
                    </InfoRow>
                  </div>
                  <div className="border border-border rounded-md p-3">
                    <p className="text-xs uppercase text-fillip-purple-500 mb-2">
                      Loaded .env files
                    </p>
                    {(advanced.env_files || []).length === 0 ? (
                      <p className="text-xs text-fillip-purple-500">
                        No .env files discovered.
                      </p>
                    ) : (
                      <ul className="space-y-1 text-xs font-mono break-all text-fillip-purple-700">
                        {(advanced.env_files || []).map((file: string) => (
                          <li key={file}>{file}</li>
                        ))}
                      </ul>
                    )}
                    <div className="mt-3 text-xs text-fillip-purple-500 space-y-1">
                      <p>
                        API documentation:{" "}
                        <a
                          className="underline"
                          href="http://127.0.0.1:8100/docs"
                          target="_blank"
                          rel="noreferrer"
                        >
                          http://127.0.0.1:8100/docs
                        </a>
                      </p>
                      <p>
                        When ADMIN_TOKEN is configured on the server, sign in
                        with the administrator token to receive an HttpOnly
                        session cookie. API clients may continue to send the
                        X-Admin-Token header. Credentials are configured only in
                        the server environment.
                      </p>
                    </div>
                  </div>
                </div>
              </CardContent>
            )}
          </Card>
        </>
      )}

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
              <p className="text-xs uppercase text-fillip-purple-500">
                Authorization URL
              </p>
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
                onClick={() =>
                  window.open(
                    connectionData.authorization_url,
                    "_blank",
                    "noopener,noreferrer"
                  )
                }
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
              <Button
                variant="outline"
                onClick={() => setConnectionData(null)}
                disabled={completing}
              >
                Cancel
              </Button>
              <Button
                onClick={handleCompleteConnection}
                loading={completing}
                disabled={completing || !completeCode.trim()}
              >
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
        message={`"${disconnectTarget?.display_name || "Account"
          }" will be disconnected from the dashboard. Scheduled posts for this account may fail until it is reconnected.`}
        confirmLabel={disconnecting ? "Disconnecting..." : "Disconnect"}
        danger
        loading={disconnecting}
        onConfirm={handleDisconnect}
        onClose={() => setDisconnectTarget(null)}
      />

      <ConfirmDialog
        isOpen={resetOpen}
        title="Reset dashboard overrides?"
        message={
          <div className="space-y-2">
            <p>
              This removes all saved non-secret dashboard overrides, restoring
              the server <code>.env</code> / environment defaults. Credentials
              are environment-only and are never stored or changed by the
              dashboard.
            </p>
            <p className="text-xs text-fillip-purple-500">
              Affected fields:{" "}
              {dashboardOverrideKeys.map(labelForKey).join(", ") || "None"}
            </p>
            <p className="text-xs text-fillip-purple-500">
              The <code>.env</code> file itself is not changed. CMS and social
              fields still require a backend restart to reconnect.
            </p>
          </div>
        }
        confirmLabel={resetting ? "Resetting..." : "Reset overrides"}
        danger
        loading={resetting}
        onConfirm={handleResetAll}
        onClose={() => {
          if (!resetting) setResetOpen(false)
        }}
      />
    </div>
  )
}
