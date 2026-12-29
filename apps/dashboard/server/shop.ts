import { config } from './config.ts';

/** Client for the sample app's fault-injection hooks (only available when SHOP_TEST_HOOKS=1). */
export interface ShopFault {
  id: string;
  area: string;
  title: string;
  description: string;
  breaks: string;
  detectedBy: string[];
  enabled: boolean;
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(new URL(path, config.baseUrl), { ...init, signal: AbortSignal.timeout(5000), headers: { 'content-type': 'application/json' } });
  if (!res.ok) throw new Error(`${path} → ${res.status}`);
  return (await res.json()) as T;
}

export async function listShopFaults(): Promise<ShopFault[]> {
  return (await call<{ faults: ShopFault[] }>('/__faults')).faults;
}

export async function activeFaults(): Promise<string[]> {
  return (await listShopFaults()).filter((f) => f.enabled).map((f) => f.id);
}

export async function setShopFault(id: string, enabled: boolean): Promise<ShopFault[]> {
  return (await call<{ faults: ShopFault[] }>(`/__faults/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify({ enabled }) })).faults;
}

export async function shopHealth(): Promise<{ reachable: boolean; testHooks: boolean }> {
  try {
    await call('/api/health');
  } catch {
    return { reachable: false, testHooks: false };
  }
  try {
    await call('/__faults');
    return { reachable: true, testHooks: true };
  } catch {
    return { reachable: true, testHooks: false };
  }
}
