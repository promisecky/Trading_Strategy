import { Button, Card, InputNumber, Space, Typography } from 'antd';
import { LOT_SHARES } from '../positionSizing';

export default function PositionAmountBar({
  amount,
  onChange,
}: {
  amount: number | null;
  onChange: (value: number | null) => void;
}) {
  return (
    <Card size="small">
      <Space wrap size={12} align="center">
        <Typography.Text strong>仓位金额测算</Typography.Text>
        <InputNumber<number>
          aria-label="仓位金额"
          value={amount}
          min={0}
          step={10000}
          precision={0}
          prefix="¥"
          placeholder="输入总金额"
          style={{ width: 190 }}
          formatter={(value) => {
            if (value == null) return '';
            const [integer, decimal] = String(value).split('.');
            const grouped = integer.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
            return decimal != null ? `${grouped}.${decimal}` : grouped;
          }}
          parser={(display) => {
            const digits = (display ?? '').replace(/[^\d.]/g, '');
            return digits === '' ? 0 : Number(digits);
          }}
          onChange={(value) => onChange(value != null && value > 0 ? value : null)}
        />
        {amount ? (
          <Button type="link" size="small" style={{ paddingInline: 0 }} onClick={() => onChange(null)}>
            清空
          </Button>
        ) : null}
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          仅保存在当前浏览器 · 按整手测算（1 手 = {LOT_SHARES} 份），不足 1 手计入余留现金
        </Typography.Text>
      </Space>
    </Card>
  );
}
