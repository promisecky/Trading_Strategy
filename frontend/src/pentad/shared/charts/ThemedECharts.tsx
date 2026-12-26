import ReactECharts from 'echarts-for-react';
import type { EChartsReactProps } from 'echarts-for-react';
import { useMemo } from 'react';
import { applyChartTheme, PENTAD_DARK_THEME } from '@pentad/theme/chartTheme';
import { useTheme } from '@pentad/theme/themeContext';

/** One ECharts entry point so every chart follows the current theme. */
export default function ThemedECharts({ option, ...rest }: EChartsReactProps) {
  const { mode } = useTheme();
  const themedOption = useMemo(() => applyChartTheme(option, mode), [option, mode]);
  return (
    <ReactECharts
      key={mode}
      {...rest}
      option={themedOption}
      theme={mode === 'dark' ? PENTAD_DARK_THEME : undefined}
    />
  );
}
