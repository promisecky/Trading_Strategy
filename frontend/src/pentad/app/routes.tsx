/** Pentad 应用路由与 Tab 注册表：App、HeaderNav、DataDictionary 共用一份。
 *
 * 集成到 TradingSystem 后，全部页面挂在主应用 /pentad/* 之下；
 * 路径常量带 PENTAD_BASE 前缀用于全站 Link/navigate，
 * 而 Pentad 内部的 <Routes> 使用 pentadLocalPath() 去掉前缀后的相对路径。
 */

/** 集成子路径前缀。 */
export const PENTAD_BASE = '/pentad';

export const DICTIONARY_TABS = ['calendar', 'data', 'schedule'] as const;

export type DictionaryTab = (typeof DICTIONARY_TABS)[number];

export const DATA_DATASETS = ['etfs', 'etf-categories', 'macro', 'rankings', 'allweather'] as const;

export type DataDataset = (typeof DATA_DATASETS)[number];

export const DEFAULT_DATA_DATASET: DataDataset = 'etfs';

export const HOME_PATH = PENTAD_BASE;
export const DOCS_PATH = `${PENTAD_BASE}/docs`;
export const CALENDAR_PATH = `${PENTAD_BASE}/dictionary/calendar`;
export const SCHEDULE_PATH = `${PENTAD_BASE}/dictionary/schedule`;
export const DEFAULT_DICTIONARY_PATH = CALENDAR_PATH;
export const TODAY_PATH = `${PENTAD_BASE}/dictionary/today`;
export const FOLLOW_PATH = `${PENTAD_BASE}/follow`;
export const RECORDS_PATH = `${PENTAD_BASE}/records`;
export const FLOWS_PATH = `${PENTAD_BASE}/flows`;
export const DATA_LIBRARY_PATH = `${PENTAD_BASE}/dictionary/data`;
export const OPS_PATH = `${PENTAD_BASE}/ops/pipeline`;

/** 移动壳页面(仍位于 /pentad 前缀下)。 */
export const MOBILE_TODAY_PATH = `${PENTAD_BASE}/m/today`;
export const MOBILE_RANKINGS_PATH = `${PENTAD_BASE}/m/rankings`;
export const MOBILE_RECORDS_PATH = `${PENTAD_BASE}/m/records`;
export const MOBILE_MY_PATH = `${PENTAD_BASE}/m/my`;

/** 旧版按金融主题拆分的地址；统一重定向到数据字典的冷库子页。 */
export const LEGACY_DATA_TABS: Record<string, DataDataset> = {
  etfs: 'etfs',
  macro: 'macro',
  rankings: 'rankings',
  allweather: 'allweather',
};

export function isDictionaryTab(tab: string | undefined): tab is DictionaryTab {
  return Boolean(tab && (DICTIONARY_TABS as readonly string[]).includes(tab));
}

export function isDataDataset(dataset: string | undefined): dataset is DataDataset {
  return Boolean(dataset && (DATA_DATASETS as readonly string[]).includes(dataset));
}

export function dataLibraryPath(dataset: DataDataset = DEFAULT_DATA_DATASET): string {
  return `${DATA_LIBRARY_PATH}/${dataset}`;
}

export function etfDetailPath(code: string): string {
  return `${PENTAD_BASE}/etf/${code}`;
}

/** 去掉 /pentad 前缀，供嵌套 <Routes> 的 path 匹配剩余路径。 */
export function pentadLocalPath(path: string): string {
  if (path === PENTAD_BASE) return '/';
  return path.startsWith(`${PENTAD_BASE}/`) ? path.slice(PENTAD_BASE.length) : path;
}
