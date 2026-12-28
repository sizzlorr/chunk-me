import type {
  AdminUsageResponse,
  ArenaBenchmarksResponse,
  ArenaRunRead,
  BenchmarkReportCreate,
  BenchmarkReportDetail,
  BenchmarkReportSummary,
  BenchmarkReportUpdate,
  ChunkingConfig,
  ConfigPreset,
  ConfigPresetCreate,
  ConfigPresetUpdate,
  DocumentSummary,
  IndexJobStatus,
  ModelCatalogItem,
  PresetKind,
  ProdPublishConfigResponse,
  ProfilerStateResponse,
  PublishToProdRequest,
  PublishToProdResponse,
  SessionRole,
  SuggestQuestionsResponse,
  TokenResponse,
  UploadDocumentResponse,
  VectorProjectionResponse,
} from "./types";

const TOKEN_KEY = "chunkme_jwt";
const SESSION_KEY = "chunkme_session_id";
const ROLE_KEY = "chunkme_role";

export interface StoredAuth {
  token: string;
  sessionId: string;
  role: SessionRole;
}

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
    this.detail = detail;
  }
}

let inMemoryAuth: StoredAuth | null = null;

export function loadStoredAuth(): StoredAuth | null {
  try {
    const token = sessionStorage.getItem(TOKEN_KEY);
    const sessionId = sessionStorage.getItem(SESSION_KEY);
    const role = sessionStorage.getItem(ROLE_KEY) as SessionRole | null;
    if (!token || !sessionId || (role !== "demo" && role !== "admin")) {
      return inMemoryAuth;
    }
    const stored = { token, sessionId, role };
    inMemoryAuth = stored;
    return stored;
  } catch {
    return inMemoryAuth;
  }
}

export function saveStoredAuth(auth: StoredAuth): void {
  inMemoryAuth = auth;
  try {
    sessionStorage.setItem(TOKEN_KEY, auth.token);
    sessionStorage.setItem(SESSION_KEY, auth.sessionId);
    sessionStorage.setItem(ROLE_KEY, auth.role);
  } catch {
    // Ignore storage write failures (e.g. sandboxed iframe privacy settings).
  }
}

export function clearStoredAuth(): void {
  inMemoryAuth = null;
  try {
    sessionStorage.removeItem(TOKEN_KEY);
    sessionStorage.removeItem(SESSION_KEY);
    sessionStorage.removeItem(ROLE_KEY);
  } catch {
    // Ignore storage removal failures.
  }
}

let unauthorizedHandler: (() => void) | null = null;

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}

export function triggerUnauthorized(): void {
  if (unauthorizedHandler) {
    unauthorizedHandler();
  }
}

async function parseErrorDetail(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown; message?: unknown };
    if (typeof body.detail === "string") {
      return body.detail;
    }
    if (typeof body.message === "string") {
      return body.message;
    }
  } catch {
    // ignore JSON parse failure
  }
  return `Request failed with HTTP ${response.status}`;
}

async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const auth = loadStoredAuth();
  const headers = new Headers(init.headers);
  if (auth && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${auth.token}`);
  }
  if (!(init.body instanceof FormData) && init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(path, { ...init, headers });
  if (!response.ok) {
    if (response.status === 401 && auth && unauthorizedHandler) {
      unauthorizedHandler();
    }
    throw new ApiError(response.status, await parseErrorDetail(response));
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

async function apiFetchOptionalAuth<T>(path: string, init: RequestInit = {}): Promise<T> {
  const auth = loadStoredAuth();
  const headers = new Headers(init.headers);
  const sentAuth = Boolean(auth && !headers.has("Authorization"));
  if (auth && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${auth.token}`);
  }
  if (!(init.body instanceof FormData) && init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  let response = await fetch(path, { ...init, headers });
  if (response.status === 401 && sentAuth) {
    if (unauthorizedHandler) {
      unauthorizedHandler();
    }
    const anonymousHeaders = new Headers(init.headers);
    anonymousHeaders.delete("Authorization");
    response = await fetch(path, { ...init, headers: anonymousHeaders });
  }
  if (!response.ok) {
    throw new ApiError(response.status, await parseErrorDetail(response));
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export const apiClient = {
  async login(passcode: string): Promise<TokenResponse> {
    return apiFetch<TokenResponse>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ passcode }),
    });
  },

  async listDocuments(): Promise<DocumentSummary[]> {
    return apiFetch<DocumentSummary[]>("/api/v1/documents");
  },

  async getDocument(documentId: string): Promise<DocumentSummary> {
    return apiFetch<DocumentSummary>(`/api/v1/documents/${documentId}`);
  },

  async getDocumentProfilerState(documentId: string): Promise<ProfilerStateResponse> {
    return apiFetch<ProfilerStateResponse>(`/api/v1/documents/${documentId}/profiler`);
  },

  async dismissDocumentProfiler(documentId: string): Promise<void> {
    await apiFetch<void>(`/api/v1/documents/${documentId}/profiler`, {
      method: "DELETE",
    });
  },

  async deleteDocument(documentId: string): Promise<void> {
    await apiFetch<void>(`/api/v1/documents/${documentId}`, {
      method: "DELETE",
    });
  },

  async uploadDocument(file: File): Promise<UploadDocumentResponse> {
    const formData = new FormData();
    formData.append("file", file);
    return apiFetch<UploadDocumentResponse>("/api/v1/documents/upload", {
      method: "POST",
      body: formData,
    });
  },

  async approveDocumentIndex(
    documentId: string,
    config: ChunkingConfig,
    name?: string | null
  ): Promise<IndexJobStatus> {
    const cleanedName = name?.trim() ? name.trim() : null;
    return apiFetch<IndexJobStatus>(`/api/v1/documents/${documentId}/approve`, {
      method: "POST",
      body: JSON.stringify(cleanedName ? { config, name: cleanedName } : { config }),
    });
  },

  async createDocumentIndex(
    documentId: string,
    config: ChunkingConfig,
    name?: string | null
  ): Promise<IndexJobStatus> {
    const cleanedName = name?.trim() ? name.trim() : null;
    return apiFetch<IndexJobStatus>(`/api/v1/documents/${documentId}/indexes`, {
      method: "POST",
      body: JSON.stringify(cleanedName ? { config, name: cleanedName } : { config }),
    });
  },

  async suggestQuestions(
    documentId: string,
    options: { forceRefresh?: boolean } = {}
  ): Promise<SuggestQuestionsResponse> {
    return apiFetch<SuggestQuestionsResponse>(
      `/api/v1/documents/${documentId}/suggest-questions`,
      {
        method: "POST",
        body: JSON.stringify({ force_refresh: Boolean(options.forceRefresh) }),
      }
    );
  },

  async getIndexStatus(indexId: string): Promise<IndexJobStatus> {
    return apiFetch<IndexJobStatus>(`/api/v1/indexes/${indexId}`);
  },

  async updateIndex(indexId: string, body: { name: string | null }): Promise<IndexJobStatus> {
    return apiFetch<IndexJobStatus>(`/api/v1/indexes/${indexId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    });
  },

  async updateDocumentInstructions(
    documentId: string,
    customInstructions: string | null
  ): Promise<DocumentSummary> {
    return apiFetch<DocumentSummary>(
      `/api/v1/documents/${encodeURIComponent(documentId)}/instructions`,
      {
        method: "PATCH",
        body: JSON.stringify({ custom_instructions: customInstructions }),
      }
    );
  },

  async deleteIndex(indexId: string): Promise<void> {
    await apiFetch<void>(`/api/v1/indexes/${indexId}`, {
      method: "DELETE",
    });
  },

  async retryIndex(indexId: string): Promise<IndexJobStatus> {
    return apiFetch<IndexJobStatus>(`/api/v1/indexes/${indexId}/retry`, {
      method: "POST",
    });
  },

  async getIndexProjection(
    documentId: string,
    indexId: string,
    query?: string | null,
    signal?: AbortSignal
  ): Promise<VectorProjectionResponse> {
    const trimmed = query?.trim();
    const suffix = trimmed ? `?query=${encodeURIComponent(trimmed)}` : "";
    return apiFetch<VectorProjectionResponse>(
      `/api/v1/documents/${encodeURIComponent(documentId)}/indexes/${encodeURIComponent(indexId)}/projection${suffix}`,
      { signal }
    );
  },

  async listModels(): Promise<ModelCatalogItem[]> {
    return apiFetch<ModelCatalogItem[]>("/api/v1/models");
  },

  async listArenaRuns(
    documentId: string,
    options: { limit?: number; beforeCreatedAt?: string; beforeId?: string } = {}
  ): Promise<ArenaRunRead[]> {
    const params = new URLSearchParams({
      document_id: documentId,
      limit: String(options.limit ?? 20),
    });
    if (options.beforeCreatedAt) {
      params.set("before_created_at", options.beforeCreatedAt);
    }
    if (options.beforeId) {
      params.set("before_id", options.beforeId);
    }
    return apiFetch<ArenaRunRead[]>(`/api/v1/arena/runs?${params.toString()}`);
  },

  async clearArenaRuns(documentId: string): Promise<void> {
    await apiFetch<void>(`/api/v1/arena/runs?document_id=${encodeURIComponent(documentId)}`, {
      method: "DELETE",
    });
  },

  async deleteArenaRun(runId: string): Promise<void> {
    await apiFetch<void>(`/api/v1/arena/runs/${runId}`, {
      method: "DELETE",
    });
  },

  async getArenaBenchmarks(
    documentId: string,
    instructionsFilter: "all" | "baseline" | "prompted" = "all"
  ): Promise<ArenaBenchmarksResponse> {
    const params = new URLSearchParams({ document_id: documentId });
    if (instructionsFilter !== "all") {
      params.set("instructions_filter", instructionsFilter);
    }
    return apiFetch<ArenaBenchmarksResponse>(`/api/v1/arena/benchmarks?${params.toString()}`);
  },

  async getAdminUsage(): Promise<AdminUsageResponse> {
    return apiFetch<AdminUsageResponse>("/api/v1/admin/usage");
  },

  async getProdPublishConfig(): Promise<ProdPublishConfigResponse> {
    return apiFetch<ProdPublishConfigResponse>("/api/v1/admin/prod-publish-config");
  },

  async publishResultToProd(
    idOrSlug: string,
    body: PublishToProdRequest
  ): Promise<PublishToProdResponse> {
    return apiFetch<PublishToProdResponse>(
      `/api/v1/results/${encodeURIComponent(idOrSlug)}/publish-to-prod`,
      {
        method: "POST",
        body: JSON.stringify(body),
      }
    );
  },

  async listResults(limit = 50): Promise<BenchmarkReportSummary[]> {
    return apiFetchOptionalAuth<BenchmarkReportSummary[]>(
      `/api/v1/results?limit=${encodeURIComponent(String(limit))}`
    );
  },

  async getResult(idOrSlug: string): Promise<BenchmarkReportDetail> {
    return apiFetchOptionalAuth<BenchmarkReportDetail>(
      `/api/v1/results/${encodeURIComponent(idOrSlug)}`
    );
  },

  async createResult(body: BenchmarkReportCreate): Promise<BenchmarkReportDetail> {
    return apiFetch<BenchmarkReportDetail>("/api/v1/results", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },

  async updateResult(
    idOrSlug: string,
    body: BenchmarkReportUpdate
  ): Promise<BenchmarkReportDetail> {
    return apiFetch<BenchmarkReportDetail>(
      `/api/v1/results/${encodeURIComponent(idOrSlug)}`,
      {
        method: "PATCH",
        body: JSON.stringify(body),
      }
    );
  },

  async deleteResult(idOrSlug: string): Promise<void> {
    await apiFetch<void>(`/api/v1/results/${encodeURIComponent(idOrSlug)}`, {
      method: "DELETE",
    });
  },

  async listPresets(kind?: PresetKind): Promise<ConfigPreset[]> {
    const query = kind ? `?kind=${encodeURIComponent(kind)}` : "";
    return apiFetch<ConfigPreset[]>(`/api/v1/presets${query}`);
  },

  async createPreset(body: ConfigPresetCreate): Promise<ConfigPreset> {
    return apiFetch<ConfigPreset>("/api/v1/presets", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },

  async updatePreset(presetId: string, body: ConfigPresetUpdate): Promise<ConfigPreset> {
    return apiFetch<ConfigPreset>(`/api/v1/presets/${encodeURIComponent(presetId)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    });
  },

  async deletePreset(presetId: string): Promise<void> {
    await apiFetch<void>(`/api/v1/presets/${encodeURIComponent(presetId)}`, {
      method: "DELETE",
    });
  },

  async fetchFigureBlobUrl(
    documentId: string,
    figureId: string,
    signal?: AbortSignal
  ): Promise<string> {
    const auth = loadStoredAuth();
    const headers = new Headers();
    if (auth) {
      headers.set("Authorization", `Bearer ${auth.token}`);
    }
    const response = await fetch(
      `/api/v1/documents/${encodeURIComponent(documentId)}/figures/${encodeURIComponent(figureId)}/image`,
      { headers, signal }
    );
    if (!response.ok) {
      if (response.status === 401 && auth && unauthorizedHandler) {
        unauthorizedHandler();
      }
      throw new ApiError(response.status, await parseErrorDetail(response));
    }
    const blob = await response.blob();
    return URL.createObjectURL(blob);
  },
};
