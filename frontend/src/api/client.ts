import type {
  AdminLoginResponse,
  ApiKey,
  ApiKeyCreate,
  ApiKeyCreated,
  Model,
  ModelCreate,
  Provider,
  ProviderCreate,
  ProviderTestResult,
  RequestLog,
  Role,
  RoleCreate,
} from "../types";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "";

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function request<T>(
  path: string,
  init: RequestInit = {},
  authenticated = true,
): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const token = localStorage.getItem("sp1-admin-token");
  if (authenticated && token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(
      "เชื่อมต่อ API ไม่ได้ ตรวจสอบว่า backend ทำงานอยู่ที่พอร์ต 8000",
      0,
    );
  }

  const raw = await response.text();
  let payload: unknown;
  try {
    payload = raw ? JSON.parse(raw) : null;
  } catch {
    payload = raw;
  }
  if (!response.ok) {
    if (response.status === 401 && authenticated) {
      window.dispatchEvent(new Event("sp1:unauthorized"));
    }
    throw new ApiError(errorMessage(payload, response.status), response.status);
  }
  return payload as T;
}

function errorMessage(payload: unknown, status: number): string {
  if (payload && typeof payload === "object") {
    const record = payload as Record<string, unknown>;
    if (typeof record.message === "string") return record.message;
    if (typeof record.detail === "string") return record.detail;
    if (Array.isArray(record.detail)) {
      return record.detail
        .map((item) => {
          if (item && typeof item === "object") {
            const error = item as Record<string, unknown>;
            const location = Array.isArray(error.loc)
              ? error.loc.slice(1).join(".")
              : "";
            return `${location ? `${location}: ` : ""}${String(error.msg ?? "ข้อมูลไม่ถูกต้อง")}`;
          }
          return String(item);
        })
        .join(" · ");
    }
    if (typeof record.error === "string") return record.error;
  }
  return `คำขอไม่สำเร็จ (HTTP ${status})`;
}

function jsonBody(value: unknown): RequestInit {
  return { method: "POST", body: JSON.stringify(value) };
}

export const api = {
  health() {
    return request<{ status: string }>("/health", {}, false);
  },
  login(username: string, password: string) {
    return request<AdminLoginResponse>(
      "/admin/login",
      jsonBody({ username, password }),
      false,
    );
  },
  providers() {
    return request<Provider[]>("/admin/providers");
  },
  createProvider(body: ProviderCreate) {
    return request<Provider>("/admin/providers", jsonBody(body));
  },
  deleteProvider(id: number) {
    return request<void>(`/admin/providers/${id}`, { method: "DELETE" });
  },
  testProvider(id: number, model: string, message: string) {
    return request<ProviderTestResult>(
      `/admin/providers/${id}/test`,
      jsonBody({ model, message }),
    );
  },
  models() {
    return request<Model[]>("/admin/models");
  },
  createModel(body: ModelCreate) {
    return request<Model>("/admin/models", jsonBody(body));
  },
  deleteModel(id: number) {
    return request<void>(`/admin/models/${id}`, { method: "DELETE" });
  },
  roles() {
    return request<Role[]>("/admin/roles");
  },
  createRole(body: RoleCreate) {
    return request<Role>("/admin/roles", jsonBody(body));
  },
  deleteRole(id: number) {
    return request<void>(`/admin/roles/${id}`, { method: "DELETE" });
  },
  apiKeys() {
    return request<ApiKey[]>("/admin/api-keys");
  },
  createApiKey(body: ApiKeyCreate) {
    return request<ApiKeyCreated>("/admin/api-keys", jsonBody(body));
  },
  revokeApiKey(id: number) {
    return request<ApiKey>(`/admin/api-keys/${id}/revoke`, {
      method: "POST",
    });
  },
  usageLogs(filters: {
    limit?: number;
    offset?: number;
    api_key_id?: number;
    model_id?: number;
    status_code?: number;
    error_code?: string;
  }) {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) {
      if (value !== undefined && value !== "") params.set(key, String(value));
    }
    return request<RequestLog[]>(`/admin/usage-logs?${params.toString()}`);
  },
};
