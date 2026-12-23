import React, { useEffect, useState } from "react"
import { Card, CardHeader, CardTitle, CardContent, Button, Badge, Input, Select, Modal, Table, TableHeader, TableBody, TableRow, Th, Td } from "../components/ui"
import { api } from "../lib/api"
import { formatDate, getStatusColor } from "../lib/utils"
import { Plus, Play, RefreshCw, Trash2 } from "lucide-react"
import { ConfirmDialog } from "../components/Feedback"

export default function AutomationsPage() {
  const [automations, setAutomations] = useState<any[]>([])
  const [runs, setRuns] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [showModal, setShowModal] = useState(false)
  const [editingAutomation, setEditingAutomation] = useState<any | null>(null)
  const [formData, setFormData] = useState({
    name: "",
    enabled: true,
    mode: "manual",
    blog_id: "",
    interval_seconds: 0,
    timezone: "UTC",
    targets: [] as any[],
  })
  const [submitting, setSubmitting] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState<any | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [blogs, setBlogs] = useState<any[]>([])
  const [accounts, setAccounts] = useState<any[]>([])
  const [selectedTargets, setSelectedTargets] = useState<string[]>([])
  const [showRunsModal, setShowRunsModal] = useState(false)
  const [selectedAutomationForRuns, setSelectedAutomationForRuns] = useState<string | null>(null)

  useEffect(() => {
    fetchAutomations()
    fetchBlogs()
    fetchAccounts()
  }, [])

  async function fetchAutomations() {
    try {
      setLoading(true)
      const data = await api.automations.list()
      setAutomations(data.items || [])
    } catch (e: any) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  async function fetchBlogs() {
    try {
      const data = await api.blogs.list({ status: "published", limit: 100 })
      setBlogs(data.items || [])
    } catch (e) {
      console.error("Failed to fetch blogs", e)
    }
  }

  async function fetchAccounts() {
    try {
      const data = await api.social.listAccounts()
      setAccounts(data.items || [])
    } catch (e) {
      console.error("Failed to fetch accounts", e)
    }
  }

  function openCreateModal() {
    setEditingAutomation(null)
    setFormData({
      name: "",
      enabled: true,
      mode: "manual",
      blog_id: "",
      interval_seconds: 0,
      timezone: "UTC",
      targets: [],
    })
    setSelectedTargets([])
    setShowModal(true)
  }

  function openEditModal(automation: any) {
    setEditingAutomation(automation)
    setFormData({
      name: automation.name,
      enabled: automation.enabled,
      mode: automation.mode,
      blog_id: automation.blog_id || "",
      interval_seconds: automation.interval_seconds || 0,
      timezone: automation.timezone || "UTC",
      targets: automation.targets || [],
    })
    setSelectedTargets((automation.targets || []).map((t: any) => `${t.platform}:${t.account_id}`))
    setShowModal(true)
  }

  function toggleTarget(targetKey: string) {
    setSelectedTargets(prev => prev.includes(targetKey) 
      ? prev.filter(t => t !== targetKey) 
      : [...prev, targetKey]
    )
  }

  async function handleSubmit() {
    if (!formData.name.trim()) return alert("Enter a name")
    if (formData.mode === "automatic" && formData.interval_seconds <= 0) {
      return alert("Automatic mode requires interval > 0")
    }
    if (selectedTargets.length === 0) return alert("Select at least one target account")

    const targets = selectedTargets.map(key => {
      const [platform, account_id] = key.split(":")
      return { platform, account_id }
    })

    try {
      setSubmitting(true)
      const payload = {
        ...formData,
        targets,
      }
      if (editingAutomation) {
        await api.automations.update(editingAutomation.id, {
          ...payload,
          id: editingAutomation.id,
        })
      } else {
        await api.automations.create(payload)
      }
      setShowModal(false)
      await fetchAutomations()
    } catch (e: any) {
      alert(e.message)
    } finally {
      setSubmitting(false)
    }
  }

  async function handleToggleEnabled(automation: any) {
    try {
      await api.automations.setEnabled(automation.id, !automation.enabled)
      await fetchAutomations()
    } catch (e: any) {
      alert(e.message)
    }
  }

  async function handleRun(automationId: string) {
    try {
      const result = await api.automations.run(automationId)
      const summary = (result.results || [])
        .map((item: any) => `${item.platform}: ${item.status}${item.error ? ` (${item.error})` : ""}`)
        .join("\n")
      alert(
        `Run finished (${result.status})${result.error ? `: ${result.error}` : ""}${summary ? `\n${summary}` : ""}`
      )
      await fetchAutomations()
      if (selectedAutomationForRuns === automationId) {
        fetchRuns(automationId)
      }
    } catch (e: any) {
      alert(e.message)
    }
  }

  async function handleDelete() {
    if (!deleteTarget || deleting) return
    try {
      setDeleting(true)
      await api.automations.remove(deleteTarget.id)
      setDeleteTarget(null)
      await fetchAutomations()
    } catch (e: any) {
      alert(e.message)
      setDeleteTarget(null)
    } finally {
      setDeleting(false)
    }
  }

  async function fetchRuns(automationId: string) {
    try {
      const data = await api.automations.listRuns(automationId, 20)
      setRuns(data.items || [])
    } catch (e: any) {
      alert(e.message)
    }
  }

  function handleViewRuns(automationId: string) {
    setSelectedAutomationForRuns(automationId)
    fetchRuns(automationId)
    setShowRunsModal(true)
  }

  if (loading) return <div className="space-y-4"><p>Loading automations...</p></div>
  if (error) return <div className="space-y-4"><p className="text-red-500">Error: {error}</p></div>

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h2 className="text-xl font-medium text-fillip-purple-600">Automations</h2>
        <Button onClick={openCreateModal}><Plus className="w-4 h-4 mr-1" /> New Automation</Button>
      </div>

      <Card>
        <CardContent className="p-0">
          {automations.length === 0 ? (
            <div className="p-8 text-center text-fillip-purple-500">
              No automations configured. Create one to automatically distribute blogs to social platforms.
            </div>
          ) : (
            <Table>
              <TableHeader>
                <Th>Name</Th>
                <Th>Mode</Th>
                <Th>Blog</Th>
                <Th>Targets</Th>
                <Th>Interval</Th>
                <Th>Status</Th>
                <Th>Last Run</Th>
                <Th className="w-64">Actions</Th>
              </TableHeader>
              <TableBody>
                {automations.map((automation) => (
                  <TableRow key={automation.id}>
                    <Td className="font-medium">{automation.name}</Td>
                    <Td>
                      <Badge variant={automation.mode === "automatic" ? "info" : "default"}>
                        {automation.mode}
                      </Badge>
                    </Td>
                    <Td className="max-w-xs truncate">{automation.blog_id || "— (latest published)"}</Td>
                    <Td>
                      <div className="flex flex-wrap gap-1">
                        {automation.targets?.map((t: any, i: number) => (
                          <Badge key={i} variant="info">{t.platform}</Badge>
                        ))}
                      </div>
                    </Td>
                    <Td>
                      {automation.mode === "automatic" 
                        ? `${Math.round(automation.interval_seconds / 3600)}h` 
                        : "Manual"}
                    </Td>
                    <Td>
                      <Badge variant={automation.enabled ? "success" : "default"}>
                        {automation.enabled ? "Enabled" : "Disabled"}
                      </Badge>
                    </Td>
                    <Td>{formatDate(automation.last_run_at)}</Td>
                    <Td>
                      <div className="flex items-center gap-1">
                        <Button 
                          size="sm" 
                          variant={automation.enabled ? "secondary" : "primary"} 
                          onClick={() => handleToggleEnabled(automation)}
                        >
                          {automation.enabled ? "Disable" : "Enable"}
                        </Button>
                        <Button size="sm" variant="outline" onClick={() => handleRun(automation.id)}>
                          <Play className="w-3 h-3 mr-1" /> Run
                        </Button>
                        <Button size="sm" variant="outline" onClick={() => handleViewRuns(automation.id)}>
                          Runs
                        </Button>
                        <Button size="sm" variant="outline" onClick={() => openEditModal(automation)}>
                          Edit
                        </Button>
                        <Button size="sm" variant="danger" onClick={() => setDeleteTarget(automation)}>
                          <Trash2 className="w-3 h-3" />
                        </Button>
                      </div>
                    </Td>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Modal
        isOpen={showModal}
        onClose={() => setShowModal(false)}
        title={editingAutomation ? "Edit Automation" : "Create Automation"}
        size="lg"
      >
        <div className="space-y-4 max-h-[70vh] overflow-y-auto">
          <Input
            label="Name"
            value={formData.name}
            onChange={e => setFormData({ ...formData, name: e.target.value })}
            placeholder="My Blog Distribution"
          />
          <div className="grid gap-4 sm:grid-cols-2">
            <Select
              label="Mode"
              options={[
                { value: "manual", label: "Manual (run on demand)" },
                { value: "automatic", label: "Automatic (run on interval)" },
              ]}
              value={formData.mode}
              onChange={e => setFormData({ ...formData, mode: e.target.value })}
            />
            <Input
              label="Interval (seconds)"
              type="number"
              value={formData.interval_seconds}
              onChange={e => setFormData({ ...formData, interval_seconds: parseInt(e.target.value) || 0 })}
              placeholder="3600"
              disabled={formData.mode !== "automatic"}
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <Select
              label="Blog (Optional - uses latest published if empty)"
              options={[{ value: "", label: "Latest Published" }, ...blogs.map(b => ({ value: b.id, label: b.title }))]}
              value={formData.blog_id}
              onChange={e => setFormData({ ...formData, blog_id: e.target.value })}
            />
            <Input
              label="Timezone"
              value={formData.timezone}
              onChange={e => setFormData({ ...formData, timezone: e.target.value })}
              placeholder="UTC"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-fillip-purple-700 mb-2">Target Accounts</label>
            <div className="flex flex-wrap gap-2">
              {accounts.map(account => {
                const key = `${account.platform}:${account.id}`
                const selected = selectedTargets.includes(key)
                return (
                  <label key={key} className={`inline-flex items-center gap-2 px-3 py-1 rounded border cursor-pointer transition-colors ${
                    selected 
                      ? "bg-fillip-purple-100 border-fillip-purple-300 text-fillip-purple-800" 
                      : "bg-white border-fillip-purple-200 text-fillip-purple-700 hover:bg-fillip-purple-50"
                  }`}>
                    <input
                      type="checkbox"
                      checked={selected}
                      onChange={() => toggleTarget(key)}
                      className="rounded border-fillip-purple-300"
                    />
                    <span className="text-sm">{account.platform}: {account.display_name}</span>
                  </label>
                )
              })}
              {accounts.length === 0 && (
                <span className="text-sm text-fillip-purple-500">No connected accounts. Connect accounts in Social page first.</span>
              )}
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-4 border-t border-border">
            <Button variant="secondary" onClick={() => setShowModal(false)}>Cancel</Button>
            <Button onClick={handleSubmit} disabled={submitting}>
              {submitting ? "Saving..." : editingAutomation ? "Update" : "Create"}
            </Button>
          </div>
        </div>
      </Modal>

      <Modal
        isOpen={showRunsModal}
        onClose={() => setShowRunsModal(false)}
        title="Automation Runs"
        size="lg"
      >
        <Card>
          <CardContent className="p-0">
            {runs.length === 0 ? (
              <div className="p-8 text-center text-fillip-purple-500">No runs yet.</div>
            ) : (
              <Table>
                <TableHeader>
                  <Th>Run ID</Th>
                  <Th>Status</Th>
                  <Th>Blog</Th>
                  <Th>Started</Th>
                  <Th>Finished</Th>
                  <Th>Error</Th>
                </TableHeader>
                <TableBody>
                  {runs.map((run) => (
                    <TableRow key={run.id}>
                      <Td className="font-mono text-xs">{run.id}</Td>
                      <Td><Badge variant={run.status === "completed" ? "success" : run.status === "failed" ? "danger" : "warning"}>{run.status}</Badge></Td>
                      <Td>{run.blog_id || "—"}</Td>
                      <Td>{formatDate(run.started_at)}</Td>
                      <Td>{formatDate(run.finished_at)}</Td>
                      <Td className="max-w-xs truncate text-red-600">{run.error || "—"}</Td>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
      </Modal>

      <ConfirmDialog
        isOpen={Boolean(deleteTarget)}
        title="Delete this automation?"
        message={`"${deleteTarget?.name || "Automation"}" will be removed. Posts already published by it are not affected.`}
        confirmLabel={deleting ? "Deleting..." : "Delete"}
        danger
        loading={deleting}
        onConfirm={handleDelete}
        onClose={() => setDeleteTarget(null)}
      />
    </div>
  )
}