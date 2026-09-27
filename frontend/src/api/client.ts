import { readStoredIdentity, type IdentityKind } from "./identity-storage";
import type { ApiErrorResponse } from "../types/api";

const configuredBaseUrl = import.meta.env.VITE_API_BASE_URL?.replace(/\/+$/, "");
const API_BASE_URL = import.meta.env.DEV
  ? "/api"
  : configuredBaseUrl || "/api";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;

  constructor(status: number, code: string, message: string, details: unknown = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export interface ApiRequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  identity?: IdentityKind;
  body?: unknown;
  headers?: HeadersInit;
  signal?: AbortSignal;
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null
    ? (value as Record<string, unknown>)
    : null;
}

async function parseResponse(response: Response): Promise<unknown> {
  const body = await response.text();
  if (!body) return null;

  try {
    return JSON.parse(body) as unknown;
  } catch {
    return body;
  }
}

export async function apiRequest<T>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<T> {
  const headers = new Headers(options.headers);
  headers.set("Accept", "application/json");

  if (options.body !== undefined) {
    headers.set("Content-Type", "application/json");
  }

  if (options.identity) {
    const id = readStoredIdentity(options.identity);
    if (id === null) {
      const label = options.identity === "user" ? "用户" : "客服";
      throw new ApiError(0, "IDENTITY_REQUIRED", `请先选择开发${label}身份`);
    }
    headers.set(
      options.identity === "user" ? "X-User-Id" : "X-Support-Agent-Id",
      String(id),
    );
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path.startsWith("/") ? path : `/${path}`}`, {
      method: options.method ?? "GET",
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
    });
  } catch (error) {
    const reason = error instanceof Error ? error.message : null;
    throw new ApiError(
      0,
      "NETWORK_ERROR",
      "无法连接后端服务，请检查后端状态与 VITE_API_BASE_URL 配置。",
      reason,
    );
  }

  const payload = await parseResponse(response);
  if (!response.ok) {
    const body = asRecord(payload) as ApiErrorResponse | null;
    const apiError = asRecord(body?.error);
    const code =
      typeof apiError?.code === "string"
        ? apiError.code
        : `HTTP_${response.status}`;
    const message =
      typeof apiError?.message === "string"
        ? apiError.message
        : typeof response.statusText === "string" && response.statusText
          ? response.statusText
          : "请求失败";
    const details = apiError?.details ?? body?.detail ?? null;
    throw new ApiError(response.status, code, message, details);
  }

  return payload as T;
}
