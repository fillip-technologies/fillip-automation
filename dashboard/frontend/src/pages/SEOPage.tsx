import React, { useState } from "react"
import { Card, CardHeader, CardTitle, CardContent, Button, Input, Textarea, Badge, Table, TableHeader, TableBody, TableRow, Th, Td } from "../components/ui"
import { api } from "../lib/api"

export default function SEOPage() {
  const [activeTab, setActiveTab] = useState<"keywords" | "metadata" | "audit" | "optimize">("keywords")
  
  // Keywords state
  const [keywordTopic, setKeywordTopic] = useState("")
  const [keywordPrimary, setKeywordPrimary] = useState("")
  const [keywordLanguage, setKeywordLanguage] = useState("en")
  const [keywordResult, setKeywordResult] = useState<any>(null)
  const [keywordLoading, setKeywordLoading] = useState(false)

  // Metadata state
  const [metaTitle, setMetaTitle] = useState("")
  const [metaBody, setMetaBody] = useState("")
  const [metaKeywords, setMetaKeywords] = useState<any>(null)
  const [metaCategory, setMetaCategory] = useState("")
  const [metaExcerpt, setMetaExcerpt] = useState("")
  const [metaResult, setMetaResult] = useState<any>(null)
  const [metaLoading, setMetaLoading] = useState(false)

  // Audit state
  const [auditTitle, setAuditTitle] = useState("")
  const [auditBody, setAuditBody] = useState("")
  const [auditFocusKeyword, setAuditFocusKeyword] = useState("")
  const [auditCategory, setAuditCategory] = useState("")
  const [auditExcerpt, setAuditExcerpt] = useState("")
  const [auditSecondary, setAuditSecondary] = useState("")
  const [auditResult, setAuditResult] = useState<any>(null)
  const [auditLoading, setAuditLoading] = useState(false)

  // Optimize state
  const [optTitle, setOptTitle] = useState("")
  const [optBody, setOptBody] = useState("")
  const [optFocusKeyword, setOptFocusKeyword] = useState("")
  const [optCategory, setOptCategory] = useState("")
  const [optExcerpt, setOptExcerpt] = useState("")
  const [optSecondary, setOptSecondary] = useState("")
  const [optResult, setOptResult] = useState<any>(null)
  const [optLoading, setOptLoading] = useState(false)

  async function handleKeywordResearch() {
    if (!keywordTopic) return alert("Enter a topic")
    try {
      setKeywordLoading(true)
      const data = await api.seo.researchKeywords({
        topic: keywordTopic,
        explicit_primary: keywordPrimary,
        language: keywordLanguage,
      })
      setKeywordResult(data)
    } catch (e: any) {
      alert(e.message)
    } finally {
      setKeywordLoading(false)
    }
  }

  async function handleGenerateMetadata() {
    if (!metaTitle || !metaBody || !metaKeywords) return alert("Fill all fields")
    try {
      setMetaLoading(true)
      const data = await api.seo.generateMetadata({
        title: metaTitle,
        body_markdown: metaBody,
        keywords: metaKeywords,
        category: metaCategory,
        excerpt: metaExcerpt,
      })
      setMetaResult(data)
    } catch (e: any) {
      alert(e.message)
    } finally {
      setMetaLoading(false)
    }
  }

  async function handleAudit() {
    if (!auditTitle || !auditBody || !auditFocusKeyword) return alert("Fill required fields")
    try {
      setAuditLoading(true)
      const data = await api.seo.audit({
        title: auditTitle,
        body_markdown: auditBody,
        focus_keyword: auditFocusKeyword,
        category: auditCategory,
        excerpt: auditExcerpt,
        secondary_keywords: auditSecondary.split(",").map(s => s.trim()).filter(Boolean),
      })
      setAuditResult(data)
    } catch (e: any) {
      alert(e.message)
    } finally {
      setAuditLoading(false)
    }
  }

  async function handleOptimize() {
    if (!optTitle || !optBody || !optFocusKeyword) return alert("Fill required fields")
    try {
      setOptLoading(true)
      const data = await api.seo.optimize({
        title: optTitle,
        body_markdown: optBody,
        focus_keyword: optFocusKeyword,
        category: optCategory,
        excerpt: optExcerpt,
        secondary_keywords: optSecondary.split(",").map(s => s.trim()).filter(Boolean),
      })
      setOptResult(data)
    } catch (e: any) {
      alert(e.message)
    } finally {
      setOptLoading(false)
    }
  }

  function useKeywordsResult() {
    setMetaKeywords(keywordResult)
    setMetaTitle(keywordTopic)
    setActiveTab("metadata")
  }

  return (
    <div className="space-y-4">
      <h2 className="text-xl font-medium text-fillip-purple-600">SEO Tools</h2>

      <div className="border-b border-border">
        <nav className="flex gap-4" role="tablist">
          {[
            { id: "keywords", label: "Keyword Research" },
            { id: "metadata", label: "Generate Metadata" },
            { id: "audit", label: "SEO Audit" },
            { id: "optimize", label: "Optimize" },
          ].map(tab => (
            <button
              key={tab.id}
              role="tab"
              aria-selected={activeTab === tab.id}
              onClick={() => setActiveTab(tab.id as any)}
              className={`py-2 px-1 text-sm font-medium border-b-2 transition-colors ${
                activeTab === tab.id
                  ? "border-fillip-purple-600 text-fillip-purple-600"
                  : "border-transparent text-fillip-purple-400 hover:text-fillip-purple-600"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </nav>
      </div>

      {activeTab === "keywords" && (
        <Card>
          <CardHeader>
            <CardTitle>Keyword Research</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 max-w-2xl">
            <Input label="Topic" value={keywordTopic} onChange={e => setKeywordTopic(e.target.value)} placeholder="AI automation for small business" />
            <Input label="Explicit Primary Keyword (Optional)" value={keywordPrimary} onChange={e => setKeywordPrimary(e.target.value)} placeholder="ai automation for small business" />
            <Input label="Language" value={keywordLanguage} onChange={e => setKeywordLanguage(e.target.value)} placeholder="en" />
            <Button onClick={handleKeywordResearch} disabled={keywordLoading || !keywordTopic}>
              {keywordLoading ? "Researching..." : "Research Keywords"}
            </Button>

            {keywordResult && (
              <div className="space-y-4 pt-4 border-t border-border">
                <h3 className="font-medium text-fillip-purple-700">Results</h3>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div>
                    <label className="block text-xs text-fillip-purple-500">Primary Keyword</label>
                    <p className="font-mono text-fillip-purple-800">{keywordResult.primary_keyword}</p>
                  </div>
                  <div>
                    <label className="block text-xs text-fillip-purple-500">Search Intent</label>
                    <p className="text-fillip-purple-800">{keywordResult.search_intent}</p>
                  </div>
                  <div>
                    <label className="block text-xs text-fillip-purple-500">Content Angle</label>
                    <p className="text-fillip-purple-800">{keywordResult.content_angle}</p>
                  </div>
                  <div>
                    <label className="block text-xs text-fillip-purple-500">Related Questions</label>
                    <ul className="list-disc list-inside text-sm text-fillip-purple-700 mt-1">
                      {keywordResult.related_questions?.map((q: string, i: number) => (
                        <li key={i}>{q}</li>
                      ))}
                    </ul>
                  </div>
                </div>
                <div>
                  <label className="block text-xs text-fillip-purple-500">Secondary Keywords</label>
                  <div className="flex flex-wrap gap-2 mt-1">
                    {keywordResult.secondary_keywords?.map((k: string, i: number) => (
                      <Badge key={i} variant="info">{k}</Badge>
                    ))}
                  </div>
                </div>
                <Button variant="secondary" onClick={useKeywordsResult}>
                  Use for Metadata Generation
                </Button>
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {activeTab === "metadata" && (
        <Card>
          <CardHeader>
            <CardTitle>Generate SEO Metadata</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 max-w-2xl">
            <Input label="Title" value={metaTitle} onChange={e => setMetaTitle(e.target.value)} placeholder="Blog title" />
            <Textarea label="Body (Markdown)" value={metaBody} onChange={e => setMetaBody(e.target.value)} placeholder="Blog content in markdown..." rows={8} />
            {metaKeywords ? (
              <div className="p-3 bg-fillip-purple-50 rounded">
                <p className="text-sm font-medium text-fillip-purple-700">Using keywords from research:</p>
                <p className="text-sm text-fillip-purple-800 font-mono">Primary: {metaKeywords.primary_keyword}</p>
                <p className="text-sm text-fillip-purple-800">Secondary: {metaKeywords.secondary_keywords?.join(", ")}</p>
              </div>
            ) : (
              <p className="text-sm text-fillip-purple-500">No keywords loaded. Research keywords first or enter manually.</p>
            )}
            <Input label="Category" value={metaCategory} onChange={e => setMetaCategory(e.target.value)} placeholder="AI Automation" />
            <Input label="Excerpt" value={metaExcerpt} onChange={e => setMetaExcerpt(e.target.value)} placeholder="Short description" />
            <Button onClick={handleGenerateMetadata} disabled={metaLoading || !metaTitle || !metaBody || !metaKeywords}>
              {metaLoading ? "Generating..." : "Generate Metadata"}
            </Button>

            {metaResult && (
              <div className="space-y-4 pt-4 border-t border-border">
                <h3 className="font-medium text-fillip-purple-700">Generated Metadata</h3>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div>
                    <label className="block text-xs text-fillip-purple-500">Meta Title</label>
                    <p className="font-mono text-fillip-purple-800">{metaResult.meta_title}</p>
                  </div>
                  <div>
                    <label className="block text-xs text-fillip-purple-500">Slug</label>
                    <p className="font-mono text-fillip-purple-800">{metaResult.slug}</p>
                  </div>
                  <div>
                    <label className="block text-xs text-fillip-purple-500">Focus Keyword</label>
                    <p className="font-mono text-fillip-purple-800">{metaResult.focus_keyword}</p>
                  </div>
                  <div>
                    <label className="block text-xs text-fillip-purple-500">Schema Type</label>
                    <p className="text-fillip-purple-800">{metaResult.schema_type}</p>
                  </div>
                </div>
                <div>
                  <label className="block text-xs text-fillip-purple-500">Meta Description</label>
                  <p className="text-fillip-purple-800">{metaResult.meta_description}</p>
                </div>
                <div>
                  <label className="block text-xs text-fillip-purple-500">OG Title</label>
                  <p className="font-mono text-fillip-purple-800">{metaResult.og_title}</p>
                </div>
                <div>
                  <label className="block text-xs text-fillip-purple-500">OG Description</label>
                  <p className="text-fillip-purple-800">{metaResult.og_description}</p>
                </div>
                <div>
                  <label className="block text-xs text-fillip-purple-500">Tags</label>
                  <div className="flex flex-wrap gap-2 mt-1">
                    {metaResult.tags?.map((t: string, i: number) => (
                      <Badge key={i} variant="default">{t}</Badge>
                    ))}
                  </div>
                </div>
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {activeTab === "audit" && (
        <Card>
          <CardHeader>
            <CardTitle>SEO Audit</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 max-w-2xl">
            <Input label="Title" value={auditTitle} onChange={e => setAuditTitle(e.target.value)} placeholder="Blog title" />
            <Textarea label="Body (Markdown)" value={auditBody} onChange={e => setAuditBody(e.target.value)} placeholder="Blog content..." rows={6} />
            <Input label="Focus Keyword" value={auditFocusKeyword} onChange={e => setAuditFocusKeyword(e.target.value)} placeholder="primary keyword" />
            <Input label="Category" value={auditCategory} onChange={e => setAuditCategory(e.target.value)} placeholder="AI Automation" />
            <Input label="Excerpt" value={auditExcerpt} onChange={e => setAuditExcerpt(e.target.value)} placeholder="Short description" />
            <Input label="Secondary Keywords (comma-separated)" value={auditSecondary} onChange={e => setAuditSecondary(e.target.value)} placeholder="keyword1, keyword2" />
            <Button onClick={handleAudit} disabled={auditLoading || !auditTitle || !auditBody || !auditFocusKeyword}>
              {auditLoading ? "Auditing..." : "Run Audit"}
            </Button>

            {auditResult && (
              <div className="space-y-4 pt-4 border-t border-border">
                <h3 className="font-medium text-fillip-purple-700">Audit Results</h3>
                <div className="flex items-center gap-4">
                  <div className={`text-3xl font-bold ${auditResult.passed ? "text-green-600" : "text-red-600"}`}>
                    {auditResult.score}/100
                  </div>
                  <Badge variant={auditResult.passed ? "success" : "danger"}>
                    {auditResult.passed ? "Passed" : "Needs Improvement"}
                  </Badge>
                </div>
                {auditResult.issues?.length && (
                  <div>
                    <label className="block text-sm font-medium text-fillip-purple-700 mb-2">Issues</label>
                    <ul className="list-disc list-inside text-sm text-red-700 space-y-1">
                      {auditResult.issues.map((issue: string, i: number) => (
                        <li key={i}>{issue}</li>
                      ))}
                    </ul>
                  </div>
                )}
                {auditResult.suggestions?.length && (
                  <div>
                    <label className="block text-sm font-medium text-fillip-purple-700 mb-2">Suggestions</label>
                    <ul className="list-disc list-inside text-sm text-fillip-purple-700 space-y-1">
                      {auditResult.suggestions.map((s: string, i: number) => (
                        <li key={i}>{s}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {activeTab === "optimize" && (
        <Card>
          <CardHeader>
            <CardTitle>SEO Optimize (Audit + Metadata)</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 max-w-2xl">
            <Input label="Title" value={optTitle} onChange={e => setOptTitle(e.target.value)} placeholder="Blog title" />
            <Textarea label="Body (Markdown)" value={optBody} onChange={e => setOptBody(e.target.value)} placeholder="Blog content..." rows={6} />
            <Input label="Focus Keyword" value={optFocusKeyword} onChange={e => setOptFocusKeyword(e.target.value)} placeholder="primary keyword" />
            <Input label="Category" value={optCategory} onChange={e => setOptCategory(e.target.value)} placeholder="AI Automation" />
            <Input label="Excerpt" value={optExcerpt} onChange={e => setOptExcerpt(e.target.value)} placeholder="Short description" />
            <Input label="Secondary Keywords (comma-separated)" value={optSecondary} onChange={e => setOptSecondary(e.target.value)} placeholder="keyword1, keyword2" />
            <Button onClick={handleOptimize} disabled={optLoading || !optTitle || !optBody || !optFocusKeyword}>
              {optLoading ? "Optimizing..." : "Optimize"}
            </Button>

            {optResult && (
              <div className="space-y-4 pt-4 border-t border-border">
                <h3 className="font-medium text-fillip-purple-700">Optimization Results</h3>
                <div className="flex items-center gap-4 mb-4">
                  <div className={`text-3xl font-bold ${optResult.audit.passed ? "text-green-600" : "text-red-600"}`}>
                    {optResult.audit.score}/100
                  </div>
                  <Badge variant={optResult.audit.passed ? "success" : "danger"}>
                    {optResult.audit.passed ? "Passed" : "Needs Improvement"}
                  </Badge>
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div>
                    <label className="block text-xs text-fillip-purple-500">Meta Title</label>
                    <p className="font-mono text-fillip-purple-800">{optResult.metadata.meta_title}</p>
                  </div>
                  <div>
                    <label className="block text-xs text-fillip-purple-500">Slug</label>
                    <p className="font-mono text-fillip-purple-800">{optResult.metadata.slug}</p>
                  </div>
                  <div>
                    <label className="block text-xs text-fillip-purple-500">Focus Keyword</label>
                    <p className="font-mono text-fillip-purple-800">{optResult.metadata.focus_keyword}</p>
                  </div>
                  <div>
                    <label className="block text-xs text-fillip-purple-500">Schema Type</label>
                    <p className="text-fillip-purple-800">{optResult.metadata.schema_type}</p>
                  </div>
                </div>
                <div>
                  <label className="block text-xs text-fillip-purple-500">Meta Description</label>
                  <p className="text-fillip-purple-800">{optResult.metadata.meta_description}</p>
                </div>
                {optResult.audit.issues?.length && (
                  <div>
                    <label className="block text-sm font-medium text-fillip-purple-700 mb-2">Audit Issues</label>
                    <ul className="list-disc list-inside text-sm text-red-700 space-y-1">
                      {optResult.audit.issues.map((issue: string, i: number) => (
                        <li key={i}>{issue}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  )
}