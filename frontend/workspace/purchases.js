import {config, session, uid, ApiError} from './core.js';
import {request} from './api.js';

// One unresolved create per user/API, including across meter changes and reloads.
const lifetime = 7 * 24 * 60 * 60 * 1000;

function storageKey() {
  const current = session.get();
  if (!current?.user?.id) throw new ApiError(401, 'Sign in to recover a purchase.');
  const settings = config();
  const scope = settings.mode + ':' + new URL(settings.apiBaseUrl, location.origin).href;
  return 'cw-purchase:v1:' + encodeURIComponent(scope + ':' + current.user.id);
}

export function pendingPurchase() {
  try {
    const saved = localStorage.getItem(storageKey());
    if (!saved) {
      if (Object.keys(sessionStorage).some(key => key.startsWith('cw-attempt:purchase:'))) {
        throw new ApiError(409, 'An earlier purchase has a recovery key but no saved payload. Review payment history with the utility before buying again.');
      }
      return null;
    }
    const value = JSON.parse(saved);
    if (!/^[0-9a-f-]{36}$/i.test(value.key) || !Number.isFinite(value.createdAt)) throw Error();
    if (value.expired || Date.now() - value.createdAt > lifetime) {
      // Bound payload retention without silently allowing another uncertain purchase.
      // Keep only a blocking reference until the utility can review payment history.
      const expired = {key: value.key, createdAt: value.createdAt, expired: true};
      localStorage.setItem(storageKey(), JSON.stringify(expired));
      return expired;
    }
    if (typeof value.payload?.meter_id !== 'string' ||
        !Number.isSafeInteger(value.payload.amount_rwf) || !value.payload.tariff_version) throw Error();
    return value;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw new ApiError(409,
      'Saved purchase recovery data cannot be read. Do not buy again; review payment history and contact the utility.');
  }
}

function save(value) {
  try {
    localStorage.setItem(storageKey(), JSON.stringify(value));
    if (!localStorage.getItem(storageKey())) throw Error();
  } catch {
    // Do not send a mutation unless its recovery key and exact payload are durable.
    throw new ApiError(0,
      'Purchase was not sent: recovery storage is unavailable. Enable local storage before trying again.');
  }
}

export async function sendPurchase(preview, {recover = false} = {}) {
  let record = pendingPurchase();
  if (record && !recover) throw new ApiError(409,
    'A previous purchase needs recovery before another can be started.');
  if (record?.expired) throw new ApiError(409,
    'The seven-day recovery window ended. Review payment history and ask the utility to resolve this attempt before buying again.');
  if (!record) {
    if (!preview) throw new ApiError(400, 'Get a valid tariff preview first.');
    record = {
      key: uid(),
      payload: {
        meter_id: preview.meter_id,
        amount_rwf: preview.amount_rwf,
        tariff_version: preview.tariff_version
      },
      createdAt: Date.now()
    };
    save(record);
  }
  try {
    const result = await request('payments/mock/', {
      method: 'POST', key: record.key, data: record.payload
    });
    if (!result || typeof result.id !== 'string' ||
        result.meter_id !== record.payload.meter_id ||
        result.amount_rwf !== record.payload.amount_rwf ||
        result.tariff_version !== record.payload.tariff_version) {
      throw new ApiError(502, 'Purchase response could not be verified. Recover the original purchase before trying another payment.');
    }
    localStorage.removeItem(storageKey());
    return result;
  } catch (error) {
    // Contract order: validation rejects before create; tariff conflict occurs only
    // after checking for an existing identical attempt. Other outcomes stay unresolved.
    if (error.status === 400 || error.status === 409 && /Tariff changed/i.test(error.message)) {
      localStorage.removeItem(storageKey());
    }
    throw error;
  }
}
