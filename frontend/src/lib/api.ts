export type HealthResponse = {
  status: "ok";
  version: string;
  environment: string;
};

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

function isHealthResponse(value: unknown): value is HealthResponse {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return v.status === "ok" && typeof v.version === "string" && typeof v.environment === "string";
}

/** Fetch backend liveness. Throws on network errors, non-2xx responses or an unexpected body. */
export async function fetchHealth(
  baseUrl: string = API_URL,
  fetchImpl: typeof fetch = fetch,
): Promise<HealthResponse> {
  const response = await fetchImpl(`${baseUrl.replace(/\/+$/, "")}/api/health`, {
    cache: "no-store",
  });
  if (!response.ok) {
    throw new Error(`Health check failed with HTTP ${response.status}`);
  }
  const body: unknown = await response.json();
  if (!isHealthResponse(body)) {
    throw new Error("Health check returned an unexpected response");
  }
  return body;
}
