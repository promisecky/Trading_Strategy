import type { ReactNode } from 'react';
import { Divider, Typography } from 'antd';

const { Title, Paragraph } = Typography;

export function ArticleTitle({ title, lead }: { title: string; lead: string }) {
  return (
    <>
      <Title level={2} style={{ marginTop: 0 }}>
        {title}
      </Title>
      <Paragraph type="secondary" style={{ fontSize: 15, marginBottom: 0 }}>
        {lead}
      </Paragraph>
      <Divider style={{ margin: '20px 0 0' }} />
    </>
  );
}

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section style={{ marginTop: 24 }}>
      <Title level={3} style={{ marginTop: 0 }}>
        {title}
      </Title>
      {children}
    </section>
  );
}
