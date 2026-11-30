export type Role = 'user' | 'assistant' | 'tool'
export type RunStatus = 'running' | 'waiting_input' | 'completed' | 'failed'

export interface ToolCallRecord {
  server: string
  server_id: string
  hub?: string | null
  service?: string | null
  tool: string
  tool_title?: string | null
  arguments: Record<string, unknown>
  is_error: boolean
  content: McpContent[]
  notes: string[]
}

export interface Message {
  id: string
  role: Role
  content: string
  created_at: number
  run_id?: string
  status?: RunStatus
  handled_by?: string
  category?: string | null
  error?: string
  tool_call?: ToolCallRecord
  mcp_calls?: McpCallSummary[]
  /** Knowledge-base searches made while answering (sources of the answer). */
  knowledge?: KnowledgeSearch[]
}

// ------------------------------------------------------------------ RAG
export type RagMode = 'hybrid' | 'semantic' | 'keyword'

/** One retrieved chunk (POST /api/rag/search and rag_search_completed events). */
export interface RagResult {
  id?: string
  doc_id: string
  title: string
  section: string
  page?: number | null
  domain?: string[]
  text: string
  citation: string
  score: number
  rerank_score?: number | null
  fused_score?: number
  fused_rank?: number | null
  semantic_score?: number | null
  semantic_rank?: number | null
  keyword_score?: number | null
  keyword_rank?: number | null
}

export interface RagCandidate {
  id: string
  title: string
  section: string
  semantic_rank: number | null
  semantic_score: number | null
  keyword_rank: number | null
  keyword_score: number | null
  fused_rank: number | null
  rerank_score: number | null
  selected: boolean
}

export interface RagDiagnostics {
  normalized_query: string
  keyword_terms: string[]
  expansions: string[]
  expansion_error?: string
  rerank_query?: string
  rerank_error?: string
  reranker?: string | null
  reranked?: number
  threshold?: number
  domains?: string[] | null
  backend: string
  candidates: number
  branches: { semantic: number; keyword: number }
  candidate_list: RagCandidate[]
  timings: Record<string, number>
}

export interface RagSearchResponse {
  query: string
  mode: RagMode
  results: RagResult[]
  diagnostics: RagDiagnostics
}

/** Saved with an assistant message: which searches fed the answer. */
export interface KnowledgeSearch {
  id: string
  query: string
  mode: RagMode
  caller?: string | null
  results: Pick<RagResult, 'citation' | 'doc_id' | 'title' | 'section' | 'page' | 'text' | 'score' | 'rerank_score'>[]
}

export interface ExtractionSummary {
  kind: string
  pages: number
  methods: Record<string, number>
  ocr_pages: number
  score: number | null
  ocr_engine: string | null
  warnings: number
}

export interface RagDocument {
  doc_id: string
  title: string
  domain: string[]
  chunks: number
  pages?: number | null
  indexed: boolean
  indexed_at?: string | null
  doc_hash: string
  uploaded?: boolean
  original_name?: string | null
  uploaded_at?: string | null
  ocr?: OcrMode
  extraction?: ExtractionSummary | null
}

export type OcrMode = 'auto' | 'local' | 'cloud' | 'off'

export interface UploadConfig {
  max_mb: number
  types: string[]
  ocr_default: 'local' | 'cloud'
  cloud_allowed: boolean
  ocr_modes: OcrMode[]
}

export interface UploadJob {
  id: string
  doc_id: string
  filename: string
  status: 'queued' | 'extracting' | 'ocr' | 'indexing' | 'done' | 'failed'
  current: number
  total: number
  message: string
  error: string | null
  result: { chunks: number; title: string; extraction: ExtractionSummary | null } | null
  created_at: number
  updated_at: number
}

export interface PageReport {
  page: number
  method: string
  label: string
  score: number | null
  chars: number
  confidence: number | null
  warnings: string[]
  text: string
}

export interface DocumentPreview {
  doc_id: string
  title: string
  sections: { path: string[]; blocks: number }[]
  report: { kind: string; pages: PageReport[]; warnings: string[]; ocr_engine: string | null } | null
  summary: ExtractionSummary | null
}

export interface RagStatus {
  enabled: boolean
  app_env?: string
  backend?: string
  location?: string
  collection?: string
  embedding?: { provider: string; model: string }
  reranker?: { type: string; model: string; loaded: boolean | null; error: string | null }
  search_mode?: RagMode
  modes?: RagMode[]
  query_expansion?: boolean
  candidates?: number
  top_k?: number
  min_score?: number
  semantic_min_score?: number
  chunks?: number | null
  ready?: boolean
  last_ingest?: Record<string, any> | null
  error?: string | null
  startup_error?: string | null
}

/** One MCP tool call made by an agent while answering a message. */
export interface McpCallSummary {
  id: string
  hub?: string | null
  server?: string | null
  service?: string | null
  service_title?: string | null
  tool?: string | null
  tool_title?: string | null
  args?: unknown
  agent?: string | null
  status: 'running' | 'done' | 'failed'
  duration_ms?: number | null
  result?: unknown
  error?: string
}

export interface ConversationSummary {
  id: string
  title: string
  student_id: string
  created_at: number
  updated_at: number
  message_count: number
}

export interface Conversation extends Omit<ConversationSummary, 'message_count'> {
  messages: Message[]
}

/** One step reported by the backend (a CrewAI event or a run lifecycle event). */
export interface TraceEvent {
  id: string
  n: number
  parent: string | null
  start?: string | null
  seq?: number | null
  ts: number
  type: string
  agent?: string | null
  task?: string | null
  data: Record<string, any>
}

export interface InputRequest {
  request_id: string
  kind: 'student_id' | 'human_review'
  question: string
  attempt?: number
  max_attempts?: number
  message?: string
  assessment?: {
    complaint_type: string
    severity: string
    summary: string
    key_points: string[]
    recommendation: string
  }
  choices?: string[]
}

export interface Sample {
  key: string
  title: string
  message: string
}

export interface Health {
  status: string
  model: string
  openai_key: boolean
  finance_mcp: string
  hr_mcp?: string
  mcp_hub?: { name: string; url: string } | null
  mcp_allow_stdio: boolean
  rag?: { backend: string | null; ready: boolean; error: string | null } | null
}

export interface FlowNode {
  id: string
  type: 'start' | 'listen' | 'router'
  is_router: boolean
  router_paths: string[]
  trigger_methods: string[]
  label: string
  team?: 'intake' | 'router' | 'technical' | 'law' | 'finance' | 'hr' | 'human'
  crew?: string
  agents?: string[]
  knowledge?: string[]
  mcp?: string[]
  mcp_tools?: string[]
  description?: string
}

export interface FlowEdge {
  id: string
  source: string
  target: string
  label: string | null
  is_router_path: boolean
}

export interface FlowGraph {
  name: string
  nodes: FlowNode[]
  edges: FlowEdge[]
  start_methods: string[]
  router_methods: string[]
}

export interface McpServer {
  id: string
  name: string
  description: string
  builtin: boolean
  transport: 'http' | 'sse' | 'stdio'
  url?: string
  command?: string
  args?: string[]
  headers: string[]
  env: string[]
  location?: string
  used_by?: string[]
  hub?: string | null
  service?: string | null
  allowed_tools?: string[]
  pinned_argument?: string
}

export interface JsonSchema {
  type?: string | string[]
  properties?: Record<string, JsonSchema>
  required?: string[]
  description?: string
  title?: string
  enum?: unknown[]
  default?: unknown
  anyOf?: JsonSchema[]
  items?: JsonSchema
}

export interface McpTool {
  name: string
  title?: string | null
  description: string
  input_schema: JsonSchema
}

export interface McpToolList {
  server: string
  tools: McpTool[]
  hidden_tools: string[]
}

export type McpContent = { type: 'json'; value: unknown } | { type: 'text'; value: string } | { type: string; value: unknown }

export interface McpCallResult {
  server: string
  tool: string
  title?: string | null
  arguments: Record<string, unknown>
  is_error: boolean
  content: McpContent[]
  structured: unknown
  notes: string[]
}
