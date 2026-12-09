export type Role = 'player' | 'creator' | 'maintainer';
export type User = { id: string; email: string; display_name: string; role: Role };
export type Game = {
  game_id: string; version_id: string; title: string; cover_url: string; author: string;
  description: string; tags: string[]; published_at: string;
};
export type PlaySession = {
  play_session_id: string; version_id: string; title: string; controls: string; runtime_url: string;
  event_token: string; expires_in: number;
};
export type Stage = 'plan' | 'generate' | 'validate' | 'cover' | 'store' | 'review' | 'slice' | 'slice_test'
  | `levels_${number}` | 'level_plan' | 'report' | 'integrate' | 'repair' | 'slice_repair';
export type Job = {
  job_id: string; status: 'pending' | 'running' | 'succeeded' | 'failed'; asset_ids: string[];
  current_step: Stage | null;
  steps: { stage: Stage; attempt: number; summary: string; state: string; duration_ms?: number | null }[];
  draft: { game_id: string; version_id: string; entry_key: string; cover_url?: string; state: 'draft' | 'published'; report_url?: string | null } | null;
  failure: { code: string; stage: Stage; summary: string } | null;
};

export class RequestError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export async function api<T>(url: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(url, { credentials: 'same-origin', ...options });
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new RequestError(response.status, data?.message ?? '服务暂不可用，请稍后重试');
  return data as T;
}

export function post<T>(url: string, payload?: unknown) {
  return api<T>(url, {
    method: 'POST',
    headers: payload === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: payload === undefined ? undefined : JSON.stringify(payload),
  });
}

export const message = (error: unknown) => error instanceof Error ? error.message : '操作失败，请重试';
