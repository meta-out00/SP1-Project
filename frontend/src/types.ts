export type ProviderMode = "openai_compatible" | "dynamic_json";
export type AuthMode = "none" | "bearer" | "header" | "query";

export interface AdminLoginResponse {
  access_token: string;
  token_type: string;
  expires_in_minutes: number;
}

export interface Provider {
  id: number;
  name: string;
  mode: ProviderMode;
  base_url: string;
  endpoint_path: string;
  auth_mode: AuthMode;
  auth_key_name: string | null;
  has_api_key: boolean;
  timeout_seconds: number;
  mapping: Record<string, unknown>;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface ProviderCreate {
  name: string;
  mode: ProviderMode;
  base_url: string;
  endpoint_path: string;
  auth_mode: AuthMode;
  auth_key_name?: string | null;
  api_key?: string | null;
  timeout_seconds: number;
  mapping: Record<string, unknown>;
  is_active: boolean;
}

export interface Model {
  id: number;
  provider_id: number;
  provider_name: string;
  model_name: string;
  display_name: string | null;
  real_model_name: string;
  is_default: boolean;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface ModelCreate {
  provider_id: number;
  model_name: string;
  display_name?: string | null;
  real_model_name: string;
  is_default: boolean;
  is_active: boolean;
}

export interface Role {
  id: number;
  name: string;
  display_name: string;
  default_quota_period: "daily" | "monthly";
  default_quota_timezone: string;
  default_quota_limit: number;
  default_rpm_limit: number | null;
  is_active: boolean;
  model_ids: number[];
  model_names: string[];
  created_at: string;
  updated_at: string;
}

export interface RoleCreate {
  name: string;
  display_name?: string | null;
  default_quota_period: "daily" | "monthly";
  default_quota_timezone: string;
  default_quota_limit: number;
  default_rpm_limit: number | null;
  is_active: boolean;
  model_ids: number[];
}

export interface ApiKey {
  id: number;
  owner_label: string;
  key_prefix: string;
  role_id: number;
  role_name: string;
  quota_period: "daily" | "monthly";
  quota_timezone: string;
  quota_limit: number;
  quota_used: number;
  quota_reset_at: string | null;
  rpm_limit: number | null;
  expires_at: string | null;
  is_active: boolean;
  revoked_at: string | null;
  last_used_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ApiKeyCreated extends ApiKey {
  api_key: string;
}

export interface ApiKeyCreate {
  owner_label: string;
  role_id: number;
  quota_period?: "daily" | "monthly" | null;
  quota_timezone?: string | null;
  quota_limit?: number | null;
  rpm_limit?: number | null;
  expires_at?: string | null;
}

export interface RequestLog {
  id: number;
  request_id: string;
  api_key_id: number | null;
  model_id: number | null;
  provider_id: number | null;
  input_tokens: number;
  output_tokens: number;
  status_code: number;
  error_code: string | null;
  latency_ms: number;
  is_stream: boolean;
  created_at: string;
}

export interface ProviderTestResult {
  ok: boolean;
  provider: string;
  mode: ProviderMode;
  latency_ms: number;
  status_code?: number;
  error?: Record<string, unknown>;
  model?: string;
  content?: string;
  finish_reason?: string;
  usage?: Record<string, number>;
}
