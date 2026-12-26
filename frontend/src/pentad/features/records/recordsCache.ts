import dayjs from 'dayjs';
import type { RecordsOverview, RecordsOverviewMeta, RecordsOverviewRow } from '@pentad/api/types';
import { fetchRecordsOverview } from './api';

/**
 * 记录页日级 IndexedDB 缓存。
 *
 * 接口返回的 drawdown / hs300_nav / hs300_drawdown / start_nav 都相对请求起点，
 * 因此这里只缓存每日原始行；读取某个区间时再按后端同样的口径重算。
 */
export const RECORDS_CACHE_VERSION = 8;

const DB_NAME = 'pentad-records';
const DB_VERSION = 1;
const ROWS_STORE = 'rows';
const META_STORE = 'meta';
const SNAPSHOT_KEY = 'snapshot';
/** 增量窗口覆盖约 5 个交易日，留足周末与节假日。 */
const REFRESH_DAYS = 10;
/** 一分钟内切换区间直接读缓存，避免每次改起点都打一次最新窗口。 */
const FRESH_WINDOW_MS = 60_000;
const MAX_CACHE_AGE_MS = 7 * 24 * 60 * 60 * 1000;

type Coverage = { start: string; end: string };

interface CacheMeta {
  cacheVersion: number;
  coverage: Coverage[];
  latestDate: string | null;
  ruleVersion: string | null;
  qfqRevision: string | null;
  historyRevision: string | null;
  fullHistory: boolean;
  updatedAt: number;
}

class CacheUnavailableError extends Error {}

const addDays = (date: string, days: number) => dayjs(date).add(days, 'day').format('YYYY-MM-DD');

function laterDate(a: string | null, b: string | null): string | null {
  if (!a) return b;
  if (!b) return a;
  return a >= b ? a : b;
}

function coverageStart(coverage: Coverage[]): string | null {
  return coverage.reduce<string | null>((earliest, item) => (!earliest || item.start < earliest ? item.start : earliest), null);
}

function coverageEnd(coverage: Coverage[]): string | null {
  return coverage.reduce<string | null>((latest, item) => (!latest || item.end > latest ? item.end : latest), null);
}

/** 合并相邻/重叠区间，避免反复补齐同一段日期。 */
export function mergeCoverage(intervals: Coverage[], add: Coverage): Coverage[] {
  if (!add.start || !add.end || add.start > add.end) return [...intervals];
  const sorted = [...intervals, add].sort((a, b) => a.start.localeCompare(b.start));
  const merged: Coverage[] = [];
  for (const item of sorted) {
    const last = merged[merged.length - 1];
    if (!last) {
      merged.push({ ...item });
      continue;
    }
    if (item.start <= addDays(last.end, 1)) {
      if (item.end > last.end) last.end = item.end;
    } else {
      merged.push({ ...item });
    }
  }
  return merged;
}

/** 返回 [start, end] 内尚未覆盖的日期区间；已全部覆盖时为空数组。 */
export function coverageGaps(start: string, end: string, coverage: Coverage[]): Coverage[] {
  if (start > end) return [];
  const gaps: Coverage[] = [];
  let cursor = start;
  for (const interval of [...coverage].sort((a, b) => a.start.localeCompare(b.start))) {
    if (interval.end < cursor || interval.start > end) continue;
    if (interval.start > cursor) {
      const gapEnd = addDays(interval.start, -1);
      if (cursor <= gapEnd) gaps.push({ start: cursor, end: gapEnd });
    }
    if (interval.end >= end) return gaps;
    cursor = laterDate(cursor, addDays(interval.end, 1)) ?? cursor;
  }
  if (cursor <= end) gaps.push({ start: cursor, end });
  return gaps;
}

let dbPromise: Promise<IDBDatabase | null> | null = null;

function openDb(): Promise<IDBDatabase | null> {
  if (dbPromise) return dbPromise;
  dbPromise = new Promise((resolve) => {
    if (typeof indexedDB === 'undefined') {
      resolve(null);
      return;
    }
    let request: IDBOpenDBRequest;
    try {
      request = indexedDB.open(DB_NAME, DB_VERSION);
    } catch {
      resolve(null);
      return;
    }
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains(ROWS_STORE)) {
        db.createObjectStore(ROWS_STORE, { keyPath: 'date' });
      }
      if (!db.objectStoreNames.contains(META_STORE)) {
        db.createObjectStore(META_STORE);
      }
    };
    request.onsuccess = () => {
      const db = request.result;
      db.onversionchange = () => db.close();
      resolve(db);
    };
    request.onerror = () => resolve(null);
    request.onblocked = () => resolve(null);
  });
  return dbPromise;
}

function readMeta(db: IDBDatabase): Promise<CacheMeta | null> {
  return new Promise((resolve, reject) => {
    try {
      const request = db.transaction(META_STORE, 'readonly').objectStore(META_STORE).get(SNAPSHOT_KEY);
      request.onsuccess = () => resolve((request.result as CacheMeta | undefined) ?? null);
      request.onerror = () => reject(request.error ?? new CacheUnavailableError());
    } catch (error) {
      reject(error);
    }
  });
}

function readRows(db: IDBDatabase, start: string, end: string): Promise<RecordsOverviewRow[]> {
  return new Promise((resolve, reject) => {
    try {
      const store = db.transaction(ROWS_STORE, 'readonly').objectStore(ROWS_STORE);
      const request = store.getAll(IDBKeyRange.bound(start, end));
      request.onsuccess = () => resolve((request.result as RecordsOverviewRow[] | undefined) ?? []);
      request.onerror = () => reject(request.error ?? new CacheUnavailableError());
    } catch (error) {
      reject(error);
    }
  });
}

function writeSnapshot(db: IDBDatabase, rows: RecordsOverviewRow[], meta: CacheMeta): Promise<void> {
  return new Promise((resolve, reject) => {
    try {
      const tx = db.transaction([ROWS_STORE, META_STORE], 'readwrite');
      const rowStore = tx.objectStore(ROWS_STORE);
      for (const row of rows) rowStore.put(row);
      tx.objectStore(META_STORE).put(meta, SNAPSHOT_KEY);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error ?? new CacheUnavailableError());
      tx.onabort = () => reject(tx.error ?? new CacheUnavailableError());
    } catch (error) {
      reject(error);
    }
  });
}

function clearStores(db: IDBDatabase): Promise<void> {
  return new Promise((resolve, reject) => {
    try {
      const tx = db.transaction([ROWS_STORE, META_STORE], 'readwrite');
      tx.objectStore(ROWS_STORE).clear();
      tx.objectStore(META_STORE).clear();
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error ?? new CacheUnavailableError());
      tx.onabort = () => reject(tx.error ?? new CacheUnavailableError());
    } catch (error) {
      reject(error);
    }
  });
}

function metaIsUsable(meta: CacheMeta | null): meta is CacheMeta {
  if (!meta || meta.cacheVersion !== RECORDS_CACHE_VERSION || !Array.isArray(meta.coverage)) return false;
  if (typeof meta.updatedAt !== 'number' || Date.now() - meta.updatedAt > MAX_CACHE_AGE_MS) return false;
  return true;
}

function mergeRows(groups: RecordsOverviewRow[][]): RecordsOverviewRow[] {
  const byDate = new Map<string, RecordsOverviewRow>();
  for (const group of groups) {
    for (const row of group) byDate.set(row.date, row);
  }
  return [...byDate.values()].sort((a, b) => a.date.localeCompare(b.date));
}

function round6(value: number | null): number | null {
  return value == null ? null : Math.round(value * 1e6) / 1e6;
}

/** 按区间起点重算与后端一致的相对字段。 */
function assemble(
  rows: RecordsOverviewRow[],
  start: string | null,
  end: string | null,
  meta: CacheMeta,
): RecordsOverview {
  const filtered = rows
    .filter((row) => (!start || row.date >= start) && (!end || row.date <= end))
    .sort((a, b) => a.date.localeCompare(b.date));
  const firstNav = filtered.find((row) => row.nav != null)?.nav ?? null;
  const firstHs300 = filtered.find((row) => row.hs300_close != null)?.hs300_close ?? null;
  let peakNav: number | null = null;
  let peakHs300: number | null = null;

  const normalized = filtered.map((row) => {
    let drawdown = null;
    if (row.nav != null) {
      peakNav = peakNav == null ? row.nav : Math.max(peakNav, row.nav);
      drawdown = round6(row.nav / peakNav - 1);
    }

    let hs300Nav = null;
    let hs300Drawdown = null;
    if (row.hs300_close != null && firstHs300 != null) {
      hs300Nav = round6(row.hs300_close / firstHs300);
      peakHs300 = peakHs300 == null ? row.hs300_close : Math.max(peakHs300, row.hs300_close);
      hs300Drawdown = round6(row.hs300_close / peakHs300 - 1);
    }

    return { ...row, drawdown, hs300_nav: hs300Nav, hs300_drawdown: hs300Drawdown };
  });

  const responseMeta: RecordsOverviewMeta = {
    latest_date: meta.latestDate ?? normalized[normalized.length - 1]?.date ?? null,
    rule_version: meta.ruleVersion,
    qfq_revision: meta.qfqRevision,
    history_revision: meta.historyRevision ?? null,
  };

  return {
    start: normalized[0]?.date ?? start,
    end: normalized[normalized.length - 1]?.date ?? end,
    start_nav: firstNav,
    start_hs300: firstHs300,
    count: normalized.length,
    rows: normalized,
    meta: responseMeta,
  };
}

async function clearStoresSafely(db: IDBDatabase): Promise<void> {
  try {
    await clearStores(db);
  } catch {
    // 缓存无法清空时不能继续混用旧数据，交给调用方退化到网络请求。
    throw new CacheUnavailableError();
  }
}

async function fetchCold(
  db: IDBDatabase,
  start: string | null,
  end: string | null,
): Promise<RecordsOverview> {
  const response = await fetchRecordsOverview(start, end);
  const latestDate = response.meta.latest_date ?? response.rows[response.rows.length - 1]?.date ?? null;
  const meta: CacheMeta = {
    cacheVersion: RECORDS_CACHE_VERSION,
    coverage:
      start || response.start
        ? mergeCoverage([], { start: start ?? response.start ?? '', end: end ?? response.end ?? '' })
        : [],
    latestDate,
    ruleVersion: response.meta.rule_version,
    qfqRevision: response.meta.qfq_revision,
    historyRevision: response.meta.history_revision ?? null,
    fullHistory: !start,
    updatedAt: Date.now(),
  };
  try {
    await writeSnapshot(db, response.rows, meta);
  } catch {
    // 写入失败只影响下次增量，不阻塞本次展示。
  }
  return assemble(response.rows, start, end, meta);
}

function versionChanged(meta: CacheMeta, response: RecordsOverview): boolean {
  const nextRule = response.meta.rule_version;
  const nextQfq = response.meta.qfq_revision;
  const nextHistory = response.meta.history_revision;
  return Boolean(
    (meta.ruleVersion != null && nextRule != null && meta.ruleVersion !== nextRule) ||
      (meta.qfqRevision != null && nextQfq != null && meta.qfqRevision !== nextQfq) ||
      (nextHistory != null && meta.historyRevision !== nextHistory),
  );
}

async function loadWithCache(
  db: IDBDatabase,
  start: string | null,
  end: string | null,
): Promise<RecordsOverview> {
  let meta: CacheMeta | null;
  try {
    meta = await readMeta(db);
  } catch {
    throw new CacheUnavailableError();
  }

  if (meta && !metaIsUsable(meta)) {
    await clearStoresSafely(db);
    meta = null;
  }
  if (!meta) {
    try {
      await clearStores(db);
    } catch {
      // 清空失败时仍可按所选区间重新拉取；旧 rows 没有 coverage 不会被读取。
    }
    return fetchCold(db, start, end);
  }

  const cachedLatest = laterDate(meta.latestDate, coverageEnd(meta.coverage));
  if (!cachedLatest) {
    await clearStoresSafely(db);
    return fetchCold(db, start, end);
  }

  // 首次“全部”必须真正拉一次全历史，之后 fullHistory=true 才能只补最新窗口。
  if (!start && !meta.fullHistory) {
    return fetchCold(db, start, end);
  }

  const fetched: RecordsOverviewRow[][] = [];
  let latestError: unknown = null;
  let changed = false;
  const cacheIsFresh = Date.now() - meta.updatedAt < FRESH_WINDOW_MS;
  const shouldRefreshLatest = !cacheIsFresh && (!end || end >= cachedLatest);
  if (shouldRefreshLatest) {
    const baseRefreshStart = addDays(cachedLatest, -REFRESH_DAYS);
    const refreshStart = start && start > baseRefreshStart ? start : baseRefreshStart;
    try {
      const response = await fetchRecordsOverview(refreshStart, end);
      if (versionChanged(meta, response)) {
        await clearStoresSafely(db);
        return fetchCold(db, start, end);
      }
      fetched.push(response.rows);
      const responseLatest =
        response.meta.latest_date ?? response.rows[response.rows.length - 1]?.date ?? null;
      const markEnd = end ?? response.end ?? cachedLatest;
      meta.coverage = mergeCoverage(meta.coverage, { start: refreshStart, end: markEnd });
      meta.latestDate = laterDate(meta.latestDate, responseLatest);
      if (response.meta.rule_version != null) meta.ruleVersion = response.meta.rule_version;
      if (response.meta.qfq_revision != null) meta.qfqRevision = response.meta.qfq_revision;
      if (response.meta.history_revision != null) meta.historyRevision = response.meta.history_revision;
      meta.updatedAt = Date.now();
      changed = true;
    } catch (error) {
      // 最新窗口失败不阻塞已覆盖的历史；若后面确实缺数据，再抛出网络错误。
      latestError = error;
    }
  }

  const targetStart = start ?? coverageStart(meta.coverage);
  const targetEnd = end ?? laterDate(meta.latestDate, coverageEnd(meta.coverage));
  if (!targetStart || !targetEnd || targetStart > targetEnd) {
    if (latestError) throw latestError;
    return fetchCold(db, start, end);
  }

  for (const gap of coverageGaps(targetStart, targetEnd, meta.coverage)) {
    const response = await fetchRecordsOverview(gap.start, gap.end);
    fetched.push(response.rows);
    meta.coverage = mergeCoverage(meta.coverage, { start: gap.start, end: gap.end });
    meta.updatedAt = Date.now();
    changed = true;
  }

  let cachedRows: RecordsOverviewRow[];
  try {
    cachedRows = await readRows(db, targetStart, targetEnd);
  } catch {
    throw new CacheUnavailableError();
  }

  if (changed) {
    try {
      await writeSnapshot(db, mergeRows(fetched), meta);
    } catch {
      // 写失败不影响本次结果；下次会重新补窗口。
    }
  }

  return assemble(mergeRows([cachedRows, ...fetched]), targetStart, targetEnd, meta);
}

async function loadRecordsOverviewNow(
  start?: string | null,
  end?: string | null,
): Promise<RecordsOverview> {
  const normalizedStart = start || null;
  const normalizedEnd = end || null;
  const db = await openDb();
  if (!db) return fetchRecordsOverview(normalizedStart, normalizedEnd);
  try {
    return await loadWithCache(db, normalizedStart, normalizedEnd);
  } catch (error) {
    if (error instanceof CacheUnavailableError) {
      return fetchRecordsOverview(normalizedStart, normalizedEnd);
    }
    throw error;
  }
}

/** 串行化读写，避免快速切换区间时两次读改写互相覆盖 coverage。 */
let queue: Promise<void> = Promise.resolve();

function enqueue<T>(task: () => Promise<T>): Promise<T> {
  const next = queue.then(task, task);
  queue = next.then(
    () => undefined,
    () => undefined,
  );
  return next;
}

export function loadRecordsOverview(start?: string | null, end?: string | null): Promise<RecordsOverview> {
  return enqueue(() => loadRecordsOverviewNow(start, end));
}

/** 全量重建/规则变更后手动清空；下一次查询会重新拉取所选区间。 */
export function clearRecordsCache(): Promise<void> {
  return enqueue(async () => {
    const db = await openDb();
    if (!db) return;
    try {
      await clearStores(db);
    } catch {
      // 手动刷新失败时仍可依赖网络请求。
    }
  });
}
