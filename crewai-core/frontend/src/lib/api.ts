import type {
  Conversation,
  ConversationSummary,
  DocumentPreview,
  FlowGraph,
  OcrMode,
  UploadConfig,
  UploadJob,
  Health,
  McpCallResult,
  McpServer,
  McpToolList,
  RagDocument,
  RagMode,
  RagSearchResponse,
  RagStatus,
  Sample,
  TraceEvent,
} from './types'

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message)
  }
}

async function request<T>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  const { json, ...rest } = init ?? {}
  const res = await fetch(`/api${path}`, {
    ...rest,
    headers: json !== undefined ? { 'content-type': 'application/json' } : rest.headers,
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  })
  if (res.status === 401) {
    // public deployment: the session expired -> back to the landing page with the login form
    const body = await res.clone().json().catch(() => null)
    if (body?.detail?.reason === 'login_required') {
      window.location.assign('/')
      throw new ApiError(401, body.detail.message)
    }
  }
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body = await res.json()
      // 429 from the guardrails: {detail: {message, reason, retry_after}} -> the Persian message
      detail =
        typeof body.detail === 'string'
          ? body.detail
          : typeof body.detail?.message === 'string'
            ? body.detail.message
            : JSON.stringify(body.detail ?? body)
    } catch {
      /* not json */
    }
    throw new ApiError(res.status, detail)
  }
  return res.json() as Promise<T>
}

export const api = {
  health: () => request<Health>('/health'),
  samples: () => request<Sample[]>('/samples'),
  flowGraph: () => request<FlowGraph>('/flow/graph'),

  conversations: () => request<ConversationSummary[]>('/conversations'),
  conversation: (id: string) => request<Conversation>(`/conversations/${id}`),
  createConversation: (studentId = '') =>
    request<Conversation>('/conversations', { method: 'POST', json: { student_id: studentId } }),
  updateConversation: (id: string, patch: { title?: string; student_id?: string }) =>
    request<Conversation>(`/conversations/${id}`, { method: 'PATCH', json: patch }),
  deleteConversation: (id: string) => request<{ deleted: boolean }>(`/conversations/${id}`, { method: 'DELETE' }),

  chat: (message: string, conversationId: string | null, studentId: string) =>
    request<{ run: { id: string }; conversation: Conversation }>('/chat', {
      method: 'POST',
      json: { message, conversation_id: conversationId, student_id: studentId },
    }),
  run: (id: string) => request<{ status: string; events: TraceEvent[] }>(`/runs/${id}`),
  answerInput: (runId: string, answer: Record<string, unknown>) =>
    request<{ accepted: boolean }>(`/runs/${runId}/input`, { method: 'POST', json: answer }),

  mcpServers: () => request<{ servers: McpServer[]; allow_stdio: boolean }>('/mcp/servers'),
  addMcpServer: (server: Record<string, unknown>) =>
    request<McpServer>('/mcp/servers', { method: 'POST', json: server }),
  removeMcpServer: (id: string) => request<{ deleted: boolean }>(`/mcp/servers/${id}`, { method: 'DELETE' }),
  mcpTools: (id: string) => request<McpToolList>(`/mcp/servers/${id}/tools`),
  callMcpTool: (
    id: string,
    body: { tool: string; arguments: Record<string, unknown>; student_id: string; conversation_id?: string | null },
  ) => request<McpCallResult>(`/mcp/servers/${id}/call`, { method: 'POST', json: body }),

  ragStatus: () => request<RagStatus>('/rag/status'),
  ragDocuments: () => request<RagDocument[]>('/rag/documents'),
  ragSearch: (body: { query: string; mode?: RagMode; domains?: string[]; top_k?: number; rerank?: boolean; expand?: boolean }) =>
    request<RagSearchResponse>('/rag/search', { method: 'POST', json: body }),
  ragIngest: (force = false) => request<Record<string, any>>('/rag/ingest', { method: 'POST', json: { force } }),

  uploadConfig: () => request<UploadConfig>('/rag/uploads/config'),
  uploadDocument: (file: File, domains: string[], title: string, ocr: OcrMode) => {
    const form = new FormData()
    form.append('file', file)
    form.append('domains', domains.join(','))
    form.append('title', title)
    form.append('ocr', ocr)
    return request<UploadJob>('/rag/documents', { method: 'POST', body: form })
  },
  /** Add a web page: fetched by the server with SSRF protection, hidden text removed and scanned. */
  addDocumentUrl: (url: string, domains: string[], title: string) =>
    request<UploadJob>('/rag/documents/url', { method: 'POST', json: { url, domains, title } }),
  uploadJobs: () => request<UploadJob[]>('/rag/jobs'),
  documentPreview: (docId: string) => request<DocumentPreview>(`/rag/preview?doc_id=${encodeURIComponent(docId)}`),
  reprocessDocument: (docId: string, ocr?: OcrMode) =>
    request<UploadJob>('/rag/reprocess', { method: 'POST', json: { doc_id: docId, ocr } }),
  deleteDocument: (docId: string) =>
    request<{ deleted: boolean }>(`/rag/documents?doc_id=${encodeURIComponent(docId)}`, { method: 'DELETE' }),
}
