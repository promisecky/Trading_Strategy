import * as echarts from 'echarts';
import type { ThemeMode } from './themeContext';

/**
 * ECharts draws to canvas, so CSS variables cannot reach it. Keep one explicit
 * light→dark palette here instead of scattering theme branches through every
 * option builder. Colours that are meaningful in both themes (white heatmap
 * text, A-share red/green) are only shifted enough to stay readable.
 */
const DARK_COLOR_MAP: Record<string, string> = {
  '#f5f5f5': '#303030',
  '#f0f0f0': '#303030',
  '#fafafa': '#1f1f1f',
  '#e8e8e8': '#303030',
  '#d9d9d9': '#424242',
  '#bfbfbf': '#595959',
  '#8c8c8c': '#a6a6a6',
  '#999999': '#a6a6a6',
  '#999': '#a6a6a6',
  '#262626': '#e8e8e8',
  '#333333': '#e8e8e8',
  '#333': '#e8e8e8',
  '#595959': '#bfbfbf',
  '#cf1322': '#ff7875',
  '#f5222d': '#ff7875',
  '#3f8600': '#73d13d',
  '#52c41a': '#73d13d',
  '#389e0d': '#73d13d',
  '#1677ff': '#4096ff',
  '#2f54eb': '#597ef7',
  '#13c2c2': '#36cfc9',
  '#fa8c16': '#ffa940',
  '#722ed1': '#9254de',
  '#ad6800': '#d48806',
  '#d46b08': '#ffa940',
  '#ffd6d6': 'rgba(255, 120, 117, 0.18)',
  '#d9f7be': 'rgba(115, 209, 61, 0.18)',
};

const COLOR_PATTERN = new RegExp(
  Object.keys(DARK_COLOR_MAP)
    .sort((a, b) => b.length - a.length)
    .join('|'),
  'gi',
);

function recolor(text: string): string {
  return text.replace(COLOR_PATTERN, (match) => DARK_COLOR_MAP[match.toLowerCase()] ?? match);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function themeTooltip(value: unknown): unknown {
  if (!isRecord(value)) return value;
  const textStyle = isRecord(value.textStyle) ? value.textStyle : {};
  return {
    ...value,
    backgroundColor: value.backgroundColor ?? '#1f1f1f',
    borderColor: value.borderColor ?? '#424242',
    textStyle: { color: '#e8e8e8', ...textStyle },
  };
}

function walk(value: unknown): unknown {
  if (typeof value === 'string') return recolor(value);
  if (Array.isArray(value)) return value.map(walk);
  if (!isRecord(value)) return value;
  const result: Record<string, unknown> = {};
  for (const [key, child] of Object.entries(value)) {
    if (key === 'tooltip') {
      const themed = walk(child);
      result[key] = Array.isArray(themed) ? themed.map(themeTooltip) : themeTooltip(themed);
    } else {
      result[key] = walk(child);
    }
  }
  return result;
}

export function applyChartTheme<T>(option: T, mode: ThemeMode): T {
  if (mode !== 'dark') return option;
  return walk(option) as T;
}

export const PENTAD_DARK_THEME = 'pentad-dark';

const AXIS = {
  axisLine: { lineStyle: { color: '#424242' } },
  axisTick: { lineStyle: { color: '#424242' } },
  axisLabel: { color: '#a6a6a6' },
  splitLine: { lineStyle: { color: '#303030' } },
  splitArea: { areaStyle: { color: ['rgba(255, 255, 255, 0.02)', 'rgba(255, 255, 255, 0)'] } },
};

const DARK_THEME = {
  color: ['#4096ff', '#ffa940', '#73d13d', '#ff7875', '#9254de', '#36cfc9', '#d48806', '#ff85c0'],
  backgroundColor: 'transparent',
  textStyle: { color: '#e8e8e8' },
  title: {
    textStyle: { color: '#e8e8e8' },
    subtextStyle: { color: '#a6a6a6' },
  },
  legend: {
    textStyle: { color: '#a6a6a6' },
  },
  tooltip: {
    backgroundColor: '#1f1f1f',
    borderColor: '#424242',
    textStyle: { color: '#e8e8e8' },
  },
  categoryAxis: AXIS,
  valueAxis: AXIS,
  logAxis: AXIS,
  timeAxis: AXIS,
  dataZoom: {
    backgroundColor: 'rgba(255, 255, 255, 0.04)',
    borderColor: '#424242',
    fillerColor: 'rgba(64, 150, 255, 0.15)',
    handleStyle: { color: '#595959', borderColor: '#8c8c8c' },
    moveHandleStyle: { color: '#595959' },
    textStyle: { color: '#a6a6a6' },
    dataBackground: {
      lineStyle: { color: '#424242' },
      areaStyle: { color: '#303030' },
    },
    selectedDataBackground: {
      lineStyle: { color: '#4096ff' },
      areaStyle: { color: 'rgba(64, 150, 255, 0.18)' },
    },
  },
};

echarts.registerTheme(PENTAD_DARK_THEME, DARK_THEME);
