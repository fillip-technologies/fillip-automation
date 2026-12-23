import React, { useCallback, useEffect, useState } from "react"
import { BrowserRouter, Routes, Route, NavLink, Navigate } from "react-router-dom"
import {
  Bot,
  Shield,
  Share2,
  Calendar,
  BarChart3,
  Settings,
  FileText,
  Clock,
  LayoutDashboard,
  Sparkles,
  Upload,
  Rocket,
  Search,
} from "lucide-react"
import OverviewPage from "./pages/OverviewPage"
import BlogCreatorPage from "./pages/BlogCreatorPage"
import AutopilotPage from "./pages/AutopilotPage"
import SEOOptimizerPage from "./pages/SEOOptimizerPage"
import BlogPage from "./pages/BlogPage"
import BlogImportPage from "./pages/BlogImportPage"
import BlogSchedulePage from "./pages/BlogSchedulePage"
import SEOPage from "./pages/SEOPage"
import SocialPage from "./pages/SocialPage"
import ScheduledPostsPage from "./pages/ScheduledPostsPage"
import AutomationsPage from "./pages/AutomationsPage"
import AnalyticsPage from "./pages/AnalyticsPage"
import SettingsPage from "./pages/SettingsPage"
import { Alert } from "./components/Feedback"
import { Button, Input } from "./components/ui"
import { api, errorMessage } from "./lib/api"

interface ModuleDef {
  path: string
  title: string
  icon: React.ComponentType<{ className?: string }>
  description: string
  element: React.ReactNode
  end?: boolean
}

const mainModules: ModuleDef[] = [
  {
    path: "/",
    title: "Overview",
    icon: LayoutDashboard,
    description: "Blog, social and schedule summary",
    element: <OverviewPage />,
    end: true,
  },
  {
    path: "/blogs/new",
    title: "AI Blog Creator",
    icon: Sparkles,
    description: "Generate a blog with AI",
    element: <BlogCreatorPage />,
  },
  {
    path: "/autopilot",
    title: "AI Autopilot",
    icon: Rocket,
    description: "One-click blog publishing and AI content campaigns",
    element: <AutopilotPage />,
  },
  {
    path: "/seo-optimizer",
    title: "AI SEO Optimizer",
    icon: Search,
    description: "Audit and optimize existing CMS blogs",
    element: <SEOOptimizerPage />,
  },
  {
    path: "/blogs",
    title: "Blog Management",
    icon: FileText,
    description: "Search, edit, publish and schedule blogs",
    element: <BlogPage />,
    end: true,
  },
  {
    path: "/social",
    title: "Social Media",
    icon: Share2,
    description: "Connect accounts and publish social posts",
    element: <SocialPage />,
  },
  {
    path: "/scheduled-posts",
    title: "Scheduler",
    icon: Calendar,
    description: "Unified calendar for blog and social posting",
    element: <ScheduledPostsPage />,
  },
  {
    path: "/blogs/import",
    title: "Blog Import",
    icon: Upload,
    description: "Import Markdown/TXT files as drafts",
    element: <BlogImportPage />,
  },
  {
    path: "/analytics",
    title: "Analytics",
    icon: BarChart3,
    description: "Real publishing activity and platform metrics",
    element: <AnalyticsPage />,
  },
  {
    path: "/settings",
    title: "Settings",
    icon: Settings,
    description: "Integrations, AI, timezone and advanced configuration",
    element: <SettingsPage />,
  },
]

const advancedModules: ModuleDef[] = [
  {
    path: "/seo",
    title: "SEO Studio",
    icon: Shield,
    description: "Keyword research, metadata and SEO audits",
    element: <SEOPage />,
  },
  {
    path: "/automations",
    title: "Automations",
    icon: Bot,
    description: "Recurring blog-to-social automation rules",
    element: <AutomationsPage />,
  },
  {
    path: "/blogs/schedule",
    title: "Blog Schedules",
    icon: Clock,
    description: "Blog-only schedule management",
    element: <BlogSchedulePage />,
  },
]

const allModules = [...mainModules, ...advancedModules]

function NavItems({
  modules,
  onNavigate,
}: {
  modules: ModuleDef[]
  onNavigate?: () => void
}) {
  return (
    <ul className="space-y-1">
      {modules.map((module) => (
        <li key={module.path}>
          <NavLink
            to={module.path}
            end={module.end}
            onClick={onNavigate}
            title={module.description}
            className={({ isActive }) =>
              `flex items-center rounded-md px-3 py-2 text-sm font-medium transition-colors ${
                isActive
                  ? "bg-fillip-purple-100 text-fillip-purple-800"
                  : "text-fillip-purple-600 hover:bg-fillip-purple-100"
              }`
            }
          >
            <module.icon className="mr-2 w-4 h-4 flex-shrink-0" />
            {module.title}
          </NavLink>
        </li>
      ))}
    </ul>
  )
}

export default function App() {
  const [authChecking, setAuthChecking] = useState(true)
  const [authRequired, setAuthRequired] = useState(false)
  const [authenticated, setAuthenticated] = useState(true)
  const [identifier, setIdentifier] = useState("")
  const [password, setPassword] = useState("")
  const [authError, setAuthError] = useState<string | null>(null)
  const [signingIn, setSigningIn] = useState(false)

  const checkAuth = useCallback(async () => {
    try {
      const status = await api.auth.status()
      setAuthRequired(Boolean(status.auth_required))
      setAuthenticated(Boolean(status.authenticated))
    } catch {
      // Let individual pages surface backend connectivity errors.
      setAuthRequired(false)
      setAuthenticated(true)
    } finally {
      setAuthChecking(false)
    }
  }, [])

  useEffect(() => {
    checkAuth()
  }, [checkAuth])

  useEffect(() => {
    const onUnauthorized = () => {
      setAuthRequired(true)
      setAuthenticated(false)
    }
    window.addEventListener("fillip:unauthorized", onUnauthorized)
    return () => window.removeEventListener("fillip:unauthorized", onUnauthorized)
  }, [])

  async function handleLogin(event: React.FormEvent) {
    event.preventDefault()
    if (!identifier.trim() || !password || signingIn) return
    try {
      setSigningIn(true)
      setAuthError(null)
      await api.auth.login(identifier.trim(), password)
      setIdentifier("")
      setPassword("")
      setAuthenticated(true)
    } catch (err) {
      setAuthError(errorMessage(err))
    } finally {
      setSigningIn(false)
    }
  }

  async function handleLogout() {
    try {
      await api.auth.logout()
    } catch {
      // Clear the local auth state even if the request fails.
    }
    setAuthenticated(false)
    setAuthRequired(true)
  }

  if (authChecking) {
    return (
      <div className="min-h-screen bg-fillip-purple-50 flex items-center justify-center text-sm text-fillip-purple-600">
        Loading dashboard...
      </div>
    )
  }

  if (authRequired && !authenticated) {
    return (
      <div className="min-h-screen bg-fillip-purple-50 flex items-center justify-center p-4">
        <div className="w-full max-w-md bg-white rounded-lg shadow border border-border p-6 space-y-4">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-md bg-fillip-purple-600 flex items-center justify-center">
              <Bot className="w-5 h-5 text-white" />
            </div>
            <div>
              <h1 className="text-fillip-purple-800 font-semibold text-lg">
                Fillip AI Blog Manager
              </h1>
              <p className="text-xs text-fillip-purple-500">
                Administrator sign in
              </p>
            </div>
          </div>
          <p className="text-sm text-fillip-purple-600">
            Sign in with your administrator email or username.
          </p>
          {authError && (
            <Alert variant="error" onDismiss={() => setAuthError(null)}>
              {authError}
            </Alert>
          )}
          <form onSubmit={handleLogin} className="space-y-3">
            <Input
              label="Email or username"
              type="text"
              autoComplete="username"
              value={identifier}
              onChange={(event) => setIdentifier(event.target.value)}
              aria-label="Email or username"
            />
            <Input
              label="Password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              aria-label="Password"
            />
            <Button
              type="submit"
              variant="primary"
              loading={signingIn}
              disabled={signingIn || !identifier.trim() || !password}
              className="w-full"
            >
              Sign in
            </Button>
          </form>
        </div>
      </div>
    )
  }

  return (
    <BrowserRouter>
      <div className="min-h-screen bg-fillip-purple-50 text-fillip-purple-900">
        <nav
          className="bg-white shadow border-b border-border sticky top-0 z-30"
          aria-label="Main navigation"
        >
          <div className="max-w-[1600px] mx-auto flex items-center justify-between px-4 sm:px-6 py-3">
            <NavLink to="/" className="flex items-center gap-3">
              <div className="w-9 h-9 rounded-md bg-fillip-purple-600 flex items-center justify-center">
                <Bot className="w-5 h-5 text-white" />
              </div>
              <div>
                <span className="text-fillip-purple-800 font-semibold text-base sm:text-lg">
                  Fillip AI Blog Manager
                </span>
              </div>
            </NavLink>
            <div className="hidden sm:flex items-center gap-4">
              <NavLink
                to="/blogs/new"
                className="text-sm font-medium text-fillip-purple-600 hover:text-fillip-purple-500 transition-colors"
              >
                Create Blog
              </NavLink>
              <NavLink
                to="/social"
                className="text-sm font-medium text-fillip-purple-600 hover:text-fillip-purple-500 transition-colors"
              >
                Social
              </NavLink>
              <NavLink
                to="/settings"
                className="text-sm font-medium text-fillip-purple-600 hover:text-fillip-purple-500 transition-colors"
              >
                Settings
              </NavLink>
              {authRequired && (
                <button
                  type="button"
                  onClick={handleLogout}
                  className="text-sm font-medium text-fillip-purple-600 hover:text-fillip-purple-500 transition-colors"
                >
                  Sign out
                </button>
              )}
            </div>
          </div>
          {/* Mobile navigation strip */}
          <div className="lg:hidden border-t border-border overflow-x-auto">
            <div className="flex gap-1 px-3 py-2 min-w-max">
              {mainModules.map((module) => (
                <NavLink
                  key={module.path}
                  to={module.path}
                  end={module.end}
                  className={({ isActive }) =>
                    `flex items-center whitespace-nowrap rounded-md px-3 py-1.5 text-xs font-medium ${
                      isActive
                        ? "bg-fillip-purple-100 text-fillip-purple-800"
                        : "text-fillip-purple-600"
                    }`
                  }
                >
                  <module.icon className="mr-1.5 w-3.5 h-3.5" />
                  {module.title}
                </NavLink>
              ))}
            </div>
          </div>
        </nav>

        <div className="max-w-[1600px] mx-auto flex min-h-[calc(100vh-64px)]">
          <aside className="hidden lg:block w-64 bg-white border-r border-border flex-shrink-0">
            <div className="p-4 sticky top-[65px]">
              <p className="px-3 text-xs font-semibold uppercase tracking-wider text-fillip-purple-500 mb-2">
                Workspace
              </p>
              <nav aria-label="Dashboard navigation">
                <NavItems modules={mainModules} />
              </nav>
              <p className="px-3 text-xs font-semibold uppercase tracking-wider text-fillip-purple-500 mt-6 mb-2">
                Advanced
              </p>
              <nav aria-label="Advanced navigation">
                <NavItems modules={advancedModules} />
              </nav>
            </div>
          </aside>

          <main className="flex-1 p-4 sm:p-6 min-w-0">
            <Routes>
              {allModules.map((module) => (
                <Route key={module.path} path={module.path} element={module.element} />
              ))}
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </main>
        </div>
      </div>
    </BrowserRouter>
  )
}
