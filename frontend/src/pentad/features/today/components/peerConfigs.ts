/** 伴生策略对照卡的展示配置；数据形状一致（strategy_* 表 + 各自 preview 快照）。 */
export type PeerVariant = 'pure_attack' | 'pure_defense' | 'attack_cash';

export interface PeerConfig {
  title: string;
  forceTag: string;
  forceColor: string;
  prefix: string;
  note: string;
  strategyNote: string;
}

export const PEER_CONFIGS: Record<PeerVariant, PeerConfig> = {
  pure_attack: {
    title: '纯进攻策略',
    forceTag: '强制牛市',
    forceColor: 'red',
    prefix: '纯进攻 · ',
    note: '强制宏观为牛、始终持有进攻组合（保留波动率、主题与拆分风控）；仅用于对照进攻端持仓，不代表全天候当前信号。',
    strategyNote: '纯进攻强制宏观为牛；实际宏观仅作展示，不代表全天候当前信号。',
  },
  pure_defense: {
    title: '纯防守策略',
    forceTag: '强制熊市',
    forceColor: 'orange',
    prefix: '纯防守 · ',
    note: '强制宏观为熊、始终持有防守组合（40/60 逆波动率权益 + 国债）；用于对照全天候的熊腿执行。',
    strategyNote: '纯防守强制宏观为熊；实际宏观仅作展示，不代表全天候当前信号。',
  },
  attack_cash: {
    title: '牛攻熊空策略',
    forceTag: '牛攻熊空',
    forceColor: 'blue',
    prefix: '牛攻熊空 · ',
    note: '宏观为牛按同规则进攻；转熊立即清仓为现金（用原始危险象限判定，无恐慌出清豁免，也不进防守）。',
    strategyNote: '牛攻熊空只在进攻与现金之间切换；实际宏观仅作展示。',
  },
};
