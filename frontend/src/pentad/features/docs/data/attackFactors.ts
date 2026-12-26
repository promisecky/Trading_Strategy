/** 进攻策略六因子的文档元数据；方向与 backend/app/finance/rankings/scoring/core/score.py 保持一致。 */

export type AttackFactorKey =
  | 'dd60'
  | 'z20'
  | 'r250'
  | 'flow_z_60'
  | 'amount_z_60'
  | 'zero_cross_age';

export type AttackFactorMeta = {
  key: AttackFactorKey;
  label: string;
  codeName: string;
  weight: number;
  sign: '正向' | '反向';
  actualDirection: string;
  formula: string;
  window: string;
  role: string;
  why: string;
  read: string[];
  caveat: string[];
  relation: string;
  favorable: string;
  unfavorable: string;
};

export const ATTACK_FACTORS: AttackFactorMeta[] = [
  {
    key: 'dd60',
    label: '60日回撤',
    codeName: 'dd60',
    weight: 0.2,
    sign: '正向',
    actualDirection: '越接近 60 日高点（回撤越浅），分越高',
    formula: '收盘 / 近 60 日最高收盘 − 1',
    window: '近 60 根日 K',
    role: '中期趋势与位置',
    why:
      '价格离 60 日高点越近，说明中期趋势没被破坏、上方套牢盘少。A 股 ETF 的趋势延续通常强于均值回复，' +
      '所以这里奖励的是“回撤浅”，不是“跌得深”。',
    read: [
      '0% = 正好在 60 日最高点；−10% = 比 60 日最高点低 10%。',
      '原始值越接近 0，截面排名越高；名字叫回撤，实际是顺势因子。',
      '图中蓝框是近 60 日窗口，虚线是 60 日最高收盘。',
    ],
    caveat: [
      '名字叫“回撤”，代码奖励的是“回撤浅”，不是抄底因子。',
      'V 型反转初期，60 日高点可能是暴跌前的高点，容易把刚崩完的反弹误判成强势。',
      'ETF 上市不足 60 根、拆分或复权异常会让高点失真；缺失时该因子记中性 0。',
    ],
    relation:
      '与 z20、r250 同为顺势因子，三者同向时分数会集中；区别是 dd60 只看 60 日相对高点，r250 看 250 日绝对收益，二者不完全等价。',
    favorable: '贴近 60 日高点，回撤很浅',
    unfavorable: '深度回撤，离 60 日高点很远',
  },
  {
    key: 'z20',
    label: '20日超跌',
    codeName: 'z20',
    weight: 0.2,
    sign: '正向',
    actualDirection: '20 日风险调整收益越高（短期越强），分越高',
    formula: 'r20 / (vol20 / √252 × √20)',
    window: '近 61 根日 K',
    role: '短期风险调整动量',
    why:
      '用 20 日收益除以 20 日波动，避免“高波动 ETF 涨一点就显得很强”的错觉；20 日窗口捕捉资金和趋势的短期延续。',
    read: [
      'z20 = 1.58 表示 20 日收益等于 1.58 个 20 日波动；>1 算强，<0 算弱。',
      '它不是“超跌程度”，而是“短期强势程度”；负值才是弱。',
      '图中蓝框是近 20 日，虚线是 20 日前收盘。',
    ],
    caveat: [
      '名字“超跌”与实现相反：代码奖励上涨，不奖励下跌。',
      '20 日窗口短，震荡市容易追在反弹末端；拆分、除权会让 r20 失真。',
      '高波动 ETF 的 z20 可能被放大，要和 vol20 一起看，避免“高波 + 高收益”被重复定价。',
    ],
    relation:
      '与 r250 形成短/长动量搭配；与 dd60 高度相关，二者同时高通常意味着强趋势；分母直接使用 vol20。',
    favorable: '20 日强势上行，风险调整后收益高',
    unfavorable: '20 日走弱，风险调整后收益为负',
  },
  {
    key: 'r250',
    label: '250日动量',
    codeName: 'r250',
    weight: 0.1,
    sign: '正向',
    actualDirection: '250 日收益越高，分越高',
    formula: '收盘 / 250 个交易日前收盘 − 1',
    window: '近 251 根日 K',
    role: '长期趋势锚',
    why:
      '12 个月动量捕捉行业轮动和机构配置的持续性；长周期趋势通常比短周期稳定，用来给短期因子做方向确认。',
    read: [
      '+30% = 过去一年涨 30%；负值 = 过去一年下跌。',
      '次新 ETF 只有 100–200 根时，这个因子是空的，不应把缺失当成利空。',
      '图中虚线是 250 个交易日前的收盘价。',
    ],
    caveat: [
      '风格反转或熊市里长动量会失效；250 日窗口跨牛熊，信号天然滞后。',
      '复权、拆分、停牌会污染长区间收益；上市不足 251 根时强制中性。',
      '它衡量绝对收益，不是相对高点位置，和 dd60 不是同一件事。',
    ],
    relation: '与 z20 互补（短/长）；与 dd60 同向但口径不同；三者同时为正，才是比较完整的趋势确认。',
    favorable: '长期上行趋势',
    unfavorable: '长期下行趋势',
  },
  {
    key: 'flow_z_60',
    label: '5日份额拥挤',
    codeName: 'flow_z_60',
    weight: -0.15,
    sign: '反向',
    actualDirection: '5 日份额流入越拥挤，分越低；净流出反而加分',
    formula: '(flow_5d − 近 60 个份额点 5 日增速均值) / 标准差',
    window: '近 60 个份额点',
    role: '资金拥挤度',
    why:
      'ETF 份额是真实的申购赎回，反映资金拥挤度；短期净流入过多往往是情绪高点，后续偏弱；净流出反而可能是逆向机会。',
    read: [
      'flow_5d = 最新份额 / 6 个点前 − 1；再和该 ETF 自己近 60 个点的 5 日增速分布比。',
      '原始 flow_z = −2.86 表示近期流出比自身历史低 2.86 个标准差；截面排名靠后，反向权重给正贡献。',
      '图中蓝线是近 60 个份额点，橙色区是最近 5 日；看的是“相对自己”的异常，不是绝对流入额。',
    ],
    caveat: [
      '份额折算/拆分未识别会伪装成巨额流入；当前已做折算甄别，但异常值仍需警惕。',
      '份额 T+1 发布，节点日只能用 T−1；小 ETF 的申赎噪声很大。',
      '份额变化不等于价格方向：可能是套利、做市或被动申赎，不一定是主动看多。',
    ],
    relation: '与 amount_z 同属资金/情绪拥挤；与 z20、r250 可能反向（资金流入但价格弱），出现矛盾时要看谁更极端。',
    favorable: '份额持续流出，拥挤度低',
    unfavorable: '份额快速流入，拥挤度高',
  },
  {
    key: 'amount_z_60',
    label: '5日放量',
    codeName: 'amount_z_60',
    weight: -0.1,
    sign: '反向',
    actualDirection: '5 日放量越明显，分越低；缩量反而加分',
    formula: '(近 5 日均额 − 近 60 日均额) / 近 60 日标准差',
    window: '近 60 根日 K',
    role: '情绪与换手',
    why:
      '近期放量代表情绪升温、换手拥挤；短期过度放量往往对应阶段高点，缩量回调更健康，所以用负权重。',
    read: [
      '成交额用成交量 × 未复权价近似；近 5 日均额和近 60 日均额比，再除以 60 日标准差。',
      '原始 amount_z = +0.33 表示近 5 日均额高于 60 日均值 0.33 个标准差；截面排名靠前，反向权重给负贡献。',
      '图中柱是近 60 日成交额，灰线是 60 日均，橙线是 5 日均；橙线明显高于灰线就是放量。',
    ],
    caveat: [
      '成交额是成交量 × 未复权价的近似，不是交易所口径的真实成交金额。',
      'ETF 做市、申赎、停牌半天都会干扰；放量可能是突破，也可能是出货。',
      '单看放量容易误判，要和价格方向、vol20、flow_z 一起看。',
    ],
    relation: '与 flow_z 同属拥挤/情绪，二者同高时扣分叠加。',
    favorable: '近期缩量，成交额低于 60 日均',
    unfavorable: '近期放量，成交额远高于 60 日均',
  },
  {
    key: 'zero_cross_age',
    label: 'MACD穿轴天数',
    codeName: 'zero_cross_age',
    weight: 0.1,
    sign: '正向',
    actualDirection: '距上次 DIF/DEA 穿轴越久，分越高',
    formula: '最近一次 DIF/DEA 变号距今天数（0–60）',
    window: '60 根 MACD 观察窗',
    role: '趋势稳定性',
    why:
      '最近一次 DIF/DEA 变号距今天数越久，说明趋势越稳定、没有频繁反转；正权重奖励“稳定趋势”，不奖励刚金叉的噪音。',
    read: [
      '0 = 今天刚穿，13 = 13 根前穿，60 = 60 根内没穿过（窗口上限）。',
      '它不区分金叉还是死叉，只看“多久没变号”；要结合 DIF 在水上/水下判断方向。',
      '图中虚线标出最近一次穿轴的位置。',
    ],
    caveat: [
      '长期没穿可能是单边下跌，年龄大不等于趋势好。',
      '震荡市 age 频繁归零；60 根窗口以外的穿轴看不到。',
      '刚穿轴（age=0）在这个因子里是低分，和“刚金叉应该买”的直觉相反；MACD 本身也有滞后。',
    ],
    relation: '与 r250 同向时趋势确认更强；不区分金叉/死叉，只看趋势是否稳定。',
    favorable: '长期未穿轴，趋势稳定',
    unfavorable: '频繁穿轴，趋势反复',
  },
];

export const ATTACK_FACTOR_BY_KEY = Object.fromEntries(
  ATTACK_FACTORS.map((factor) => [factor.key, factor]),
) as Record<AttackFactorKey, AttackFactorMeta>;

export function weightText(weight: number): string {
  const sign = weight > 0 ? '+' : weight < 0 ? '−' : '';
  return `${sign}${Math.abs(weight).toFixed(2)}`;
}
