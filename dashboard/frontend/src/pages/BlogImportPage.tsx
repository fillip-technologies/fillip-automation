import React, { useCallback, useEffect, useRef, useState } from "react"
import { Link } from "react-router-dom"
import { Eye, FolderOpen, RefreshCw, Upload } from "lucide-react"
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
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
import { formatInTimezone, truncate } from "../lib/utils"

const MAX_UPLOAD_BYTES = 2 * 1024 * 1024

export default function BlogImportPage() {
  const [settings, setSettings] = useState<any>(null)
  const [contentDir, setContentDir] = useState("")
  const [serverFiles, setServerFiles] = useState<any[]>([])
  const [serverPath, setServerPath] = useState("")
  const [serverExists, setServerExists] = useState(true)
  const [serverLoading, setServerLoading] = useState(false)
  const [serverError, setServerError] = useState<string | null>(null)
  const [selectedServer, setSelectedServer] = useState<string[]>([])
  const [serverImporting, setServerImporting] = useState(false)

  const [uploadFiles, setUploadFiles] = useState<File[]>([])
  const [previews, setPreviews] = useState<any[]>([])
  const [previewing, setPreviewing] = useState(false)
  const [previewError, setPreviewError] = useState<string | null>(null)
  const [uploadImporting, setUploadImporting] = useState(false)
  const [confirmUploadOpen, setConfirmUploadOpen] = useState(false)
  const [dragActive, setDragActive] = useState(false)

  const [results, setResults] = useState<any>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)

  const fetchServerFiles = useCallback(async () => {
    try {
      setServerLoading(true)
      setServerError(null)
      const data = await api.blogImport.listFiles(contentDir.trim() || undefined)
      setServerFiles(data.details || [])
      setServerPath(data.path || "")
      setServerExists(data.exists !== false)
      setSelectedServer([])
    } catch (err) {
      setServerError(errorMessage(err))
    } finally {
      setServerLoading(false)
    }
  }, [contentDir])

  useEffect(() => {
    api.settings
      .overview()
      .then((data) => setSettings(data))
      .catch(() => {})
    fetchServerFiles()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(null), 7000)
    return () => clearTimeout(timer)
  }, [notice])

  function addFiles(fileList: FileList | File[]) {
    const incoming = Array.from(fileList)
    const accepted: File[] = []
    const rejected: string[] = []
    for (const file of incoming) {
      const extension = file.name.toLowerCase().split(".").pop() || ""
      if (!["md", "txt"].includes(extension)) {
        rejected.push(`${file.name}: only .md and .txt files are supported`)
        continue
      }
      if (file.size === 0) {
        rejected.push(`${file.name}: file is empty`)
        continue
      }
      if (file.size > MAX_UPLOAD_BYTES) {
        rejected.push(`${file.name}: file is larger than 2 MB`)
        continue
      }
      accepted.push(file)
    }
    if (rejected.length > 0) setPreviewError(rejected.join(" · "))
    else setPreviewError(null)
    if (accepted.length > 0) {
      setUploadFiles((current) => {
        const names = new Set(current.map((file) => `${file.name}:${file.size}`))
        const merged = [...current]
        for (const file of accepted) {
          if (!names.has(`${file.name}:${file.size}`)) merged.push(file)
        }
        return merged
      })
      setPreviews([])
      setResults(null)
    }
  }

  function removeUploadFile(index: number) {
    setUploadFiles((current) => current.filter((_, idx) => idx !== index))
    setPreviews([])
  }

  async function handlePreview() {
    if (uploadFiles.length === 0 || previewing) return
    try {
      setPreviewing(true)
      setPreviewError(null)
      setResults(null)
      const data = await api.blogImport.preview(uploadFiles)
      setPreviews(data.items || [])
    } catch (err) {
      setPreviewError(errorMessage(err))
    } finally {
      setPreviewing(false)
    }
  }

  async function handleUploadImport() {
    if (uploadFiles.length === 0 || uploadImporting) return
    try {
      setUploadImporting(true)
      setError(null)
      setConfirmUploadOpen(false)
      const data = await api.blogImport.upload(uploadFiles)
      setResults(data)
      setUploadFiles([])
      setPreviews([])
      if (fileInputRef.current) fileInputRef.current.value = ""
      if ((data.imported || 0) > 0) {
        setNotice(`${data.imported} blog${data.imported === 1 ? "" : "s"} imported as draft${data.imported === 1 ? "" : "s"}.`)
      }
      await fetchServerFiles()
    } catch (err) {
      setError(errorMessage(err))
      setConfirmUploadOpen(false)
    } finally {
      setUploadImporting(false)
    }
  }

  async function handleServerImport() {
    if (selectedServer.length === 0 || serverImporting) return
    try {
      setServerImporting(true)
      setError(null)
      const data = await api.blogImport.import(selectedServer, contentDir.trim() || undefined)
      setResults(data)
      if ((data.imported || 0) > 0) {
        setNotice(`${data.imported} blog${data.imported === 1 ? "" : "s"} imported as draft${data.imported === 1 ? "" : "s"}.`)
      }
      await fetchServerFiles()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setServerImporting(false)
    }
  }

  function toggleServerFile(filename: string) {
    setSelectedServer((current) =>
      current.includes(filename) ? current.filter((item) => item !== filename) : [...current, filename]
    )
  }

  const defaultFolder = settings?.blog_import_dir || "content/blogs"

  return (
    <div className="space-y-5">
      <PageHeader
        title="Blog Import"
        description="Upload or select Markdown (.md) and plain text (.txt) files. Every imported file is saved as a draft and never published automatically."
        actions={
          <Link to="/blogs">
            <Button variant="outline" size="sm">
              View blogs
            </Button>
          </Link>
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

      {results && (
        <Card>
          <CardHeader className="flex items-center justify-between">
            <CardTitle>Import results</CardTitle>
            <div className="flex flex-wrap gap-2">
              <Badge variant="success">Imported: {results.imported ?? 0}</Badge>
              <Badge variant="default">Skipped: {results.skipped ?? 0}</Badge>
              <Badge variant={(results.failed ?? 0) > 0 ? "danger" : "default"}>
                Failed: {results.failed ?? 0}
              </Badge>
            </div>
          </CardHeader>
          <CardContent className="p-0">
            {(results.results || []).length === 0 ? (
              <EmptyState title="No files were processed" />
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <Th>File</Th>
                    <Th>Status</Th>
                    <Th>Draft</Th>
                    <Th>Notes</Th>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {(results.results || []).map((item: any, index: number) => (
                    <TableRow key={`${item.filename}-${index}`}>
                      <Td className="font-medium">{item.filename}</Td>
                      <Td>
                        <Badge
                          variant={
                            item.status === "imported"
                              ? "success"
                              : item.status === "skipped"
                              ? "default"
                              : "danger"
                          }
                        >
                          {item.status}
                        </Badge>
                      </Td>
                      <Td>
                        {item.slug ? (
                          <div>
                            <p className="text-sm">{item.slug}</p>
                            <p className="text-xs text-fillip-purple-500">{item.blog_id}</p>
                          </div>
                        ) : (
                          "—"
                        )}
                      </Td>
                      <Td>
                        {(item.errors || []).map((msg: string, i: number) => (
                          <p key={i} className="text-xs text-red-700">{msg}</p>
                        ))}
                        {(item.warnings || []).map((msg: string, i: number) => (
                          <p key={i} className="text-xs text-yellow-700">{msg}</p>
                        ))}
                        {(item.errors || []).length === 0 && (item.warnings || []).length === 0 && "—"}
                      </Td>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle>1. Upload files from your computer</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div
            onDragOver={(event) => {
              event.preventDefault()
              setDragActive(true)
            }}
            onDragLeave={() => setDragActive(false)}
            onDrop={(event) => {
              event.preventDefault()
              setDragActive(false)
              if (event.dataTransfer.files?.length) addFiles(event.dataTransfer.files)
            }}
            className={`border-2 border-dashed rounded-lg p-6 text-center transition-colors ${
              dragActive ? "border-fillip-purple-500 bg-fillip-purple-100" : "border-fillip-purple-300 bg-fillip-purple-50"
            }`}
          >
            <Upload className="w-8 h-8 text-fillip-purple-500 mx-auto mb-2" />
            <p className="text-sm text-fillip-purple-800">
              Drag and drop .md or .txt files here, or choose files below.
            </p>
            <p className="text-xs text-fillip-purple-500 mt-1">
              Maximum 2 MB per file. Files are parsed on the server for you to preview first.
            </p>
            <input
              ref={fileInputRef}
              type="file"
              multiple
              accept=".md,.txt,text/markdown,text/plain"
              className="hidden"
              id="blog-upload-input"
              onChange={(event) => {
                if (event.target.files?.length) addFiles(event.target.files)
              }}
            />
            <Button
              variant="outline"
              size="sm"
              className="mt-3"
              onClick={() => fileInputRef.current?.click()}
            >
              Choose files
            </Button>
          </div>

          {previewError && (
            <Alert variant="error" onDismiss={() => setPreviewError(null)}>
              {previewError}
            </Alert>
          )}

          {uploadFiles.length > 0 && (
            <div className="space-y-2">
              <p className="text-sm font-medium text-fillip-purple-800">
                Selected files ({uploadFiles.length})
              </p>
              <ul className="divide-y divide-border border border-border rounded-md">
                {uploadFiles.map((file, index) => (
                  <li key={`${file.name}-${index}`} className="flex items-center justify-between gap-2 px-3 py-2 text-sm">
                    <span className="truncate">{file.name}</span>
                    <span className="text-xs text-fillip-purple-500 flex-shrink-0">
                      {(file.size / 1024).toFixed(1)} KB
                    </span>
                    <Button variant="ghost" size="sm" onClick={() => removeUploadFile(index)}>
                      Remove
                    </Button>
                  </li>
                ))}
              </ul>
              <div className="flex flex-wrap gap-2">
                <Button variant="outline" onClick={handlePreview} loading={previewing} disabled={previewing}>
                  <Eye className="w-4 h-4 mr-1" />
                  Preview parsed files
                </Button>
                <Button
                  onClick={() => setConfirmUploadOpen(true)}
                  disabled={uploadImporting}
                >
                  <Upload className="w-4 h-4 mr-1" />
                  Import {uploadFiles.length} file{uploadFiles.length === 1 ? "" : "s"} as drafts
                </Button>
              </div>
            </div>
          )}

          {previews.length > 0 && (
            <div className="space-y-2">
              <p className="text-sm font-medium text-fillip-purple-800">
                Parsed preview — nothing has been imported yet
              </p>
              <div className="border border-border rounded-md overflow-hidden">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <Th>File</Th>
                      <Th>Status</Th>
                      <Th>Title & content</Th>
                      <Th>Details</Th>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {previews.map((item: any, index: number) => (
                      <TableRow key={`${item.filename}-${index}`}>
                        <Td className="font-medium align-top">{item.filename}</Td>
                        <Td className="align-top">
                          <div className="flex flex-col gap-1">
                            <Badge variant={item.valid ? "success" : "danger"}>
                              {item.valid ? "Valid" : "Invalid"}
                            </Badge>
                            {item.duplicate && <Badge variant="warning">Duplicate</Badge>}
                          </div>
                        </Td>
                        <Td className="align-top">
                          {item.valid ? (
                            <div className="max-w-md space-y-1">
                              <p className="font-medium">{item.title || "Untitled"}</p>
                              <p className="text-xs text-fillip-purple-500">
                                {item.word_count ?? 0} words · {item.category || "Uncategorized"}
                                {(item.tags || []).length > 0 ? ` · ${item.tags.join(", ")}` : ""}
                              </p>
                              {item.excerpt && <p className="text-xs italic">{truncate(item.excerpt, 140)}</p>}
                              <details className="text-xs">
                                <summary className="cursor-pointer text-fillip-purple-600">Show content preview</summary>
                                <pre className="mt-1 max-h-48 overflow-y-auto whitespace-pre-wrap break-words font-mono bg-fillip-purple-50 p-2 rounded">
                                  {truncate(item.body_markdown || "", 1500)}
                                </pre>
                              </details>
                            </div>
                          ) : (
                            "—"
                          )}
                        </Td>
                        <Td className="align-top">
                          {(item.errors || []).map((msg: string, i: number) => (
                            <p key={i} className="text-xs text-red-700">{msg}</p>
                          ))}
                          {item.duplicate && (
                            <p className="text-xs text-yellow-700">
                              Already imported (slug: {item.existing_slug || item.existing_blog_id || "existing draft"}). It will be skipped.
                            </p>
                          )}
                          {!item.duplicate && item.valid && (
                            <p className="text-xs text-fillip-purple-500">
                              Will be saved as a draft: "{item.title || item.filename}"
                            </p>
                          )}
                        </Td>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>2. Import from the server folder</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="grid grid-cols-1 sm:grid-cols-4 gap-3 items-end">
            <div className="sm:col-span-3">
              <Input
                label="Folder path (optional)"
                placeholder={defaultFolder}
                value={contentDir}
                onChange={(event) => setContentDir(event.target.value)}
                helperText="Leave empty to use the default blog folder configured on the server."
              />
            </div>
            <Button variant="outline" onClick={fetchServerFiles} loading={serverLoading}>
              <FolderOpen className="w-4 h-4 mr-1" />
              Load files
            </Button>
          </div>
          {serverError && (
            <Alert variant="error" onDismiss={() => setServerError(null)}>
              {serverError}
            </Alert>
          )}
          {serverPath && (
            <p className="text-xs text-fillip-purple-500 break-all">
              Folder: {serverPath} {serverExists ? "" : "(not found)"}
            </p>
          )}
          {serverLoading ? (
            <LoadingState label="Loading server files..." />
          ) : serverError && serverFiles.length === 0 ? (
            <ErrorState message={serverError} onRetry={fetchServerFiles} />
          ) : serverFiles.length === 0 ? (
            <EmptyState
              title="No .md or .txt files found"
              description="Add Markdown or text files to the server folder, or upload files above."
            />
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-sm text-fillip-purple-600">
                  {selectedServer.length} of {serverFiles.length} selected
                </p>
                <div className="flex gap-2">
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() =>
                      setSelectedServer(
                        selectedServer.length === serverFiles.length
                          ? []
                          : serverFiles.map((item: any) => item.filename)
                      )
                    }
                  >
                    {selectedServer.length === serverFiles.length ? "Clear selection" : "Select all"}
                  </Button>
                  <Button
                    size="sm"
                    onClick={handleServerImport}
                    loading={serverImporting}
                    disabled={selectedServer.length === 0 || serverImporting}
                  >
                    Import selected as drafts
                  </Button>
                </div>
              </div>
              <Table>
                <TableHeader>
                  <TableRow>
                    <Th className="w-10">Select</Th>
                    <Th>File</Th>
                    <Th>Size</Th>
                    <Th>Status</Th>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {serverFiles.map((item: any) => (
                    <TableRow key={item.filename}>
                      <Td>
                        <input
                          type="checkbox"
                          checked={selectedServer.includes(item.filename)}
                          onChange={() => toggleServerFile(item.filename)}
                          aria-label={`Select ${item.filename}`}
                        />
                      </Td>
                      <Td className="font-medium">{item.filename}</Td>
                      <Td>{((item.size_bytes || 0) / 1024).toFixed(1)} KB</Td>
                      <Td>
                        {item.already_imported ? (
                          <div className="flex flex-wrap items-center gap-1">
                            <Badge variant="success">Already imported</Badge>
                            {item.slug && (
                              <span className="text-xs text-fillip-purple-500">{item.slug}</span>
                            )}
                          </div>
                        ) : (
                          <Badge variant="warning">Not imported</Badge>
                        )}
                      </Td>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </>
          )}
        </CardContent>
      </Card>

      <ConfirmDialog
        isOpen={confirmUploadOpen}
        title="Import uploaded files as drafts?"
        message={
          <div className="space-y-2">
            <p>
              {uploadFiles.length} file{uploadFiles.length === 1 ? "" : "s"} will be parsed and saved as draft blogs.
            </p>
            <p className="text-xs text-fillip-purple-500">
              Nothing will be published. Duplicate files are skipped automatically. Saved at {formatInTimezone(new Date().toISOString(), settings?.scheduler_timezone)}.
            </p>
          </div>
        }
        confirmLabel={uploadImporting ? "Importing..." : "Import as drafts"}
        danger={false}
        loading={uploadImporting}
        onConfirm={handleUploadImport}
        onClose={() => setConfirmUploadOpen(false)}
      />
    </div>
  )
}
